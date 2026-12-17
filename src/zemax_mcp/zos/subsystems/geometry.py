"""Sequential geometry, local alignment and environmental settings (Batch 7)."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.protocol import ApplicationOwnership

from .diagnostics import Result, context, sequential

_SURFACE = {
    "surfaceNumber": {
        "type": "integer",
        "minimum": 1,
        "description": "Physical surface (not object or image)",
    }
}
_MAPS = {
    "sag": ("SurfaceSag", "SurfaceSag", "mm"),
    "xSlope": ("SurfaceSlope", "XSlope", "dimensionless"),
    "tangentialCurvature": ("SurfaceCurvature", "TangentialCurvature", "1/mm"),
}
_APERTURES = {
    "None": {},
    "CircularAperture": {"minimum_radius": "MinimumRadius", "maximum_radius": "MaximumRadius"},
    "RectangularAperture": {"x_half_width": "XHalfWidth", "y_half_width": "YHalfWidth"},
}
_DECENTER = {"decenter_x": "ApertureXDecenter", "decenter_y": "ApertureYDecenter"}
_OFFSETS = {
    f"{side}_{kind}_{axis}": f"{side.title()}Surface{kind.title()}{axis.upper()}"
    for side in ("before", "after")
    for kind, axes in (("decenter", "xy"), ("tilt", "xyz"))
    for axis in axes
}
_ENV = {
    "temperatureC": {
        "type": "number",
        "minimum": -100,
        "maximum": 100,
        "description": "Temperature in degrees Celsius",
    },
    "pressureAtm": {
        "type": "number",
        "minimum": 0,
        "maximum": 10,
        "description": "Pressure in atmospheres; zero is vacuum",
    },
    "adjustIndexToEnvironment": {"type": "boolean", "description": "False requires 20 C and 1 atm"},
}

SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    "get_sag": (
        "Get native sag and alternate sag on a Standard surface; success is not an aperture test.",
        "sequential",
        {
            **_SURFACE,
            "points": {
                "type": "array",
                "minItems": 1,
                "maxItems": 256,
                "description": "1-256 local [x,y] pairs in lens units",
                "items": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 2,
                    "maxItems": 2,
                },
            },
        },
        ("surfaceNumber", "points"),
    ),
    "surface_map": (
        "Native 33x33 Standard surface map in an owned mm system; no removal or axis reversal.",
        "sequential",
        {
            **_SURFACE,
            "mapType": {
                "type": "string",
                "enum": list(_MAPS),
                "description": "Sag, X slope or tangential curvature",
            },
        },
        ("surfaceNumber", "mapType"),
    ),
    "get_surface_aperture": (
        "Read None, circular or rectangular aperture and pickup on a Standard surface.",
        "sequential",
        _SURFACE,
        ("surfaceNumber",),
    ),
    "set_surface_aperture": (
        "Replace a Standard surface aperture on an owned, unconfigured lens. No pickups.",
        "sequential",
        {
            **_SURFACE,
            "apertureType": {
                "type": "string",
                "enum": list(_APERTURES),
                "description": "None clears the aperture",
            },
            "minimumRadius": {"type": "number", "description": "Circular inner radius (default 0)"},
            "maximumRadius": {"type": "number", "description": "Required circular outer radius"},
            "xHalfWidth": {"type": "number", "description": "Required rectangular X half-width"},
            "yHalfWidth": {"type": "number", "description": "Required rectangular Y half-width"},
            "decenterX": {"type": "number", "description": "X offset in lens units (default 0)"},
            "decenterY": {"type": "number", "description": "Y offset in lens units (default 0)"},
        },
        ("surfaceNumber", "apertureType"),
    ),
    "get_surface_tilt_decenter": (
        "Read local before/after order, offsets, pickup mode and coordinate return.",
        "sequential",
        _SURFACE,
        ("surfaceNumber",),
    ),
    "set_surface_tilt_decenter": (
        "Patch explicit Standard surface offsets on an owned, unconfigured lens; preserve order.",
        "sequential",
        {
            **_SURFACE,
            **{
                side + kind + axis: {
                    "type": "number",
                    "description": "Degrees, magnitude < 90"
                    if kind == "Tilt"
                    else "Decenter in lens units",
                }
                for side in ("before", "after")
                for kind, axes in (("Decenter", "XY"), ("Tilt", "XYZ"))
                for axis in axes
            },
        },
        ("surfaceNumber",),
    ),
    "get_environment": (
        "Read sequential temperature (C), pressure (atm) and index adjustment.",
        "settings",
        {},
        (),
    ),
    "set_environment": (
        "Set all environment values on an owned, unconfigured sequential lens.",
        "settings",
        _ENV,
        tuple(_ENV),
    ),
}


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise BackendError("geometry", message)


def _number(value: Any) -> float:
    _require(type(value) in (int, float) and math.isfinite(value), "expected finite numeric value")
    return float(value)


def _edit(read: Callable[[], Result], write: Callable[[Result], None], changes: Result) -> Result:
    """Check the full affected state; a native setter can ignore or clamp a value."""
    old = read()
    desired = {**old, **changes}
    if old == desired:
        return old
    try:
        write(desired)
        actual = read()
        _require(actual == desired, "native readback mismatch")
        return actual
    except Exception as error:
        try:
            write(old)
            _require(read() == old, "restore readback mismatch")
        except Exception as rollback:
            raise BackendError(
                "geometry", "edit and rollback failed; inspect lens before use"
            ) from rollback
        raise BackendError(
            "geometry", f"edit failed ({type(error).__name__}); values restored"
        ) from error


def _grid(results: Any) -> Result:
    _require(results.NumberOfDataGrids == 1, "expected one surface grid")
    grid = results.GetDataGrid(0)
    _require(grid.Nx == grid.Ny == 33, "unexpected surface grid dimensions")
    _require(_number(grid.Dx) > 0 and _number(grid.Dy) > 0, "invalid surface grid spacing")
    raw = grid.Values
    rows: list[list[float | None]] = []
    mask: list[list[bool]] = []
    for y in range(33):
        row = [float(raw[y, x]) for x in range(33)]
        mask.append([math.isfinite(v) for v in row])
        rows.append([v if math.isfinite(v) else None for v in row])
    count = sum(sum(r) for r in mask)
    _require(count > 0, "no valid surface samples")
    return {
        "shape": [33, 33],
        "values": rows,
        "valid_mask": mask,
        "valid_samples": count,
        "axis_convention": "rows Y increasing, columns X increasing (mm)",
        "x": [_number(grid.MinX + i * grid.Dx) for i in range(33)],
        "y": [_number(grid.MinY + i * grid.Dy) for i in range(33)],
    }


def _aperture(p: Any) -> Result:
    kind = str(p.CurrentType)
    _require(kind in _APERTURES, "unsupported surface aperture type")
    settings = p.CurrentTypeSettings
    _require(str(settings.Type) == kind, "aperture type mismatch")
    dimensions: Result = {}
    if kind != "None":
        shape = getattr(settings, "_S_" + kind)
        dimensions = {
            key: _number(getattr(shape, attr))
            for key, attr in (_APERTURES[kind] | _DECENTER).items()
        }
    return {
        "aperture_type": kind,
        "dimensions": dimensions,
        "is_picked_up": bool(p.IsPickedUp),
        "pickup_from": int(p.PickupFrom),
        "read_only": bool(settings.IsReadOnly),
    }


def _alignment(d: Any) -> Result:
    return {
        "enabled": bool(d.BeforeAfterSurfaceEnabled),
        "tilt_units": "degrees",
        "before_order": str(d.BeforeSurfaceOrder),
        "after_order": str(d.AfterSurfaceOrder),
        "after_mode": str(d.AfterSurfaceMode),
        "after_mode_surface": int(d.AfterSurfaceModeSurface),
        "after_mode_surface_is_this": bool(d.AfterSurfaceModeSurfaceIsThis),
        "coordinate_return_enabled": bool(d.CoordinateReturnEnabled),
        "coordinate_return": str(d.CoordinateReturn),
        "coordinate_return_to_surface": int(d.CoordinateReturnToSurface),
        **{key: _number(getattr(d, attr)) for key, attr in _OFFSETS.items()},
    }


def _environment(e: Any) -> Result:
    return {
        "temperature_c": _number(e.Temperature),
        "pressure_atm": _number(e.Pressure),
        "adjust_index_to_environment": bool(e.AdjustIndexToEnvironment),
    }


class Geometry:
    def __init__(
        self, system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
    ) -> None:
        self.system = system
        self.api = api
        self.ownership = ownership

    def _owned(self) -> None:
        _require(self.ownership() == ApplicationOwnership.OWNED, "owned standalone system required")

    def _editable(self, s: Any) -> None:
        self._owned()
        m = s.MCE
        _require(
            m.NumberOfConfigurations == 1
            and all(
                str(m.GetOperandAt(i).Type) == "MOFF" for i in range(1, m.NumberOfOperands + 1)
            ),
            "configuration-controlled lenses not supported",
        )

    def _row(self, number: int, *, edit: bool = False, standard: bool = True) -> tuple[Any, Any]:
        s = sequential(self.system())
        _require(
            type(number) is int and 1 <= number < s.LDE.NumberOfSurfaces - 1,
            "physical surface required",
        )
        row = s.LDE.GetSurfaceAt(number)
        _require(not standard or str(row.Type) == "Standard", "Standard surface required")
        if edit:
            self._editable(s)
            _require(
                all(
                    str(cell.Solve) in ("Fixed", "Automatic")
                    for cell in (row.SemiDiameterCell, row.MechanicalSemiDiameterCell)
                ),
                "protected diameter solve",
            )
        return s, row

    def sag(self, *, surface_number: int, points: list[list[float]]) -> Result:
        s, _ = self._row(surface_number)
        _require(isinstance(points, list) and 1 <= len(points) <= 256, "provide 1..256 XY points")
        xy = []
        for p in points:
            _require(isinstance(p, list) and len(p) == 2, "expected [x,y]")
            xy.append((_number(p[0]), _number(p[1])))
        samples = []
        for x, y in xy:
            ok, z, alternate = s.LDE.GetSag(surface_number, x, y)
            samples.append(
                {
                    "x": x,
                    "y": y,
                    "success": bool(ok),
                    "sag": _number(z) if ok else None,
                    "alternate_sag": _number(alternate)
                    if ok and math.isfinite(alternate)
                    else None,
                }
            )
        return {**context(s), "surface_number": surface_number, "points": samples}

    def surface_map(self, *, surface_number: int, map_type: str) -> Result:
        self._owned()
        s, _ = self._row(surface_number)
        before = context(s)
        _require(
            before["lens_units"] == "Millimeters" and map_type in _MAPS,
            "expected supported map type in mm",
        )
        name, data, units = _MAPS[map_type]
        api = self.api()
        a = api.Analysis
        settings = {
            "Sampling": a.SampleSizes_Pow2Plus1_X.S_33x33,
            "Data": getattr(getattr(a, name + "Data"), data),
            "ShowAs": a.ShowAs.FalseColor,
            "RemoveOption": getattr(a.RemoveOptions, "None"),
            "ConsiderOffAxisAperture": False,
            "ReverseDirection": False,
        }

        def configure(k: Any) -> None:
            _require(k.Surface.SetSurfaceNumber(surface_number) is None, "surface selection failed")
            for key, value in settings.items():
                getattr(k, key)
                setattr(k, key, value)
            _require(
                k.Surface.GetSurfaceNumber() == surface_number
                and all(getattr(k, n) == v for n, v in settings.items()),
                "surface map readback mismatch",
            )

        # A native analysis dirties a saved system, so use an isolated copy only.
        count = s.TheApplication.NumberOfOpticalSystems
        copy = s.CopySystem()
        _require(copy is not None and copy.SystemID != s.SystemID, "isolated copy unavailable")
        try:
            state = context(copy)
            _require(
                all(state[k] == v for k, v in before.items() if k != "needs_save"),
                "copy state mismatch",
            )
            result = AnalysisRunner(copy, api).run(
                name, factory_name="New_" + name, configure=configure, extract=_grid
            )
        finally:
            _require(
                copy.Close(False) and count == s.TheApplication.NumberOfOpticalSystems,
                "failed to release analysis copy",
            )
            _require(context(s) == before, "original state changed during analysis")
        return {
            **before,
            "surface_number": surface_number,
            "map_type": map_type,
            "units": units,
            "settings": {k: v if isinstance(v, bool) else str(v) for k, v in settings.items()},
            **result,
        }

    def aperture(self, *, surface_number: int) -> Result:
        s, row = self._row(surface_number)
        return {**context(s), "surface_number": surface_number, **_aperture(row.ApertureData)}

    def set_aperture(
        self,
        *,
        surface_number: int,
        aperture_type: str,
        minimum_radius: float | None = None,
        maximum_radius: float | None = None,
        x_half_width: float | None = None,
        y_half_width: float | None = None,
        decenter_x: float | None = None,
        decenter_y: float | None = None,
    ) -> Result:
        s, row = self._row(surface_number, edit=True)
        p = row.ApertureData
        _require(
            not p.IsPickedUp and not p.CurrentTypeSettings.IsReadOnly, "protected surface aperture"
        )
        _require(aperture_type in _APERTURES, "unsupported aperture type")
        supplied = {
            "minimum_radius": minimum_radius,
            "maximum_radius": maximum_radius,
            "x_half_width": x_half_width,
            "y_half_width": y_half_width,
            "decenter_x": decenter_x,
            "decenter_y": decenter_y,
        }
        dims = {k: _number(v) for k, v in supplied.items() if v is not None}
        if aperture_type != "None":
            dims.setdefault("decenter_x", 0.0)
            dims.setdefault("decenter_y", 0.0)
        if aperture_type == "CircularAperture":
            dims.setdefault("minimum_radius", 0.0)
            _require(
                0 <= dims["minimum_radius"] < dims.get("maximum_radius", 0.0),
                "require 0 <= inner < outer radius",
            )
        if aperture_type == "RectangularAperture":
            _require(
                dims.get("x_half_width", 0.0) > 0 and dims.get("y_half_width", 0.0) > 0,
                "positive half widths required",
            )
        _require(
            dims.keys()
            <= (_APERTURES[aperture_type] | (_DECENTER if aperture_type != "None" else {})).keys(),
            "irrelevant aperture parameters",
        )
        types = self.api().Editors.LDE.SurfaceApertureTypes

        def write(state: Result) -> None:
            kind = state["aperture_type"]
            k = p.CreateApertureTypeSettings(getattr(types, kind))
            _require(
                str(k.Type) == kind and not k.IsReadOnly, "cannot create writable aperture settings"
            )
            if kind != "None":
                shape = getattr(k, "_S_" + kind)
                for key, attr in (_APERTURES[kind] | _DECENTER).items():
                    setattr(shape, attr, state["dimensions"][key])
            _require(p.ChangeApertureTypeSettings(k), "native aperture change rejected")

        result = _edit(
            lambda: _aperture(p), write, {"aperture_type": aperture_type, "dimensions": dims}
        )
        return {**context(s), "surface_number": surface_number, **result}

    def alignment(self, *, surface_number: int) -> Result:
        s, row = self._row(surface_number, standard=False)
        return {**context(s), "surface_number": surface_number, **_alignment(row.TiltDecenterData)}

    def set_alignment(self, *, surface_number: int, **offsets: float) -> Result:
        s, row = self._row(surface_number, edit=True)
        d = row.TiltDecenterData
        _require(
            d.BeforeAfterSurfaceEnabled
            and str(d.AfterSurfaceMode) == "Explicit"
            and not d.CoordinateReturnEnabled
            and str(d.CoordinateReturn) == "None",
            "explicit mode without coordinate return required",
        )
        _require(
            bool(offsets) and offsets.keys() <= _OFFSETS.keys(), "provide explicit offsets only"
        )
        changes = {k: _number(v) for k, v in offsets.items()}
        _require(
            all(abs(v) < 90 for k, v in changes.items() if "tilt" in k),
            "tilt magnitude must be < 90 degrees",
        )

        def write(state: Result) -> None:
            for key in changes:
                setattr(d, _OFFSETS[key], state[key])

        result = _edit(lambda: _alignment(d), write, changes)
        return {**context(s), "surface_number": surface_number, **result}

    def environment(self) -> Result:
        s = sequential(self.system())
        return {**context(s), **_environment(s.SystemData.Environment)}

    def set_environment(
        self, *, temperature_c: float, pressure_atm: float, adjust_index_to_environment: bool
    ) -> Result:
        s = sequential(self.system())
        self._editable(s)
        e = s.SystemData.Environment
        t, p = _number(temperature_c), _number(pressure_atm)
        _require(-100 <= t <= 100 and 0 <= p <= 10, "expected -100..100 C and 0..10 atm")
        _require(
            type(adjust_index_to_environment) is bool
            and (adjust_index_to_environment or (t, p) == (20.0, 1.0)),
            "disabled adjustment requires 20 C and 1 atm",
        )

        def write(state: Result) -> None:
            # Native setters ignore T/P while disabled; disabling resets both.
            e.AdjustIndexToEnvironment = state["adjust_index_to_environment"]
            if state["adjust_index_to_environment"]:
                e.Temperature = state["temperature_c"]
                e.Pressure = state["pressure_atm"]

        result = _edit(
            lambda: _environment(e),
            write,
            {
                "temperature_c": t,
                "pressure_atm": p,
                "adjust_index_to_environment": adjust_index_to_environment,
            },
        )
        return {**context(s), **result}


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    ops = Geometry(system, api, ownership)
    return {
        "get_sag": ops.sag,
        "surface_map": ops.surface_map,
        "get_surface_aperture": ops.aperture,
        "set_surface_aperture": ops.set_aperture,
        "get_surface_tilt_decenter": ops.alignment,
        "set_surface_tilt_decenter": ops.set_alignment,
        "get_environment": ops.environment,
        "set_environment": ops.set_environment,
    }
