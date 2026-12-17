"""Sequential native wizard and explicit circular-pupil OPD merit functions."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name, normalize_name

_WIZARD = "optimization_wizard"
_FORBES = "forbes_merit_function"
_MAX_ROWS = 50_000
_CRITERIA = {
    "rmsspotradius": ("Spot", "RMS"),
    "rmsspot": ("Spot", "RMS"),
    "spot": ("Spot", "RMS"),
    "rmswavefront": ("Wavefront", "RMS"),
    "wavefront": ("Wavefront", "RMS"),
    "peaktovalley": ("Wavefront", "PTV"),
    "ptv": ("Wavefront", "PTV"),
    "ptvwavefront": ("Wavefront", "PTV"),
    "ptvspot": ("Spot", "PTV"),
    "rmsangular": ("Angular", "RMS"),
    "angular": ("Angular", "RMS"),
}


def _integer(operation: str, name: str, value: int, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise BackendError(operation, f"{name} must be an integer in {low}..{high}")


@contextmanager
def _transaction(editor: Any, operation: str) -> Iterator[int]:
    """Never clear or append until a restorable native MF has been written."""
    before = int(editor.NumberOfOperands)
    with TemporaryDirectory(prefix="zemax-merit-") as folder:
        path = Path(folder) / "original.MF"
        saved = editor.SaveMeritFunction(str(path))
        if saved is False or not path.is_file() or not path.stat().st_size:
            raise BackendError(operation, "could not back up the merit function")
        try:
            yield before
        except Exception as exc:
            try:
                loaded = editor.LoadMeritFunction(str(path))
                if loaded is False or int(editor.NumberOfOperands) != before:
                    raise RuntimeError("merit function was not fully restored")
            except Exception as rollback:
                raise BackendError(operation, f"{exc}; rollback failed: {rollback}") from exc
            raise BackendError(operation, f"{exc}; original merit function restored") from exc


def _summary(editor: Any, before: int, clear: bool, expected: int | None = None) -> dict[str, Any]:
    count = int(editor.NumberOfOperands)
    added = count if clear else count - before
    if added <= 0 or (expected is not None and added != expected):
        raise RuntimeError(f"unexpected number of operands generated: {added}")
    return {
        "succeeded": True,
        "previous_number_of_operands": before,
        "number_of_operands": count,
        "operands_added": added,
        "clear_existing": clear,
    }


def _radial_rule(rings: int, radau: bool) -> list[tuple[float, float]]:
    """Quadrature in u = radius**2, uniform under normalized disk area."""
    try:
        import numpy as np
    except ImportError as exc:
        raise BackendError(_FORBES, "NumPy is required for pupil quadrature") from exc

    if radau:
        # Golub-Welsch for Legendre polynomials, fixing the left endpoint at -1
        # by replacing the final diagonal entry. The first eigenvector components
        # squared already sum to one (the unit interval, not [-1, 1]).
        k = np.arange(1, rings, dtype=float)
        beta = k / np.sqrt(4 * k**2 - 1)
        jacobi = np.diag(beta, 1) + np.diag(beta, -1)
        jacobi[-1, -1] = -rings / (2 * rings - 1)
        nodes, vectors = np.linalg.eigh(jacobi)
        nodes[0] = -1.0
        weights = vectors[0] ** 2
    else:
        nodes, weights = np.polynomial.legendre.leggauss(rings)
        weights = weights / 2
    return [
        (math.sqrt((float(node) + 1) / 2), float(weight))
        for node, weight in zip(nodes, weights, strict=True)
    ]


def _pupil(
    rings: int, arms: int, axial: bool, symmetry: bool, radau: bool
) -> list[tuple[float, float, float]]:
    points = []
    for radius, weight in _radial_rule(rings, axial and radau):
        if radius == 0 or (axial and symmetry):
            points.append((0.0, radius, weight))
            continue
        # Midpoints avoid sampling the mirror axis twice. In the Y meridian
        # one representative of each (+Px, -Px) pair carries both weights.
        count = arms // 2 if symmetry else arms
        for i in range(count):
            angle = math.tau * (i + 0.5) / arms
            points.append((radius * math.sin(angle), radius * math.cos(angle), weight / count))
    return points


def _fields(fields: Any) -> list[tuple[int, float, float, float]]:
    rows = []
    for i in range(1, int(fields.NumberOfFields) + 1):
        field = fields.GetField(i)
        if field.Ignore:
            continue
        x, y, weight = float(field.X), float(field.Y), float(field.Weight)
        if not all(map(math.isfinite, (x, y, weight))) or weight < 0:
            raise BackendError(_FORBES, f"invalid coordinates or weight for field {i}")
        rows.append((i, x, y, weight))
    total = math.fsum(row[3] for row in rows)
    if total <= 0:
        raise BackendError(_FORBES, "no positive-weight fields")
    normalization = enum_name(fields.Normalization)
    if normalization == "Rectangular":
        sx = max(abs(row[1]) for row in rows) or 1.0
        sy = max(abs(row[2]) for row in rows) or 1.0
    elif normalization == "Radial":
        sx = sy = max(math.hypot(x, y) for _, x, y, _ in rows) or 1.0
    else:
        raise BackendError(_FORBES, f"unsupported field normalization: {normalization}")
    return [(i, x / sx, y / sy, w / total) for i, x, y, w in rows if w > 0]


def _waves(waves: Any, include_all: bool, wavelength: int) -> list[tuple[int, float]]:
    count = int(waves.NumberOfWavelengths)
    _integer(_FORBES, "wavelength", wavelength, 0, count)
    selected = []
    for i in range(1, count + 1):
        wave = waves.GetWavelength(i)
        if wavelength and i != wavelength:
            continue
        if not wavelength and not include_all and not wave.IsPrimary:
            continue
        weight = float(wave.Weight)
        if not math.isfinite(weight) or weight < 0:
            raise BackendError(_FORBES, f"invalid weight for wavelength {i}")
        if weight > 0:
            selected.append((i, weight))
    if not selected:
        raise BackendError(_FORBES, "no positive-weight wavelengths selected")
    total = math.fsum(w for _, w in selected)
    return [(i, w / total) for i, w in selected]


class _Group(NamedTuple):
    config: int
    field: int
    hx: float
    hy: float
    wave: int
    weight: float
    points: list[tuple[float, float, float]]


def _write_groups(
    editor: Any,
    types: Any,
    kind: str,
    groups: list[_Group],
    conf: bool,
    comments: bool,
    clear: bool,
) -> None:
    if clear and editor.NumberOfOperands:
        editor.RemoveOperandsAt(1, int(editor.NumberOfOperands))
    # Some versions keep one mandatory blank row after deleting all operands.
    reuse = (
        clear and int(editor.NumberOfOperands) == 1 and editor.GetOperandAt(1).Type == types.BLNK
    )
    if clear and editor.NumberOfOperands and not reuse:
        raise RuntimeError("failed to clear existing merit operands")

    def add(operand_type: Any) -> Any:
        nonlocal reuse
        row = editor.GetOperandAt(1) if reuse else editor.AddOperand()
        reuse = False
        if row.Type != operand_type and row.ChangeType(operand_type) is False:
            raise RuntimeError(f"could not create {operand_type} operand")
        return row

    opd = getattr(types, kind)
    previous = None
    for group in groups:
        if conf and previous != group.config:
            add(types.CONF).GetCellAt(2).IntegerValue = group.config
            previous = group.config
        if comments:
            text = f"Forbes {kind} config {group.config} field {group.field} wave {group.wave}"
            add(types.BLNK).GetCellAt(1).Value = text
        # OPDM/OPDX require contiguous rays for each field and wavelength.
        for px, py, weight in group.points:
            row = add(opd)
            # OPD Param1 (column 2) is inactive, unlike the CONF configuration.
            row.GetCellAt(3).IntegerValue = group.wave
            for col, value in enumerate((group.hx, group.hy, px, py), start=4):
                row.GetCellAt(col).DoubleValue = value
            row.Target = 0.0
            row.Weight = weight * group.weight


def build_operation_map(
    require_system: Callable[[], Any], api: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def sequential(operation: str) -> Any:
        system = require_system()
        if enum_name(system.Mode) != "Sequential":
            raise BackendError(operation, "a sequential optical system is required")
        return system

    def optimization_wizard(
        criterion: str = "RMSSpotRadius",
        reference: str = "Centroid",
        pupil_integration: str = "GaussianQuadrature",
        rings: int = 3,
        grid_size: int = 5,
        arms: int = 6,
        include_all_fields: bool = True,
        wavelength: int = 0,
        add_boundary_constraints: bool = True,
        min_center_thickness: float | None = None,
        max_center_thickness: float | None = None,
        min_edge_thickness: float | None = None,
        clear_existing: bool = True,
    ) -> dict[str, Any]:
        selected = _CRITERIA.get(normalize_name(criterion))
        if selected is None:
            raise BackendError(_WIZARD, f"unknown criterion {criterion!r}")
        data, mode = selected
        ref = {"centroid": "Centroid", "chiefray": "ChiefRay"}.get(normalize_name(reference))
        if ref is None:
            raise BackendError(_WIZARD, "reference must be Centroid or ChiefRay")
        integration = normalize_name(pupil_integration)
        if integration not in {"gaussianquadrature", "rectangulararray"}:
            raise BackendError(_WIZARD, "unknown pupil_integration")
        gaussian = integration == "gaussianquadrature"
        if wavelength != 0:
            raise BackendError(_WIZARD, "SEQOptimizationWizard2 only supports wavelength=0")
        _integer(_WIZARD, "rings", rings, 1, 20)
        _integer(_WIZARD, "grid_size", grid_size, 4, 256)
        if type(arms) is not int or arms not in (6, 8, 10, 12):
            raise BackendError(_WIZARD, "arms must be 6, 8, 10, or 12")
        bounds = {
            "GlassMin": min_center_thickness,
            "GlassMax": max_center_thickness,
            "AirEdgeThickness": min_edge_thickness,
        }
        for key, value in bounds.items():
            if value is not None and (not math.isfinite(value) or value < 0):
                raise BackendError(_WIZARD, f"{key} must be finite and nonnegative")
        if (
            min_center_thickness is not None
            and max_center_thickness is not None
            and min_center_thickness > max_center_thickness
        ):
            raise BackendError(_WIZARD, "min_center_thickness exceeds max_center_thickness")

        editor = sequential(_WIZARD).MFE
        enums = api().Wizards
        wizard = editor.SEQOptimizationWizard2
        wizard.Criterion = getattr(enums.CriterionTypes, data)
        wizard.Type = getattr(enums.OptimizationTypes, mode)
        wizard.Reference = getattr(enums.ReferenceTypes, ref)
        if gaussian:
            wizard.UseGaussianQuadrature = True
            wizard.Rings = rings
            wizard.Arms = getattr(enums.PupilArmsCount, f"Arms_{arms}")
        else:
            wizard.UseRectangularArray = True
            wizard.GridSizeNxN = grid_size
        wizard.UseAllFields = include_all_fields
        if not include_all_fields:
            wizard.FieldNumber = 1
        wizard.UseGlassBoundaryValues = add_boundary_constraints
        wizard.UseAirBoundaryValues = add_boundary_constraints
        if add_boundary_constraints:
            for key, value in bounds.items():
                if value is not None:
                    setattr(wizard, key, float(value))
        wizard.StartAt = 1 if clear_existing else 0
        with _transaction(editor, _WIZARD) as before:
            if wizard.Apply() is False:
                raise RuntimeError("native wizard Apply failed")
            return {
                **_summary(editor, before, clear_existing),
                "criterion": enum_name(wizard.Criterion),
                "optimization_type": enum_name(wizard.Type),
                "reference": enum_name(wizard.Reference),
                "pupil_integration": "GaussianQuadrature" if gaussian else "RectangularArray",
                "rings": int(wizard.Rings) if gaussian else None,
                "arms": arms if gaussian else None,
                "grid_size": None if gaussian else int(wizard.GridSizeNxN),
                "wavelength": 0,
                "include_all_fields": include_all_fields,
                "add_boundary_constraints": add_boundary_constraints,
            }

    def merit_wizard(optimization_goal: str = "RMS_Spot") -> dict[str, Any]:
        if normalize_name(optimization_goal) not in _CRITERIA:
            raise BackendError("merit_wizard", f"unknown optimization_goal {optimization_goal!r}")
        return {
            **optimization_wizard(criterion=optimization_goal),
            "optimization_goal": optimization_goal,
        }

    def forbes_merit_function(
        operand_type: str = "OPDX",
        rings: int = 3,
        arms: int = 6,
        include_all_wavelengths: bool = True,
        wavelength: int = 0,
        include_all_configurations: bool = True,
        clear_existing: bool = True,
        add_comments: bool = True,
        use_radau_for_axial: bool = True,
        assume_symmetry: bool = True,
    ) -> dict[str, Any]:
        kind = operand_type.strip().upper()
        if kind not in {"OPDC", "OPDM", "OPDX"}:
            raise BackendError(_FORBES, "operand_type must be OPDC, OPDM, or OPDX")
        _integer(_FORBES, "rings", rings, 1, 64)
        _integer(_FORBES, "arms", arms, 2, 128)
        if arms % 2:
            raise BackendError(_FORBES, "arms must be even")
        system = sequential(_FORBES)
        mce = system.MCE
        original = int(mce.CurrentConfiguration)
        count = int(mce.NumberOfConfigurations)
        configs = range(1, count + 1) if include_all_configurations else (original,)
        groups: list[_Group] = []
        pupils: dict[tuple[bool, bool], list[tuple[float, float, float]]] = {}
        conf_count = len(configs) if count > 1 else 0
        opd_count = 0

        def select(config: int) -> None:
            if config == int(mce.CurrentConfiguration):
                return
            if (
                mce.SetCurrentConfiguration(config) is False
                or int(mce.CurrentConfiguration) != config
            ):
                raise BackendError(_FORBES, f"could not select configuration {config}")

        # Field and wavelength data can themselves be configuration operands.
        # Preflight every group and restore the selection before touching the MFE.
        try:
            for config in configs:
                select(config)
                data = system.SystemData
                waves = _waves(data.Wavelengths, include_all_wavelengths, wavelength)
                for field, hx, hy, fw in _fields(data.Fields):
                    key = (hx == hy == 0, assume_symmetry and hx == 0)
                    if key not in pupils:
                        pupils[key] = _pupil(rings, arms, *key, use_radau_for_axial)
                    points = pupils[key]
                    for wave, ww in waves:
                        weight = fw * ww / len(configs)
                        groups.append(_Group(config, field, hx, hy, wave, weight, points))
                        opd_count += len(points)
                        if (
                            opd_count + conf_count + (len(groups) if add_comments else 0)
                            > _MAX_ROWS
                        ):
                            raise BackendError(_FORBES, f"merit function exceeds {_MAX_ROWS} rows")
        finally:
            select(original)

        editor = system.MFE
        types = api().Editors.MFE.MeritOperandType
        comment_count = len(groups) if add_comments else 0
        total = opd_count + comment_count + conf_count
        with _transaction(editor, _FORBES) as before:
            _write_groups(editor, types, kind, groups, count > 1, add_comments, clear_existing)
            return {
                **_summary(editor, before, clear_existing, total),
                "operand_type": kind,
                "rings": rings,
                "arms": arms,
                "opd_count": opd_count,
                "configuration_count": len(configs),
                "conf_count": conf_count,
                "comment_count": comment_count,
                "weight_sum": math.fsum(g.weight * w for g in groups for _, _, w in g.points),
            }

    return {
        "optimization_wizard": optimization_wizard,
        "merit_wizard": merit_wizard,
        "forbes_merit_function": forbes_merit_function,
    }
