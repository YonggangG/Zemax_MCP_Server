"""Stock-lens lookup, sequential coatings and disposable model transformations."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import gettempdir
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems.diagnostics import Diagnostics

Accessor = Callable[[], Any]
Result = dict[str, Any]
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BackendError("optics", message)


def _number(value: float) -> float:
    _require(type(value) in (int, float) and math.isfinite(value), "expected a finite number")
    return float(value)


def _surface(system: Any, number: int) -> Any:
    _require(str(system.Mode) == "Sequential", "sequential system required")
    _require(
        type(number) is int and 1 <= number < system.LDE.NumberOfSurfaces - 1,
        "expected a physical surface, excluding object and image",
    )
    return system.LDE.GetSurfaceAt(number)


@contextmanager
def _disposable(system: Any, ownership: Accessor, confirmed: bool) -> Iterator[None]:
    """Restrict topology changes to a clean, reloadable temporary checkpoint."""
    _require(confirmed is True, "confirmDisposable=true is required")
    _require(ownership() == ApplicationOwnership.OWNED, "owned standalone system required")
    _require(str(system.Mode) == "Sequential", "sequential system required")
    path = Path(str(system.SystemFile))
    _require(
        not system.NeedsSave
        and not system.IsProjectDirectory
        and path.is_absolute()
        and path.suffix.lower() == ".zos"
        and path.is_file()
        and Path(gettempdir()).resolve() in path.resolve().parent.parents
        and path.stat().st_nlink == 1
        and not path.is_symlink(),
        "save a disposable .zos in a new subdirectory of the temporary folder first",
    )
    _require(
        system.MCE.NumberOfConfigurations == 1
        and system.MCE.NumberOfOperands == 1
        and str(system.MCE.GetOperandAt(1).Type) == "MOFF",
        "a fresh single configuration is required",
    )
    _require(3 <= system.LDE.NumberOfSurfaces <= 64, "expected 1..62 physical surfaces")
    try:
        yield
    except Exception as problem:
        try:
            if not system.LoadFile(str(path), False) or system.NeedsSave:
                raise BackendError("optics", "checkpoint reload rejected")
        except Exception:
            raise BackendError(
                "optics", "edit and rollback failed; discard this disposable system"
            ) from None
        reason = (
            problem.message if isinstance(problem, BackendError) else "native transformation failed"
        )
        raise BackendError("optics", f"{reason}; restored saved checkpoint") from None


def _coating(row: Any) -> Result:
    data = row.CoatingData
    count = int(data.NumberOfLayers)
    _require(0 <= count <= 256, "unsupported coating layer count")
    layers: list[Result] = []
    # GetLayerSettings returns null when multipliers are off. Never enable them on read.
    accessible = count if data.UseLayerMultiplierAndOffsets else 0
    for i in range(1, accessible + 1):
        layer = data.GetLayerSettings(i)
        _require(layer is not None and layer.Layer == i, "missing coating layer settings")
        item: Result = {
            "layer": i,
            "thickness_multiplier": _number(layer.ThicknessMultiplier),
            "index_offset": _number(layer.IndexOffset),
            "extinction_offset": _number(layer.ExtinctionOffset),
        }
        for name in ("Thickness", "Index", "Extinction"):
            status = str(getattr(layer, name + "Status"))
            item[name.lower() + "_status"] = status
            if status == "Pickup":
                item[name.lower() + "_pickup_from"] = int(getattr(layer, name + "PickupFrom"))
        layers.append(item)
    return {
        "surface_number": int(row.SurfaceNumber),
        "coating": str(row.Coating or ""),
        "layer_count": count,
        "use_layer_multiplier_and_offsets": bool(data.UseLayerMultiplierAndOffsets),
        "layers": layers,
    }


def _set_coating(system: Any, surface_number: int, coating: str) -> Result:
    row = _surface(system, surface_number)
    # Bare is an empty editor cell but a literal 'None' in the data proxy.
    _require(
        isinstance(coating, str)
        and len(coating) <= 128
        and coating != "None"
        and (coating or "None") in row.CoatingData.GetAvailableCoatings(),
        "use an exact locally available coating name, or empty for bare",
    )
    cell = row.CoatingCell
    _require(
        cell.IsActive
        and not cell.IsReadOnly
        and cell.Solve is not None
        and str(cell.Solve) == "None"
        and system.MCE.NumberOfConfigurations == 1
        and system.MCE.NumberOfOperands == 1
        and str(system.MCE.GetOperandAt(1).Type) == "MOFF",
        "a writable, fixed coating on a fresh single configuration is required",
    )
    before = _coating(row)
    _require(not before["use_layer_multiplier_and_offsets"], "cannot replace customized layers")
    if before["coating"] == coating:
        return before
    try:
        row.CoatingData.Coating = coating or "None"
        after = _coating(row)
        _require(
            after["coating"] == coating and row.CoatingData.Coating == (coating or "None"),
            "coating readback mismatch",
        )
        return after
    except Exception:
        try:
            row.CoatingData.Coating = before["coating"] or "None"
            _require(_coating(row) == before, "coating rollback mismatch")
        except Exception:
            raise BackendError("set_surface_coating", "coating edit and rollback failed") from None
        raise BackendError(
            "set_surface_coating", "coating edit failed; restored previous coating"
        ) from None


_FILTER_FLAGS = (
    "IncShapeEqui",
    "IncShapeBi",
    "IncShapePlano",
    "IncShapeMeniscus",
    "IncTypeSpherical",
    "IncTypeGRIN",
    "IncTypeAspheric",
    "IncTypeToroidal",
)


def _catalog(
    system: Any,
    *,
    vendor: str,
    min_efl: float,
    max_efl: float,
    min_epd: float,
    max_epd: float,
    limit: int = 10,
) -> Result:
    _require(type(limit) is int and 1 <= limit <= 25, "limit must be 1..25")
    _require(isinstance(vendor, str) and 1 <= len(vendor) <= 100, "provide a vendor name")
    _require(-1e6 <= _number(min_efl) < _number(max_efl) <= 1e6, "invalid EFL range")
    _require(0 < _number(min_epd) < _number(max_epd) <= 1e6, "invalid EPD range")
    tool = system.Tools.OpenLensCatalogs()
    _require(tool is not None, "lens catalog tool unavailable")
    try:
        candidates = [
            str(v) for v in tool.GetAllVendors() if str(v).casefold() == vendor.casefold()
        ]
        _require(len(candidates) == 1, "expected one installed lens vendor")
        selected = candidates[0]
        tool.SelectedVendor = selected
        tool.UseEFL = tool.UseEPD = True
        tool.MinEFL, tool.MaxEFL = float(min_efl), float(max_efl)
        tool.MinEPD, tool.MaxEPD = float(min_epd), float(max_epd)
        tool.SetNumberOfElementsAny()
        for flag in _FILTER_FLAGS:
            setattr(tool, flag, True)
        _require(
            tool.IsValid
            and tool.SelectedVendor == selected
            and tool.UseEFL
            and tool.UseEPD
            and (tool.MinEFL, tool.MaxEFL, tool.MinEPD, tool.MaxEPD)
            == (min_efl, max_efl, min_epd, max_epd)
            and all(getattr(tool, flag) for flag in _FILTER_FLAGS),
            "catalog filter readback mismatch",
        )
        completed = (
            str(tool.RunAndWaitWithTimeout(30.0)) == "Completed"
            if tool.IsAsynchronous
            else bool(tool.Run())
        )
        _require(
            completed and not tool.IsRunning and tool.Succeeded,
            "lens catalog search failed or timed out",
        )
        count = int(tool.MatchingLenses)
        _require(count > 0, "no matching stock lenses")
        results: list[Result] = []
        for i in range(min(count, limit)):
            lens = tool.GetResult(i)
            _require(
                lens is not None and lens.Vendor == selected and bool(lens.LensName),
                "invalid lens catalog result",
            )
            efl, epd = _number(lens.EFL), _number(lens.EPD)
            _require(
                min_efl <= efl <= max_efl and min_epd <= epd <= max_epd,
                "catalog result outside filters",
            )
            results.append(
                {
                    "name": str(lens.LensName),
                    "efl_mm": efl,
                    "epd_mm": epd,
                    "shape": str(lens.Shape),
                    "type": str(lens.Type),
                    "elements": int(lens.NumberOfElements),
                }
            )
        return {
            "vendor": selected,
            "matching_lenses": count,
            "results": results,
            "efl_range_mm": [min_efl, max_efl],
            "epd_range_mm": [min_epd, max_epd],
        }
    finally:
        try:
            if tool.IsRunning and tool.CanCancel:
                tool.Cancel()
        finally:
            _require(tool.Close() is not False, "could not close lens catalog tool")


def _response(system: Any, api: Any, *, surface_number: int, wavelength: int = 1) -> Result:
    row = _surface(system, surface_number)
    waves = system.SystemData.Wavelengths
    _require(
        type(wavelength) is int and 1 <= wavelength <= waves.NumberOfWavelengths,
        "expected a configured one-based wavelength",
    )
    wave = _number(waves.GetWavelength(wavelength).Wavelength)
    # Unlike most analyses, IAS_RTA_Angle takes a zero-based wavelength index in 2025 R1.
    index = wavelength - 1

    def configure(settings: Any) -> None:
        _require(
            settings.Surface.SetSurfaceNumber(surface_number) is None
            and settings.Wavelength.SetWavelengthNumber(index) is None,
            "invalid coating selection",
        )
        settings.MinAngle, settings.MaxAngle = 0.0, 60.0
        settings.ReverseDirection = False
        _require(
            settings.Surface.GetSurfaceNumber() == surface_number
            and settings.Wavelength.GetWavelengthNumber() == index
            and not settings.ReverseDirection
            and (settings.MinAngle, settings.MaxAngle) == (0.0, 60.0),
            "coating selection readback mismatch",
        )

    def extract(results: Any) -> Result:
        # Series zero is the unlabelled graph. Series one is the native numerical table.
        _require(results.NumberOfDataSeries == 2, "missing coating table")
        table = results.GetDataSeries(1)
        labels = ["S-Reflect", "P-Reflect", "S-Transmit", "P-Transmit"]
        x, y = table.XData.Data, table.YData.Data
        _require(
            table.XLabel == "Angle"
            and list(table.SeriesLabels or [])[:4] == labels
            and len(x) == y.GetLength(0) == 401
            and y.GetLength(1) == 14,
            "unrecognized coating table or labels",
        )
        angles = [_number(v) for v in x]
        _require(
            all(math.isclose(angle, i * 0.15, abs_tol=1e-9) for i, angle in enumerate(angles)),
            "incorrect coating angles",
        )
        values = {
            label: [_number(y[i, j]) for i in range(len(x))] for j, label in enumerate(labels)
        }
        _require(
            all(-1e-10 <= v <= 1 + 1e-10 for column in values.values() for v in column),
            "invalid power fractions",
        )
        point = row.GetCoatingPerformanceData()
        _require(point.SurfaceNumber == surface_number, "wrong performance surface")
        point.GetCoatingPerformance(angles[200], wave, api.Editors.DirectionOfRayTravel.inward)
        reference = [
            point.Reflection.S,
            point.Reflection.P,
            point.Transmission.S,
            point.Transmission.P,
        ]
        _require(
            all(
                math.isclose(column[200], v, abs_tol=1e-9)
                for column, v in zip(values.values(), reference, strict=True)
            ),
            "coating table disagrees with native performance at 30 degrees",
        )
        return {
            "configuration": int(system.MCE.CurrentConfiguration),
            "surface_number": surface_number,
            "coating": str(row.Coating or ""),
            "wavelength": wavelength,
            "wavelength_um": wave,
            "direction": "inward",
            "angles_deg": angles,
            "power_fraction": values,
            "reference_30_deg": dict(zip(labels, reference, strict=True)),
        }

    return AnalysisRunner(system, api).run(
        "ReflectionVsAngle",
        factory_name="New_ReflectionVsAngle",
        configure=configure,
        extract=extract,
    )


def _thermal(
    system: Any,
    ownership: Accessor,
    *,
    confirm_disposable: bool,
    min_temperature: float,
    max_temperature: float,
    configurations: int = 3,
) -> Result:
    _require(
        type(configurations) is int and 2 <= configurations <= 10,
        "expected 2..10 new configurations",
    )
    low, high = _number(min_temperature), _number(max_temperature)
    _require(-100 <= low < high <= 200, "temperatures must increase within -100..200 C")
    with _disposable(system, ownership, confirm_disposable):
        editor = system.MCE
        original = _number(system.SystemData.Environment.Temperature)
        before = {
            "configuration_count": int(editor.NumberOfConfigurations),
            "active_configuration": int(editor.CurrentConfiguration),
            "temperatures_c": [original],
            "operand_count": int(editor.NumberOfOperands),
            "pickup_count": 0,
        }
        editor.RunTool_MakeThermal(1, configurations, low, high, True)
        count = int(editor.NumberOfConfigurations)
        _require(
            count == configurations + 1
            and editor.CurrentConfiguration == 1
            and 2 <= editor.NumberOfOperands <= 1024,
            "unexpected thermal configuration count or selection",
        )
        temperatures: list[float] = []
        operands: dict[str, int] = {}
        pickups: dict[str, int] = {}
        for i in range(1, editor.NumberOfOperands + 1):
            row = editor.GetOperandAt(i)
            name = str(row.Type)
            operands[name] = operands.get(name, 0) + 1
            for j in range(1, count + 1):
                cell = row.GetOperandCell(j)
                if name == "TEMP":
                    temperatures.append(_number(cell.DoubleValue))
                solve = str(cell.Solve)
                if solve in ("ThermalPickup", "ConfigPickup"):
                    source = getattr(cell.GetSolveData(), "_S_" + solve).Configuration
                    _require(source == 1 and j > 1, "unexpected pickup source")
                    pickups[solve] = pickups.get(solve, 0) + 1
        expected = [original] + [
            low + i * (high - low) / (configurations - 1) for i in range(configurations)
        ]
        _require(
            len(temperatures) == count
            and all(
                math.isclose(v, t, abs_tol=1e-7)
                for v, t in zip(temperatures, expected, strict=True)
            )
            and pickups.get("ThermalPickup", 0) >= configurations,
            "missing thermal pickups or temperature mismatch",
        )
        return {
            "before": before,
            "after": {
                "configuration_count": count,
                "active_configuration": int(editor.CurrentConfiguration),
                "temperatures_c": temperatures,
                "operand_count": int(editor.NumberOfOperands),
                "operand_types": operands,
                "pickup_count": sum(pickups.values()),
                "pickup_types": pickups,
                "pickup_source_configuration": 1,
            },
        }


def _tilt(
    system: Any,
    api: Any,
    ownership: Accessor,
    *,
    confirm_disposable: bool,
    first_surface: int,
    last_surface: int,
    tilt_y: float,
    decenter_x: float = 0.0,
    pivot_z: float = 0.0,
) -> Result:
    angle, shift, pivot = _number(tilt_y), _number(decenter_x), _number(pivot_z)
    _require(
        0 < abs(angle) <= 30 and abs(shift) <= 100 and abs(pivot) <= 100,
        "nonzero Y tilt up to 30 degrees; decenter and pivot within +/-100 lens units",
    )
    _require(
        type(first_surface) is int
        and type(last_surface) is int
        and 2 <= first_surface < last_surface < system.LDE.NumberOfSurfaces - 1,
        "expected a physical surface group after surface 1",
    )
    lde = system.LDE
    _require(
        lde.StopSurface < first_surface
        and all(
            str(lde.GetSurfaceAt(i).TypeName) == "Standard"
            and str(lde.GetSurfaceAt(i).ThicknessCell.Solve) == "Fixed"
            for i in range(1, lde.NumberOfSurfaces - 1)
        ),
        "requires standard surfaces with fixed thicknesses and an upstream stop",
    )
    matrices = Diagnostics(lambda: system, lambda: api)

    def frame(number: int) -> Result:
        matrix = matrices.matrix(surface_number=number)
        return {key: matrix[key] for key in ("surface_number", "origin", "rotation")}

    with _disposable(system, ownership, confirm_disposable):
        before: Result = {
            "surface_count": int(lde.NumberOfSurfaces),
            "stop": int(lde.StopSurface),
            "first": frame(first_surface),
            "downstream": frame(last_surface + 1),
        }
        settings = lde.GetTool_TiltDecenterElements()
        settings.FirstSurface, settings.LastSurface = first_surface, last_surface
        settings.DecenterX, settings.DecenterY = shift, 0.0
        settings.TiltX, settings.TiltY, settings.TiltZ = 0.0, angle, 0.0
        settings.PivotX, settings.PivotY, settings.PivotZ = 0.0, 0.0, pivot
        settings.GlobalCoordinates = False
        settings.Order = api.Editors.LDE.TiltDecenterOrderType.Decenter_Tilt
        _require(
            (
                settings.FirstSurface,
                settings.LastSurface,
                settings.TiltY,
                settings.DecenterX,
                settings.PivotZ,
            )
            == (first_surface, last_surface, angle, shift, pivot)
            and not settings.GlobalCoordinates
            and str(settings.Order) == "Decenter_Tilt",
            "tilt settings readback mismatch",
        )
        status = lde.RunTool_TiltDecenterElements(settings)
        _require(status is None, "native group tilt rejected")
        # A nonzero pivot inserts a leading spacer in addition to two breaks and a return spacer.
        start = first_surface + int(pivot != 0)
        end = start + (last_surface - first_surface) + 2
        _require(
            lde.NumberOfSurfaces == before["surface_count"] + 3 + int(pivot != 0)
            and lde.StopSurface == before["stop"]
            and all(str(lde.GetSurfaceAt(i).TypeName) == "Coordinate Break" for i in (start, end)),
            "unexpected tilt topology",
        )
        pickup = lde.GetSurfaceAt(end).ThicknessCell.GetSolveData()._S_SurfacePickup
        _require(
            pickup.Surface == end - 1
            and pickup.ScaleFactor == -1
            and str(lde.GetSurfaceAt(end - 1).ThicknessCell.Solve) == "Position",
            "missing coordinate return references",
        )
        downstream = frame(end + 2)
        for key in ("origin", "rotation"):
            for actual, expected in zip(downstream[key], before["downstream"][key], strict=True):
                if key == "origin":
                    actual, expected = [actual], [expected]
                _require(
                    all(
                        math.isclose(a, b, abs_tol=1e-8)
                        for a, b in zip(actual, expected, strict=True)
                    ),
                    "downstream frame not restored",
                )
        return {
            "before": before,
            "after": {
                "surface_count": int(lde.NumberOfSurfaces),
                "stop": int(lde.StopSurface),
                "first": frame(start + 1),
                "last_surface": end - 1,
                "coordinate_breaks": [start, end],
                "return_pickup_surface": int(pickup.Surface),
                "downstream": downstream,
            },
            "lens_units": str(system.SystemData.Units.LensUnits),
            "local_pivot_z": pivot,
            "tilt_y_deg": angle,
            "decenter_x": shift,
        }


def _snapshot_response(
    system: Any, api: Any, ownership: Accessor, *, surface_number: int, wavelength: int = 1
) -> Result:
    # The native analysis sets NeedsSave even on an untouched bare singlet in 2025 R1.
    _require(ownership() == ApplicationOwnership.OWNED, "owned standalone system required")
    _surface(system, surface_number)
    _require(
        type(wavelength) is int
        and 1 <= wavelength <= system.SystemData.Wavelengths.NumberOfWavelengths,
        "expected a configured one-based wavelength",
    )
    snapshot = system.CopySystem()
    _require(
        snapshot is not None and snapshot.SystemID != system.SystemID,
        "could not isolate the coating analysis",
    )
    try:
        _require(
            snapshot.MCE.CurrentConfiguration == system.MCE.CurrentConfiguration,
            "snapshot configuration mismatch",
        )
        return _response(snapshot, api, surface_number=surface_number, wavelength=wavelength)
    finally:
        _require(bool(snapshot.Close(False)), "could not close coating snapshot")


def build_operation_map(
    system: Accessor, api: Accessor, ownership: Accessor
) -> dict[str, Callable[..., Any]]:
    return {
        "search_lens_catalogs": lambda **kw: _catalog(system(), **kw),
        "get_surface_coating": lambda surface_number: _coating(_surface(system(), surface_number)),
        "set_surface_coating": lambda **kw: _set_coating(system(), **kw),
        "coating_response": lambda **kw: _snapshot_response(system(), api(), ownership, **kw),
        "make_thermal": lambda **kw: _thermal(system(), ownership, **kw),
        "tilt_decenter_elements": lambda **kw: _tilt(system(), api(), ownership, **kw),
    }


_SURFACE = {
    "surfaceNumber": {
        "type": "integer",
        "minimum": 1,
        "description": "Physical LDE surface, excluding image",
    }
}
_CONFIRM = {
    "confirmDisposable": {
        "type": "boolean",
        "description": "Confirm disposable .zos in a temp subfolder; owned standalone only",
    }
}
SPECS.update(
    {
        "search_lens_catalogs": (
            "Search installed stock lenses by vendor, EFL and EPD in mm; no insertion or load.",
            "glass",
            {
                "vendor": {"type": "string", "description": "Installed vendor name, e.g. THORLABS"},
                "minEfl": {"type": "number", "description": "Minimum EFL (mm)"},
                "maxEfl": {"type": "number", "description": "Maximum EFL (mm)"},
                "minEpd": {"type": "number", "description": "Positive minimum EPD (mm)"},
                "maxEpd": {"type": "number", "description": "Maximum EPD (mm)"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 25,
                    "default": 10,
                    "description": "Maximum specifications returned",
                },
            },
            ("vendor", "minEfl", "maxEfl", "minEpd", "maxEpd"),
        ),
        "get_surface_coating": (
            "Read coating name, layer count and enabled layer settings.",
            "sequential",
            _SURFACE,
            ("surfaceNumber",),
        ),
        "set_surface_coating": (
            "Assign a local coating on a fresh single configuration; no file edits.",
            "sequential",
            {
                **_SURFACE,
                "coating": {
                    "type": "string",
                    "description": "Exact available name or empty string for bare",
                },
            },
            ("surfaceNumber", "coating"),
        ),
        "coating_response": (
            "Inward S/P reflection and transmission, 0-60 degrees; owned standalone only.",
            "analysis",
            {
                **_SURFACE,
                "wavelength": {
                    "type": "integer",
                    "minimum": 1,
                    "default": 1,
                    "description": "One-based configured wavelength",
                },
            },
            ("surfaceNumber",),
        ),
        "make_thermal": (
            "Add thermal pickups and configurations on a saved single-configuration lens.",
            "configuration",
            {
                **_CONFIRM,
                "minTemperature": {
                    "type": "number",
                    "description": "Minimum temperature (°C), at least -100",
                },
                "maxTemperature": {
                    "type": "number",
                    "description": "Maximum temperature (°C), at most 200",
                },
                "configurations": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": 10,
                    "default": 3,
                    "description": "New configurations, excluding original",
                },
            },
            ("confirmDisposable", "minTemperature", "maxTemperature"),
        ),
        "tilt_decenter_elements": (
            "Decenter then tilt a standard group after the stop using coordinate breaks.",
            "sequential",
            {
                **_CONFIRM,
                "firstSurface": {
                    "type": "integer",
                    "minimum": 2,
                    "description": "First group surface",
                },
                "lastSurface": {
                    "type": "integer",
                    "description": "Last group surface, after first and before image",
                },
                "tiltY": {
                    "type": "number",
                    "description": "Nonzero Y tilt in degrees, magnitude at most 30",
                },
                "decenterX": {
                    "type": "number",
                    "default": 0,
                    "description": "Local X shift in lens units",
                },
                "pivotZ": {
                    "type": "number",
                    "default": 0,
                    "description": "Pivot Z from first vertex, lens units",
                },
            },
            ("confirmDisposable", "firstSurface", "lastSurface", "tiltY"),
        ),
    }
)
