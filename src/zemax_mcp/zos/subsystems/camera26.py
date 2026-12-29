"""Camera sampling, footprint and spectral analyses; scratch only, bounded extraction."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from zemax_mcp.diagnostic_errors import GuidanceError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner

from .analysis import AnalysisSubsystem
from .diagnostics import Result, context, finite, require
from .quality import _map
from .review import coordinates, curve, interpolate, isolated, normalized
from .review_models import Measurement

_FIELDS = {
    "fields": {
        "type": "array",
        "items": {"type": "integer", "minimum": 1},
        "minItems": 1,
        "maxItems": 12,
        "uniqueItems": True,
        "description": "Configured field rows; omit for all (limit 12).",
    }
}
_WAVE = {
    "wavelength": {
        "type": "integer",
        "minimum": 1,
        "description": "Configured wavelength number. Omit for the primary.",
    }
}
_FIELD = {"field": {"type": "integer", "minimum": 1, "default": 1}}
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    "chief_ray_angles": (
        "Trace real central pupil rays to a flat sensor. Local incidence and"
        " signed X/Y slopes in degrees, image coordinates in mm. Owned standalone.",
        "analysis",
        {**_FIELDS, **_WAVE},
        (),
    ),
    "surface_footprint": (
        "Sample a disk in normalized pupil coordinates to one LDE surface."
        " XY bounds and ray failures by field. Not a full clearance test.",
        "analysis",
        {
            **_FIELDS,
            **_WAVE,
            "surfaceNumber": {
                "type": "integer",
                "minimum": 1,
                "description": "Physical surface or image.",
            },
            "rings": {"type": "integer", "minimum": 1, "maximum": 12, "default": 5},
            "includePoints": {"type": "boolean", "default": False},
        },
        ("surfaceNumber",),
    ),
    "sensor_mtf": (
        "Native optical FFT S/T MTF at half Nyquist and Nyquist plus first"
        " MTF50/10 crossings. No extrapolation or detector MTF.",
        "advanced-analysis",
        {
            **_FIELDS,
            "pixelPitchUm": {"type": "number", "minimum": 0.25, "maximum": 100},
            "wavelength": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "0 = polychromatic or a configured wavelength.",
            },
        },
        ("pixelPitchUm",),
    ),
    "rms_spectrum": (
        "Native RMS spot radius in um vs wavelength at the selected field."
        " Centroid, Gauss quadrature. Existing focus, focal mm system.",
        "advanced-analysis",
        _FIELD,
        (),
    ),
    "focus_spectrum": (
        "Compare native chromatic focal shift at 1-5 normalized pupil zones."
        " Includes extrema in mm per zone. At least two distinct wavelengths.",
        "advanced-analysis",
        {
            "zones": {
                "type": "array",
                "minItems": 1,
                "maxItems": 5,
                "uniqueItems": True,
                "items": {"type": "number", "minimum": 0, "maximum": 1},
                "default": [0.0, 0.7],
            }
        },
        (),
    ),
    "geometric_mtf_map": (
        "Native geometric average MTF over a 7 by 5 angular field, no"
        " diffraction. Field 1 must be on axis. Specify full widths in degrees and cycles/mm.",
        "advanced-analysis",
        {
            **_WAVE,
            "frequency": {"type": "number", "minimum": 0.01, "maximum": 1000},
            "width": {"type": "number", "exclusiveMinimum": 0, "maximum": 120},
            "height": {"type": "number", "exclusiveMinimum": 0, "maximum": 120},
        },
        ("frequency", "width", "height"),
    ),
}


def _check(condition: bool, message: str, hint: str, code: str = "PRECONDITION") -> None:
    if not condition:
        raise GuidanceError("camera26", code, message, hint)


def _field_list(c: Result, fields: list[int] | None) -> list[int]:
    count = len(c["fields"])
    result = list(range(1, count + 1)) if fields is None else fields
    _check(
        1 <= len(result) <= 12
        and len(set(result)) == len(result)
        and all(1 <= i <= count for i in result),
        f"Select 1-12 distinct fields from 1..{count}.",
        "Check the current fields using zemax_get_system.",
        "INDEX",
    )
    _check(
        not any(x["ignore"] for x in c["fields"]),
        "Ignored fields are not supported.",
        "Use a test copy with active fields only.",
    )
    return result


def _wave(c: Result, value: int | None, poly: bool = False) -> int:
    w = (
        next((i for i, v in enumerate(c["waves"], 1) if v["primary"]), -1)
        if value is None
        else value
    )
    count = len(c["waves"])
    _check(
        (0 if poly else 1) <= w <= count,
        f"Invalid wavelength number; {count} configured.",
        "Use a configured one-based wavelength number or omit it.",
        "INDEX",
    )
    return w


def _angle(row: Result) -> Result:
    if row["error_code"] or row["vignette_code"]:
        return {
            "valid": False,
            "errorCode": row["error_code"],
            "vignetteCode": row["vignette_code"],
        }
    lx, m, n = (finite(row[x]) for x in "lmn")
    _check(
        math.isclose(math.hypot(lx, m, n), 1, abs_tol=1e-7) and abs(n) > 1e-12,
        "Invalid or grazing image ray.",
        "Examine the ray with zemax_batch_ray_trace.",
    )
    return {
        "valid": True,
        "imageXYmm": [finite(row[x]) for x in "xy"],
        "direction": [lx, m, n],
        "incidenceDeg": math.degrees(math.atan2(math.hypot(lx, m), abs(n))),
        "slopeXDeg": math.degrees(math.atan(lx / n)),
        "slopeYDeg": math.degrees(math.atan(m / n)),
    }


def _trace(a: AnalysisSubsystem, rays: list[list[float]], w: int, to: int = -1) -> list[Result]:
    rows: list[Result] = a.batch_ray_trace(rays=rays, wavelength=w, to_surface=to)["results"]
    _check(
        len(rows) == len(rays)
        and all(r["success"] and r["ray_number"] == j for j, r in enumerate(rows, 1)),
        "Incomplete native ray batch.",
        "Check the surface, ray aiming and pupil coordinates.",
        "RAY_TRACE",
    )
    return rows


def _pupil(rings: int) -> list[tuple[float, float]]:
    _check(1 <= rings <= 12, "Invalid pupil grid.", "Choose 1..12 rings.", "INVALID_ARGUMENT")
    return [
        (i / rings, j / rings)
        for i in range(-rings, rings + 1)
        for j in range(-rings, rings + 1)
        if i * i + j * j <= rings * rings
    ]


def _footprint(rows: list[Result], include: bool) -> Result:
    xy = []
    errors: Counter[int] = Counter()
    vignetted: Counter[int] = Counter()
    for r in rows:
        if r["error_code"]:
            errors[r["error_code"]] += 1
        elif r["vignette_code"]:
            vignetted[r["vignette_code"]] += 1
        else:
            xy.append([finite(r["x"]), finite(r["y"])])
    result: Result = {
        "requested": len(rows),
        "accepted": len(xy),
        "errorsByCode": dict(errors),
        "vignettesByCode": dict(vignetted),
        "boundsXYmm": None,
        "maxRadiusMm": None,
    }
    if xy:
        result.update(
            boundsXYmm=[[min(axis), max(axis)] for axis in zip(*xy, strict=True)],
            maxRadiusMm=max(math.hypot(x, y) for x, y in xy),
        )
    if include:
        result["pointsXYmm"] = xy
    return result


def _cross(points: list[tuple[float, float]], threshold: float) -> float | None:
    for (x1, y1), (x2, y2) in pairwise(points):
        if y1 > threshold >= y2:
            return x1 + (x2 - x1) * (y1 - threshold) / (y1 - y2)
    return None


def _mtf(points: list[tuple[float, float]], nyquist: float) -> Result:
    x = [p[0] for p in points]
    y = [p[1] for p in points]
    _check(
        len(x) > 1
        and x[0] == 0
        and abs(y[0] - 1) < 1e-3
        and all(b > a for a, b in pairwise(x))
        and all(0 <= v <= 1.001 for v in y),
        "Invalid optical MTF samples.",
        "Check the native FFT MTF and system focus.",
    )
    return {
        "atHalfNyquist": interpolate(x, y, nyquist / 2) if nyquist / 2 <= x[-1] else None,
        "atNyquist": interpolate(x, y, nyquist) if nyquist <= x[-1] else None,
        "mtf50": _cross(points, 0.5),
        "mtf10": _cross(points, 0.1),
        "maxNativeFrequency": x[-1],
    }


def _spectrum(r: Any, field: int | None) -> Result:
    require(r.NumberOfDataSeries == 1, "unexpected native curve count")
    g = r.GetDataSeries(0)
    labels = list(g.SeriesLabels)
    x = list(map(finite, g.XData.Data))
    matrix = g.YData.Data
    _check(
        2 <= len(x) <= 1024
        and all(b > a for a, b in pairwise(x))
        and matrix.GetLength(0) == len(x)
        and matrix.GetLength(1) == len(labels) == 1
        and str(g.XLabel) == "Wavelength",
        "Unexpected spectral axis or column count.",
        "Verify the native wavelength range and English analysis labels.",
    )
    y = [finite(matrix[i, 0]) for i in range(len(x))]
    if field is None:
        require(labels == ["Shift"], "unexpected native curve count")
        return {
            "wavelengthUm": x,
            "shiftMm": y,
            "peakToValleyMm": max(y) - min(y),
            "minAtUm": x[y.index(min(y))],
            "maxAtUm": x[y.index(max(y))],
        }
    _check(
        str(labels[0]).split() == ["Field", str(field)] and min(y) >= 0,
        "Unexpected RMS series.",
        "Verify the selected field and English analysis labels.",
    )
    return {"wavelengthUm": x, "rmsRadiusUm": y, "minRadiusUm": min(y), "maxRadiusUm": max(y)}


def _spectral_run(s: Any, api: Any, zone: float | None = None, field: int | None = None) -> Result:
    name = "FocalShiftDiagram" if zone is not None else "RMSLambdaDiagram"

    def configure(k: Any) -> None:
        k.Reset()
        if zone is not None:
            k.PupilZone = zone
            require(math.isclose(k.PupilZone, zone, abs_tol=1e-8), "pupil zone readback failed")
        else:
            k.Field.SetFieldNumber(field)
            k.Data = type(k.Data).SpotRadius
            k.ReferTo = type(k.ReferTo).Centroid
            k.Method = type(k.Method).GaussQuad
            # The native enum aliases RayDens_128x128 and RayDens_3 to 3.
            # Check the enum itself, not its display name.
            k.RayDensity = type(k.RayDensity).RayDens_3
            k.WaveDensity = type(k.WaveDensity).WaveDens_75
            k.ShowDiffractionLimit = False
            k.UsePolarization = False
            require(
                k.Field.GetFieldNumber() == field
                and str(k.Data) == "SpotRadius"
                and str(k.ReferTo) == "Centroid"
                and str(k.Method) == "GaussQuad"
                and k.RayDensity == type(k.RayDensity).RayDens_3
                and k.WaveDensity == type(k.WaveDensity).WaveDens_75
                and not k.ShowDiffractionLimit
                and not k.UsePolarization,
                "unexpected RMS settings",
            )

    return AnalysisRunner(s, api).run(
        name, configure=configure, factory_name="New_" + name, extract=lambda r: _spectrum(r, field)
    )


def _geometric(s: Any, api: Any, w: int, freq: float, width: float, height: float) -> Result:
    _check(
        0.01 <= freq <= 1000 and 0 < width <= 120 and 0 < height <= 120,
        "Invalid map extent or frequency.",
        "Set full widths in degrees and frequency in cycles/mm.",
    )

    def configure(k: Any) -> None:
        k.Reset()
        k.ReferenceField.SetFieldNumber(1)
        k.Wavelength.SetWavelengthNumber(w)
        settings = dict(
            X_Field_Width=width,
            Y_Field_Width=height,
            X_Pixels=7,
            Y_Pixels=5,
            Frequency=freq,
            SampleSize=api.Analysis.SampleSizes.S_64x64,
            MTF_DataType=type(k.MTF_DataType).Average,
            ScatterRays=False,
            UsePolarization=False,
            RemoveVignetting=True,
        )
        for key, value in settings.items():
            setattr(k, key, value)
        _check(
            k.ReferenceField.GetFieldNumber() == 1
            and k.Wavelength.GetWavelengthNumber() == w
            and all(getattr(k, key) == v for key, v in settings.items()),
            "Geometric map settings were not accepted.",
            "Verify wavelength and the field bounds.",
        )

    grid = AnalysisRunner(s, api).run(
        "GeometricMtfMap", configure=configure, factory_name="New_GeometricMtfMap", extract=_map
    )
    for key, size in [("x_degrees", width), ("y_degrees", height)]:
        require(
            math.isclose(grid[key][0], -size / 2) and math.isclose(grid[key][-1], size / 2),
            "invalid map range",
        )
    return {
        **grid,
        "frequencyCyclesPerMm": freq,
        "wavelength": w,
        "removeVignetting": True,
        "sampleSize": 64,
    }


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Result]]:
    def run(name: str, **kw: Any) -> Result:
        original = system()
        with isolated(original, ownership()) as (s, _):
            c = coordinates(s)
            _check(
                c["lensUnits"] == "Millimeters" and not c["afocal"],
                "Requires a focal system in millimeters.",
                "Check zemax_get_system_units and zemax_get_afocal_mode.",
            )
            a = AnalysisSubsystem(lambda: s, api)
            common = context(original)
            if name in ("focus_spectrum", "rms_spectrum"):
                _check(
                    len({u["um"] for u in c["waves"]}) >= 2,
                    "At least two distinct wavelengths required.",
                    "Check zemax_get_system; set wavelengths on a copy.",
                )
                if name == "focus_spectrum":
                    zones = kw.get("zones", [0.0, 0.7])
                    _check(
                        1 <= len(zones) <= 5 and all(0 <= z <= 1 for z in zones),
                        "Invalid pupil zone.",
                        "Choose 1-5 zones in [0,1].",
                    )
                    return {
                        **common,
                        "curves": [{"zone": z, **_spectral_run(s, api(), zone=z)} for z in zones],
                    }
                field = _field_list(c, [kw.get("field", 1)])[0]
                return {**common, "field": field, **_spectral_run(s, api(), field=field)}
            w = _wave(
                c, kw.get("wavelength", 0 if name == "sensor_mtf" else None), name == "sensor_mtf"
            )
            common.update(wavelength=w, fieldType=c["fieldType"])
            if name == "geometric_mtf_map":
                f = c["fields"][0]
                _check(
                    c["fieldType"] == "Angle"
                    and f["x"] == f["y"] == 0
                    and not f["ignore"]
                    and c["frequencyUnits"] == "CyclesPerMillimeter",
                    "On-axis field 1, Angle and cycles/mm required.",
                    "Check zemax_get_system and zemax_get_mtf_units.",
                )
                return {
                    **common,
                    **_geometric(s, api(), w, kw["frequency"], kw["width"], kw["height"]),
                }
            fields = _field_list(c, kw.get("fields"))
            if name == "sensor_mtf":
                pitch = kw["pixel_pitch_um"]
                _check(0.25 <= pitch <= 100, "Pixel pitch is out of bounds.", "Use 0.25-100 um.")
                nyq = 500 / pitch
                m = Measurement(
                    metric="mtf",
                    method="fft",
                    frequency=nyq / 2,
                    frequencyUnit="cycles/mm",
                    directions=["S", "T"],
                    sampling=3,
                )
                rows = []
                for i in fields:
                    native = curve(s, a, m, i, w, c, full_series=True)
                    rows.append(
                        {
                            "field": i,
                            **{k: _mtf(native[k], nyq) for k in ("Tangential", "Sagittal")},
                        }
                    )
                return {
                    **common,
                    "pixelPitchUm": pitch,
                    "nyquist": nyq,
                    "frequencyUnits": "cycles/mm",
                    "sampling": "FFT 128x128",
                    "fields": rows,
                }
            _check(
                all(not any(f["vignette"]) for f in c["fields"]),
                "Explicit field vignetting factors are not supported for this sampling.",
                "Use zero vignetting factors on a test copy or trace explicitly"
                " with zemax_batch_ray_trace.",
            )
            h = [normalized(c, i) for i in fields]
            image = int(s.LDE.NumberOfSurfaces) - 1
            if name == "chief_ray_angles":
                sensor = s.LDE.GetSurfaceAt(image)
                _check(
                    str(sensor.TypeName) == "Standard"
                    and abs(sensor.Radius) > 1e12
                    and not sensor.Material,
                    "Flat Standard image surface required.",
                    "Use a planar sensor with no material after the image for"
                    " the local +Z convention.",
                )
                traced = _trace(a, [[*v, 0.0, 0.0] for v in h], w)
                return {
                    **common,
                    "reference": "local sensor normal; slopes atan(L/N), atan(M/N)",
                    "fields": [
                        {"field": i, **_angle(r)} for i, r in zip(fields, traced, strict=True)
                    ],
                }
            to = kw["surface_number"]
            _check(
                1 <= to <= image,
                f"Select a surface from 1..{image}.",
                "Use zemax_lde_summary.",
                "INDEX",
            )
            pupil = _pupil(kw.get("rings", 5))
            include = kw.get("include_points", False)
            _check(
                not include or len(fields) * len(pupil) <= 1024,
                "Too many footprint points.",
                "Reduce fields/rings or set includePoints=false.",
            )
            traced = _trace(a, [[*v, *p] for v in h for p in pupil], w, to)
            n = len(pupil)
            return {
                **common,
                "surfaceNumber": to,
                "fields": [
                    {"field": i, **_footprint(traced[j * n : (j + 1) * n], include)}
                    for j, i in enumerate(fields)
                ],
            }

    def bind(name: str) -> Callable[..., Result]:
        return lambda **kw: run(name, **kw)

    return {name: bind(name) for name in SPECS}
