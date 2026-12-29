"""Read-only 2026 application, requirement editor and STAR probes (no FEA imports)."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from zemax_mcp.diagnostic_errors import GuidanceError
from zemax_mcp.version import __version__
from zemax_mcp.zos.protocol import ApplicationOwnership

from .diagnostics import Result, context, finite, sequential
from .review import isolated

_PARAMETERS = (
    "wavelength_primary",
    "wavelength_minimum",
    "wavelength_maximum",
    "F_number",
    "working_F_number",
    "object_space_NA",
    "effective_focal_length",
    "image_plane_diameter",
    "paraxial_magnification",
    "entrance_pupil_diameter",
    "physical_stop_diameter",
    "exit_pupil_diameter",
    "entrance_pupil_position",
    "exit_pupil_position",
    "fov_full_radial",
    "fov_full_x",
    "fov_full_y",
    "fov_half_radial",
    "fov_half_x",
    "fov_half_y",
    "rms_spot_size",
    "geo_spot_size",
    "rms_wavefront_error",
    "pv_wavefront_error",
    "mtfx_at_spatial_frequency",
    "mtfy_at_spatial_frequency",
    "diffraction_encircled_energy_at_radius",
    "geometric_encircled_energy_at_radius",
    "grid_distortion",
    "psf_fwhm_x",
    "psf_fwhm_y",
    "bounding_box_x",
    "bounding_box_y",
    "bounding_box_z",
    "bounding_box_volume",
    "back_focal_distance",
    "operational_temperature",
    "operational_pressure",
)
_NAME = r"^[A-Za-z0-9][A-Za-z0-9_+.-]{0,39}$"
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    "runtime_health": (
        "Read OpticStudio version, API license/STAR flags, dependency versions"
        " and system state. No serial, paths or model text.",
        "lifecycle",
        {},
        (),
    ),
    "design_metrics": (
        "Read 1-12 native DesignParameterId values with units on a copy. Supply"
        " extraValue for frequency or energy radius, in native units. Not field-specific.",
        "analysis",
        {
            "metrics": {
                "type": "array",
                "minItems": 1,
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string", "enum": list(_PARAMETERS)},
                        "extraValue": {"type": "number", "exclusiveMinimum": 0, "maximum": 10000},
                    },
                },
            },
        },
        ("metrics",),
    ),
    "star_status": (
        "Inspect STAR FEA import, application and point counts by surface. No"
        " paths or changes. Requires enabled STAR and a sequential lens.",
        "analysis",
        {
            "surfaceNumber": {
                "type": "integer",
                "minimum": 1,
                "description": "Physical LDE surface; omit for all (up to 64).",
            }
        },
        (),
    ),
    "star_material": (
        "Get STAR relative-to-air index and dn/dT per degree C; fixed"
        " environmental air at 20 C, both pressures 1 atm. Not a whole-lens thermal simulation.",
        "glass",
        {
            "catalog": {"type": "string", "pattern": _NAME, "default": "SCHOTT"},
            "material": {"type": "string", "pattern": _NAME},
            "wavelengthUm": {
                "type": "number",
                "minimum": 0.4,
                "maximum": 0.7,
                "default": 0.5875618,
            },
            "temperaturesC": {
                "type": "array",
                "minItems": 1,
                "maxItems": 16,
                "uniqueItems": True,
                "items": {"type": "number", "minimum": -80, "maximum": 120},
                "default": [20.0],
            },
        },
        ("material",),
    ),
}


def _package(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _unit(value: Any) -> str:
    return str(value).strip() if value else ""


def _metric(dp: Any, ids: Any, request: Result) -> Result:
    key = request.get("id")
    if key not in _PARAMETERS:
        raise GuidanceError(
            "design_metrics",
            "INVALID_ARGUMENT",
            "Unknown design parameter.",
            "Use the exact DesignParameterId in metrics[].id.",
        )
    enum = getattr(ids, key, None)
    if enum is None:
        return {"id": key, "value": None, "status": "unsupported"}
    meta = dp.GetDesignParameterData(enum)
    if meta is None:
        return {"id": key, "value": None, "status": "unavailable"}
    needs = dp.DesignParameterRequiresExtraValue(enum)
    extra = request.get("extraValue")
    if needs != (extra is not None) or (extra is not None and not 0 < extra <= 10000):
        raise GuidanceError(
            "design_metrics",
            "INVALID_ARGUMENT",
            f"{key} requires a positive extraValue up to 10000."
            if needs
            else f"Omit extraValue for {key}.",
            "Specify spatial frequency for MTF or radius for encircled energy, in native units.",
        )
    result = {"id": key, "name": str(meta.Name), "units": _unit(meta.UnitsShort)}
    if needs:
        result.update(
            extraName=str(meta.ExtraValueName),
            extraUnits=_unit(meta.ExtraValueUnitsShort),
            extraValue=extra,
        )
    # The CHM explicitly specifies NaN for unavailable values / invalid extraValue.
    value = float(dp.GetDesignParameterValueWithExtraValue(enum, float(extra or 0)))
    valid = math.isfinite(value)
    return {**result, "value": value if valid else None, "status": "ok" if valid else "unavailable"}


def _layer(data: Any, imported: bool, applied: bool) -> Result:
    return {
        "imported": bool(imported),
        "applied": bool(applied),
        "points": int(data.NumberOfDataPoints),
    }


def _surface(s: Any, i: int) -> Result:
    star = s.LDE.GetSurfaceAt(i).STARData
    d = star.Deformations.FEAData
    t = star.Temperatures.FEAData
    n = star.DirectIndex.FEAData
    stress = star.Stress.FEAData
    return {
        "surfaceNumber": i,
        "indexDataType": str(star.IndexDataType),
        "deformation": _layer(d, d.AreDeformationsImported, d.AreDeformationsApplied()),
        "temperature": _layer(t, t.AreTemperaturesImported, t.AreTemperaturesApplied()),
        "directIndex": _layer(n, n.IsDirectIndexImported, n.IsDirectIndexApplied()),
        "stress": _layer(stress, stress.IsStressImported, stress.IsStressTensorApplied()),
    }


def _material_row(m: Any, catalog: str, material: str, wave: float, temp: float) -> Result:
    args = (catalog, material, wave, 1.0, 20.0, 1.0, temp)
    n = float(m.GetRefractiveIndex(*args))
    # A bad material can silently return zero, not a CLR exception.
    if not math.isfinite(n) or n <= 0:
        raise GuidanceError(
            "star_material",
            "MATERIAL",
            "No valid index returned by STAR.",
            "Check the installed catalog, material name and wavelength range.",
        )
    derivative = finite(m.GetDNDT(*args, 1.0))
    return {"temperatureC": temp, "indexRelativeToAir": n, "dnDtPerC": derivative}


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Result]]:
    def health() -> Result:
        s = system()
        app = s.TheApplication
        return {
            "serverVersion": __version__,
            "version": [
                getattr(app, key, None)
                for key in ("ZOSMajorVersion", "ZOSMinorVersion", "ZOSSPVersion")
            ],
            "build": str(app.OpticStudioVersion),
            "edition": str(app.LicenseStatus),
            "validApiLicense": bool(app.IsValidLicenseForAPI),
            "subscription": getattr(app, "IsSubscriptionLicense", None),
            "starEnabled": getattr(app, "IsSTARModuleEnabled", None),
            "hasDesignParameters": hasattr(s, "DesignParameters"),
            "systemMode": str(s.Mode),
            "ownership": ownership().value,
            "needsSave": bool(s.NeedsSave),
            "project": bool(s.IsProjectDirectory),
            "systems": int(app.NumberOfOpticalSystems),
            "openAnalyses": int(s.Analyses.NumberOfAnalyses),
            "packages": {k: _package(k) for k in ("mcp", "pythonnet", "pillow", "numpy", "scipy")},
        }

    def parameters(*, metrics: list[Result]) -> Result:
        s = sequential(system())
        if not 1 <= len(metrics) <= 12:
            raise GuidanceError(
                "design_metrics",
                "INVALID_ARGUMENT",
                "Invalid metrics count.",
                "Specify 1 to 12 metrics.",
            )
        if not hasattr(s, "DesignParameters") or not hasattr(api(), "DesignParameterId"):
            raise GuidanceError(
                "design_metrics",
                "API_FEATURE",
                "Design parameters unavailable.",
                "Check the loaded ZOS-API version using zemax_runtime_health.",
            )
        with isolated(s, ownership()) as (copy, _):
            rows = [_metric(copy.DesignParameters, api().DesignParameterId, q) for q in metrics]
            return {
                **context(s),
                "source": "IDesignParameters",
                "metrics": rows,
                "complete": all(r["status"] == "ok" for r in rows),
            }

    def star() -> Any:
        s = sequential(system())
        if ownership() != ApplicationOwnership.OWNED:
            raise GuidanceError(
                "star",
                "OWNERSHIP",
                "Owned standalone required.",
                "Use a separate standalone session.",
            )
        if not getattr(s.TheApplication, "IsSTARModuleEnabled", False):
            raise GuidanceError(
                "star",
                "LICENSE",
                "STAR module not enabled.",
                "Verify module availability with zemax_runtime_health; edition"
                " alone is insufficient.",
            )
        return s

    def status(*, surface_number: int | None = None) -> Result:
        s = star()
        last = int(s.LDE.NumberOfSurfaces) - 2
        if not (1 <= last <= 64 if surface_number is None else 1 <= surface_number <= last):
            raise GuidanceError(
                "star_status",
                "INDEX",
                "Invalid STAR surface selection.",
                "Use a physical surfaceNumber from zemax_lde_summary. Select"
                " one for systems over 64 surfaces.",
            )
        rows = [
            _surface(s, i)
            for i in (range(1, last + 1) if surface_number is None else [surface_number])
        ]
        return {
            "updateMode": str(s.STARSubsystem.UpdateMode),
            "surfaces": rows,
            "configuration": int(s.MCE.CurrentConfiguration),
        }

    def material_data(
        *,
        material: str,
        catalog: str = "SCHOTT",
        wavelength_um: float = 0.5875618,
        temperatures_c: list[float] | None = None,
    ) -> Result:
        temps = [20.0] if temperatures_c is None else temperatures_c
        if not (
            1 <= len(temps) <= 16
            and all(-80 <= t <= 120 for t in temps)
            and 0.4 <= wavelength_um <= 0.7
            and all(re.fullmatch(_NAME, v) for v in (catalog, material))
        ):
            raise GuidanceError(
                "star_material",
                "INVALID_ARGUMENT",
                "Invalid thermal inputs.",
                "Use a catalog identifier, 0.4-0.7 um and 1-16 temperatures within -80..120 C.",
            )
        m = star().STARSubsystem.Materials
        return {
            "catalog": catalog,
            "material": material,
            "wavelengthUm": wavelength_um,
            "environmentC": 20.0,
            "pressureAtm": 1.0,
            "deltaTC": 1.0,
            "samples": [_material_row(m, catalog, material, wavelength_um, t) for t in temps],
        }

    return {
        "runtime_health": health,
        "design_metrics": parameters,
        "star_status": status,
        "star_material": material_data,
    }
