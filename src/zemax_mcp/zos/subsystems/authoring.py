"""Preview and verify on disposable systems; publish only the reopened lens bytes."""

from __future__ import annotations

import math
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from zemax_mcp.errors import BackendError

from ..interop import PLANO_RADIUS_COMPAT as PLANE
from . import mce_mfe
from .analysis import AnalysisSubsystem
from .authoring_models import CTVA, REAY, Block, Prescription, Template
from .diagnostics import finite
from .review import coordinates, measure, normalized
from .review_models import Measurement, digest, schema
from .settings_lde import SettingsLDEOperations
from .snapshots import Data, Snapshots, compare, read, scratch

_APPROVAL = {
    "apply": {
        "type": "boolean",
        "default": False,
        "description": "Publish a new checkpoint only, never promote.",
    },
    "confirmation": {
        "type": "string",
        "pattern": "^[a-f0-9]{48}$",
        "description": "Single-use preview token; repeat the same request with apply=true.",
    },
}
SPECS: dict[str, tuple[str, str, Data, tuple[str, ...]]] = {
    "apply_prescription": (
        "Preview or checkpoint a fresh centered Standard prescription (owned sequential, mm).",
        "sequential",
        {"prescription": schema(Prescription), **_APPROVAL},
        ("prescription",),
    ),
    "add_operands": (
        "Append ordered rows on a copy. Preview or checkpoint; explicit waves, target and weight.",
        "optimization",
        {"operands": schema(Block)["properties"]["operands"], **_APPROVAL},
        ("operands",),
    ),
    "load_template": (
        "Preview or checkpoint an original, unoptimized SCHOTT teaching seed on a fresh copy.",
        "sequential",
        {"template": schema(Template), **_APPROVAL},
        ("template",),
    ),
}


def _require(ok: bool, why: str) -> None:
    if not ok:
        raise BackendError("authoring", why)


def _match(expected: Any, actual: Any, what: str) -> None:
    _require(not compare(expected, actual)["count"], f"{what} readback mismatch")


def _build(s: Any, api: Callable[[], Any], p: Prescription) -> None:
    _require(s.New(False) is not False and s.LDE.NumberOfSurfaces == 3, "fresh lens required")
    settings = SettingsLDEOperations(lambda: s, api)
    settings.set_system_units(p.lensUnits)
    settings.set_aperture(p.apertureValue, p.apertureType)
    settings.set_wavelengths(
        [w.model_dump() for w in p.wavelengths], primary_wavelength=p.primaryWavelength
    )
    settings.set_fields(
        [f.model_dump() for f in p.fields],
        field_type=p.fieldType,
        normalization="Radial",
        vignetting="clear",
    )
    settings.add_material_catalog(p.catalog)
    _glasses(s, p, assigned=False)
    for i in range(2, len(p.surfaces) + 1):
        settings.insert_surface(i)
    for i, row in enumerate(p.surfaces, 1):
        settings.set_surface_common(
            i,
            radius=math.inf if row.radius == PLANE else row.radius,
            thickness=row.thickness,
            material=row.material or None,
            semi_diameter=row.semiDiameter,
        )
    s.LDE.GetSurfaceAt(p.stopSurface).IsStop = True
    settings.set_ray_aiming(p.rayAiming)


def _glasses(s: Any, p: Prescription, *, assigned: bool) -> Data:
    cats = s.SystemData.MaterialCatalogs
    names = {row.material for row in p.surfaces if row.material}
    matches = {name: [] for name in names}  # type: dict[str,list[str]]
    for cat in cats.GetCatalogsInUse():
        if cat:
            for name in names.intersection(cats.GetMaterialsInCatalog(cat)):
                matches[name].append(str(cat).upper())
    _require(all(x == [p.catalog.upper()] for x in matches.values()), "unknown or ambiguous glass")
    indices: Data = {}
    if assigned:
        for i, row in enumerate(p.surfaces, 1):
            if row.material:
                ok, name, nd, vd, _ = s.LDE.GetGlass(i)
                _require(bool(ok) and str(name) == row.material and nd > 1, "unresolved glass")
                indices[row.material] = {"nd": finite(nd), "vd": finite(vd)}
    return indices


def _verify(s: Any, api: Callable[[], Any], p: Prescription) -> Data:
    c = coordinates(s)
    expected = {
        "lensUnits": p.lensUnits,
        "afocal": False,
        "aiming": p.rayAiming,
        "fieldType": p.fieldType,
        "normalization": "Radial",
        "fields": [
            dict(x=f.x, y=f.y, weight=f.weight, ignore=False, vignette=[0] * 5) for f in p.fields
        ],
        "waves": [
            dict(um=w.wavelength, weight=w.weight, primary=i == p.primaryWavelength)
            for i, w in enumerate(p.wavelengths, 1)
        ],
    }
    _match(expected, {k: c[k] for k in expected}, "coordinates")
    a = s.SystemData.Aperture
    _match(
        ["EntrancePupilDiameter", p.apertureValue],
        [str(a.ApertureType), float(a.ApertureValue)],
        "aperture",
    )
    rows = SettingsLDEOperations(lambda: s, api).lde_summary()["surfaces"]
    _require(
        len(rows) == len(p.surfaces) + 2
        and rows[0]["thickness"] >= 1e18
        and s.MCE.NumberOfConfigurations == 1,
        "expected axial infinity and single configuration",
    )
    for i, actual in enumerate(rows):
        wanted: Data = {"radius": PLANE, "material": "", "conic": 0, "is_stop": i == p.stopSurface}
        if 0 < i < len(rows) - 1:
            row = p.surfaces[i - 1]
            wanted.update(radius=row.radius, thickness=row.thickness, material=row.material)
            if row.semiDiameter is not None:
                wanted["semi_diameter"] = row.semiDiameter
        _match(wanted, {k: actual[k] for k in wanted}, f"surface {i}")
    w = p.primaryWavelength
    evidence = {
        metric + "Mm": finite(measure(s, api, c, Measurement(metric=metric), 1, w)["value"])
        for metric in ("efl", "bfl")
    }
    rays = [[*normalized(c, i), 0.0, 0.0] for i in range(1, len(p.fields) + 1)]
    traced = AnalysisSubsystem(lambda: s, api).batch_ray_trace(rays=rays, wavelength=w)["results"]
    _require(len(traced) == len(rays), "missing field rays")
    fields = []
    for i, ray in enumerate(traced, 1):
        _require(
            ray["success"] and not ray["error_code"] and not ray["vignette_code"],
            "failed or vignetted chief ray",
        )
        fields.append({"field": i, "chiefXMm": finite(ray["x"]), "chiefYMm": finite(ray["y"])})
    return {
        **evidence,
        "primaryWavelength": w,
        "fields": fields,
        "glasses": _glasses(s, p, assigned=True),
    }


def _append(s: Any, api: Callable[[], Any], block: Block) -> Data:
    image = int(s.LDE.NumberOfSurfaces) - 1
    waves = int(s.SystemData.Wavelengths.NumberOfWavelengths)
    for row in block.operands:
        if not isinstance(row, CTVA):
            _require(row.int2 <= waves, "wavelength out of range")
        if isinstance(row, CTVA):
            _require(row.int1 < image, "physical surface required")
        if isinstance(row, REAY):
            _require(row.int1 <= image, "surface out of range")
            if str(s.SystemData.Fields.Normalization) == "Radial":
                _require(math.hypot(row.data1, row.data2) <= 1 + 1e-12, "outside radial field")
    ops = mce_mfe.build_operation_map(lambda: s, api)
    before = ops["get_merit_function"](include_values=False)["operands"]
    expected: list[Data] = []
    for row in block.operands:
        cells = row.model_dump(exclude={"schemaVersion", "operandType"})
        cells["operand_type"] = row.operandType
        ops["add_operand"](**cells)
        expected.append({**cells, "row": len(before) + len(expected) + 1})
    merit = finite(s.MFE.CalculateMeritFunction())
    all_rows = ops["get_merit_function"](include_values=False)["operands"]
    _match(before, all_rows[: len(before)], "existing merit rows")
    actual = ops["get_merit_function"](start_row=len(before) + 1, include_values=True)["operands"]
    _require(
        len(actual) == len(expected) and len(all_rows) == len(before) + len(expected),
        "wrong row count",
    )
    for wanted, got in zip(expected, actual, strict=True):
        _match(wanted, {k: got[k] for k in wanted}, "merit row")
        finite(got["value"])
    return {"merit": merit, "rows": actual}


def _run(
    v: Snapshots,
    name: str,
    request: Prescription | Block | Template,
    apply: bool,
    confirmation: str | None,
) -> Data:
    _require(
        type(apply) is bool and apply == (confirmation is not None),
        "apply requires preview confirmation",
    )
    source = v.source()
    _require(str(source.Mode) == "Sequential" and not v.blocked, "requires owned sequential source")
    before = v.binding(source)
    key = digest([name, before, request.model_dump()])
    if apply:
        v.confirm(key, confirmation)
    else:
        v.pending = None
    v.store.reserve()
    api = v.backend._api
    with TemporaryDirectory(dir=v.store.folder()) as folder, scratch(source) as s:
        if isinstance(request, Block):
            _require(s.MCE.NumberOfConfigurations == 1, "single configuration required")
            _match(v.capture(source), v.capture(s), "scratch")
            result = _append(s, api, request)
            prescription = None
        else:
            prescription = request.prescription() if isinstance(request, Template) else request
            _build(s, api, prescription)
            result = {
                "prescription": prescription.model_dump(),
                "performance": _verify(s, api, prescription),
            }
        state = v.capture(s)
        path = Path(folder) / "candidate.zos"
        _require(
            s.SaveAs(str(path)) is not False and Path(s.SystemFile) == path, "scratch save failed"
        )
        data = read(path)
        verify = Path(folder) / "verify.zos"
        verify.write_bytes(data)
        v.load(s, verify, state)
        if prescription is not None:
            _match(result["performance"], _verify(s, api, prescription), "reopened performance")
    _require(v.binding(source) == before, "source changed during authoring")
    result.update(sourceFingerprint=before, engine=v.engine(), applied=apply)
    if not apply:
        return {**result, "confirmation": v.confirm(key, None)}
    # Publish the exact verified bytes, only after native Close and workspace cleanup.
    meta = {
        "schemaVersion": "1.0",
        "label": name,
        "parentId": None,
        "created": datetime.now(UTC).isoformat(),
        "engine": v.engine(),
        "kind": "lens-only",
        "nonce": secrets.token_hex(16),
        "dependencies": {
            "materials": state["materials"],
            "externalFiles": "not bundled or verified",
        },
        "state": state,
    }
    return {**result, "candidateId": v.store.publish(meta, data)}


def build_operation_map(v: Snapshots) -> dict[str, Callable[..., Data]]:
    def apply_prescription(
        *, prescription: Data, apply: bool = False, confirmation: str | None = None
    ) -> Data:
        return _run(
            v, "apply_prescription", Prescription.model_validate(prescription), apply, confirmation
        )

    def add_operands(
        *, operands: list[Data], apply: bool = False, confirmation: str | None = None
    ) -> Data:
        return _run(
            v, "add_operands", Block.model_validate({"operands": operands}), apply, confirmation
        )

    def load_template(
        *, template: Data, apply: bool = False, confirmation: str | None = None
    ) -> Data:
        return _run(v, "load_template", Template.model_validate(template), apply, confirmation)

    return {
        "apply_prescription": apply_prescription,
        "add_operands": add_operands,
        "load_template": load_template,
    }
