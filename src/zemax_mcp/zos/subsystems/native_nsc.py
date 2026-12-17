"""Native LightningTrace and mixed-mode singlet conversion on isolated systems."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership

from .analysis import AnalysisSubsystem
from .exchange import _destination, _run, _scratch, _set, _stage, _tool
from .geometry import _OFFSETS
from .nsc import NSCSubsystem

Result = dict[str, Any]
Accessor = Callable[[], Any]
_LIGHT = "lightning_trace"
_GROUP = "convert_to_nsc_group"
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    _LIGHT: (
        "Approximate incoherent flux on a copy: one SourcePoint facing one ABSORB "
        "DetectorRectangle (32-64 pixels/axis), fully captured cone. Owned standalone, mm, W.",
        "non-sequential",
        {
            "sampling": {
                "type": "integer",
                "description": "Native ray and edge sampling multiplier",
                "enum": [16, 64],
                "default": 16,
            }
        },
        (),
    ),
    _GROUP: (
        "Export a mixed-mode copy: plane stop S1, uncoated biconvex N-BK7 singlet S2-3 "
        "to one NSC Standard Lens. Owned standalone, mm, one axial field, Real aiming.",
        "non-sequential",
        {
            "filePath": {
                "type": "string",
                "description": "New absolute .zos in a caller-owned local folder; no overwrite",
            }
        },
        ("filePath",),
    ),
}


def _check(op: str, condition: bool, reason: str) -> None:
    if not condition:
        raise BackendError(op, reason)


def _system(op: str, system: Accessor, ownership: Accessor) -> Any:
    _check(op, ownership() == ApplicationOwnership.OWNED, "owned standalone connection required")
    s = system()
    mode = "NonSequential" if op == _LIGHT else "Sequential"
    _check(
        op, str(s.Mode) == mode and not s.IsProjectDirectory, f"non-project {mode} system required"
    )
    m = s.MCE
    data = s.SystemData
    _check(
        op,
        m.NumberOfConfigurations == 1
        and m.NumberOfOperands == 1
        and str(m.GetOperandAt(1).Type) == "MOFF"
        and str(data.Units.LensUnits) == "Millimeters"
        and data.Wavelengths.NumberOfWavelengths == 1
        and 0.4 <= data.Wavelengths.GetWavelength(1).Wavelength <= 0.7,
        "one unconfigured mm system with one visible wavelength required",
    )
    return s


def _detector(s: Any) -> Result:
    _check(_LIGHT, s.NCE.NumberOfObjects == 2, "expected exactly two objects")
    source, detector = (s.NCE.GetObjectAt(i) for i in (1, 2))
    units = s.SystemData.Units
    _check(
        _LIGHT,
        str(source.Type) == "SourcePoint"
        and str(detector.Type) == "DetectorRectangle"
        and detector.Material == "ABSORB"
        and str(units.SourceUnits) == "Watts"
        and str(units.SourceUnitPrefix) == "None"
        and str(source.SourcesData.SourceColor) == "SystemWavelengths"
        and all(
            o.IsActive
            and o.RefObject == o.InsideOf == 0
            and o.TiltAboutX == o.TiltAboutY == o.TiltAboutZ == 0
            for o in (source, detector)
        ),
        "requires an untilted SourcePoint (W, system spectrum) then ABSORB DetectorRectangle",
    )
    src = source.ObjectData.__implementation__
    det = detector.ObjectData.__implementation__
    nx, ny = det.NumberXPixels, det.NumberYPixels
    dz = detector.ZPosition - source.ZPosition
    _check(
        _LIGHT,
        32 <= nx <= 64
        and 32 <= ny <= 64
        and det.DataType == det.Mirroring == det.Smoothing == 0
        and 0 < src.Power <= 1e6
        and 1 <= src.NumberOfAnalysisRays <= 100_000
        and 5 <= src.ConeAngle <= 30
        and 0 < dz <= 1e4,
        "expected 32-64 pixels/axis, unsmoothed flux, 1-100000 source rays and a 5-30 degree cone",
    )
    radius = dz * math.tan(math.radians(src.ConeAngle))
    offsets = [source.XPosition - detector.XPosition, source.YPosition - detector.YPosition]
    pitch = [2 * det.XHalfWidth / nx, 2 * det.YHalfWidth / ny]
    for offset, step, count in zip(offsets, pitch, (nx, ny), strict=True):
        _check(
            _LIGHT,
            0 < 5 * step <= radius and abs(offset) + radius <= step * count / 2,
            "cone must cover at least ten pixels across and fit entirely on detector",
        )
    return {
        "shape": [ny, nx],
        "pixel_pitch_mm": pitch,
        "source_power_w": src.Power,
        "cone_angle_deg": src.ConeAngle,
        "source_offset_mm": offsets,
    }


def _flux(s: Any, api: Accessor, meta: Result) -> Result:
    grid = NSCSubsystem(lambda: s, api).detector_data(2)
    values = grid["values"]
    ny, nx = meta["shape"]
    ok, total = s.NCE.GetDetectorData(2, 0, 0, 0.0)
    _check(
        _LIGHT,
        ok
        and grid["shape"] == [ny, nx]
        and len(values) == nx * ny
        and all(math.isfinite(v) and v >= 0 for v in values)
        and math.isclose(math.fsum(values), total, rel_tol=1e-8)
        and math.isclose(total, meta["source_power_w"], rel_tol=0.08),
        "invalid detector grid or flux disagrees with aggregate or fully captured source",
    )
    dx, dy = meta["pixel_pitch_mm"]
    center = [
        dx * math.fsum((i % nx + 0.5 - nx / 2) * v for i, v in enumerate(values)) / total,
        dy * math.fsum((i // nx + 0.5 - ny / 2) * v for i, v in enumerate(values)) / total,
    ]
    _check(
        _LIGHT,
        all(
            abs(c - o) <= p
            for c, o, p in zip(center, meta["source_offset_mm"], (dx, dy), strict=True)
        ),
        "flux centroid differs from source projection by more than one pixel",
    )
    return {
        **meta,
        "detector_object": 2,
        "total_flux_w": total,
        "centroid_mm": center,
        "incoherent_flux_w": values,
        "order": "row-major, +X fastest, then +Y, detector local",
    }


def _singlet(s: Any) -> tuple[float, float, float]:
    data = s.SystemData
    _check(
        _GROUP,
        s.LDE.NumberOfSurfaces == 5
        and s.LDE.StopSurface == 1
        and str(data.RayAiming.RayAiming) == "Real"
        and not data.Aperture.AFocalImageSpace
        and str(data.Fields.GetFieldType()) == "Angle"
        and data.Fields.NumberOfFields == 1
        and data.Fields.GetField(1).X == data.Fields.GetField(1).Y == 0,
        "requires Real aiming, one axial field, stop S1 and a single lens S2-3",
    )
    rows = [s.LDE.GetSurfaceAt(i) for i in range(5)]
    obj, stop, front, back, image = rows
    _check(
        _GROUP,
        all(
            str(r.Type) == "Standard"
            and not r.Coating
            and r.Conic == 0
            and str(r.ApertureData.CurrentType) == "None"
            and all(getattr(r.TiltDecenterData, attr) == 0 for attr in _OFFSETS.values())
            for r in rows
        )
        and all(math.isinf(r.Radius) and not r.Material for r in (obj, stop, image))
        and math.isinf(obj.Thickness)
        and front.Material == "N-BK7"
        and not back.Material
        and 0 < front.Radius <= 1e5
        and -1e5 <= back.Radius < 0
        and all(0.01 <= r.Thickness <= 1e4 for r in (stop, front, back)),
        "expected a centered, uncoated biconvex N-BK7 singlet in air at infinity",
    )
    return front.Radius, back.Radius, front.Thickness


_PUPIL = [(0.0, 0.0), (0.5, 0.0), (-0.5, 0.0), (0.0, 0.85), (0.0, -0.85)]


def _rays(s: Any, api: Accessor) -> list[list[float]]:
    result = AnalysisSubsystem(lambda: s, api).batch_ray_trace(
        rays=[[0.0, 0.0, x, y] for x, y in _PUPIL]
    )
    rows = result["results"]
    _check(
        _GROUP,
        len(rows) == len(_PUPIL)
        and all(
            r["success"]
            and r["ray_number"] == i
            and r["error_code"] == r["vignette_code"] == 0
            and r["intensity"] > 0
            for i, r in enumerate(rows, 1)
        ),
        "missing, failed or vignetted real ray",
    )
    rays = [[float(r[key]) for key in ("x", "y", "z", "l", "m", "n")] for r in rows]
    _check(
        _GROUP,
        all(math.isfinite(v) for ray in rays for v in ray)
        and abs(rays[1][3] - rays[2][3]) > 1e-6
        and abs(rays[3][4] - rays[4][4]) > 1e-6,
        "non-finite or degenerate ray fan",
    )
    return rays


def _verify(
    s: Any, api: Accessor, lens: tuple[float, float, float], before: list[list[float]]
) -> Result:
    _check(
        _GROUP,
        str(s.Mode) == "Sequential"
        and s.LDE.NumberOfSurfaces == 6
        and s.LDE.StopSurface == 1
        and str(s.SystemData.RayAiming.RayAiming) == "Real"
        and all(
            str(s.LDE.GetSurfaceAt(i).Type) == ("NonSequential" if i == 2 else "Standard")
            for i in range(6)
        )
        and s.NCE.ActiveSurface == 2
        and s.NCE.NumberOfObjects == 1,
        "unexpected mixed-mode topology",
    )
    obj = s.NCE.GetObjectAt(1)
    _check(
        _GROUP, str(obj.Type) == "StandardLens" and obj.Material == "N-BK7", "wrong embedded lens"
    )
    data = obj.ObjectData.__implementation__
    actual = (data.Radius1, data.Radius2, data.Thickness)
    _check(
        _GROUP,
        all(math.isclose(a, b, rel_tol=1e-10) for a, b in zip(actual, lens, strict=True)),
        "converted lens prescription changed",
    )
    after = _rays(s, api)
    errors = [max(abs(a[j] - b[j]) for a, b in zip(before, after, strict=True)) for j in range(6)]
    _check(
        _GROUP,
        max(errors[:3]) <= 1e-7 and max(errors[3:]) <= 1e-9,
        "converted real-ray intercept or direction mismatch",
    )
    return {
        "group_surface": 2,
        "surface_count": 6,
        "object_types": [str(obj.Type)],
        "material": obj.Material,
        "radii_mm": list(actual[:2]),
        "thickness_mm": actual[2],
        "pupil_xy": _PUPIL,
        "image_xyz_mm_lmn": after,
        "max_position_error_mm": max(errors[:3]),
        "max_direction_error": max(errors[3:]),
    }


def build_operation_map(
    system: Accessor, api: Accessor, ownership: Accessor
) -> dict[str, Callable[..., Result]]:
    def lightning_trace(*, sampling: int = 16) -> Result:
        _check(_LIGHT, type(sampling) is int and sampling in (16, 64), "sampling must be 16 or 64")
        active = _system(_LIGHT, system, ownership)
        meta = _detector(active)
        with _scratch(_LIGHT, active, active.CopySystem()) as s:
            _check(_LIGHT, _detector(s) == meta, "detector copy mismatch")
            # CopySystem also copies any previous detector energy.
            with _tool(_LIGHT, s.Tools.OpenNSCRayTrace()) as t:
                _check(_LIGHT, str(t.ClearDetectors(0)) == "Success", "detector clear failed")
            _check(_LIGHT, s.NCE.GetDetectorData(2, 0, 0, 0.0) == (True, 0.0), "stale detector")
            with _tool(_LIGHT, s.Tools.OpenLightningTrace()) as t:
                name = f"S_{sampling}X"
                _set(
                    t,
                    _LIGHT,
                    RaySampling=getattr(type(t.RaySampling), name),
                    EdgeSampling=getattr(type(t.EdgeSampling), name),
                )
                _check(_LIGHT, t.IsValid and t.IsAsynchronous, "LightningTrace unavailable")
                _run(_LIGHT, t)
            return {
                **_flux(s, api, meta),
                "ray_sampling": name,
                "edge_sampling": name,
                "configuration": 1,
                "wavelength_um": s.SystemData.Wavelengths.GetWavelength(1).Wavelength,
            }

    def convert_to_nsc_group(*, file_path: str) -> Result:
        active = _system(_GROUP, system, ownership)
        dst = _destination(_GROUP, file_path, ".zos")
        lens = _singlet(active)
        with _stage(_GROUP, dst) as path:
            # SaveAs emits a ZDA. Reload the lens alone under a different basename
            # before publishing, and discard the private session sidecar.
            with TemporaryDirectory(dir=path.parent) as folder:
                native = Path(folder) / "mixed.zos"
                with _scratch(_GROUP, active, active.CopySystem()) as s:
                    before = _rays(s, api)
                    with _tool(_GROUP, s.Tools.OpenConvertToNSCGroup()) as t:
                        _set(
                            t,
                            _GROUP,
                            ConvertFileToNSC=False,
                            FirstSurface=2,
                            LastSurface=3,
                            IgnoreErrors=False,
                            CreateSourcesAndDetectors=False,
                            ConvertToGlobalCoordinates=False,
                            ConvertStopToNSCAperture=False,
                        )
                        _check(_GROUP, t.IsValid, "conversion unavailable")
                        _run(_GROUP, t)
                    _verify(s, api, lens, before)
                    s.SaveAs(str(native))
                    _check(
                        _GROUP, Path(s.SystemFile) == native and not s.NeedsSave, "SaveAs failed"
                    )
                for item in native.parent.iterdir():
                    _check(
                        _GROUP,
                        item in (native, native.with_suffix(".ZDA")),
                        "unexpected export file",
                    )
                    _destination(_GROUP, str(item), item.suffix.lower(), existing=True)
                _check(
                    _GROUP,
                    native.is_file() and native.stat().st_size <= 16 * 1024**2,
                    "invalid lens size",
                )
                native.rename(path)
            fresh = active.TheApplication.CreateNewSystem(api().SystemType.Sequential)
            with _scratch(_GROUP, active, fresh) as loaded:
                _check(
                    _GROUP,
                    loaded.LoadFile(str(path), False) and Path(loaded.SystemFile) == path,
                    "could not reopen converted .zos",
                )
                result = _verify(loaded, api, lens, before)
        return {
            **result,
            "configuration": 1,
            "file_path": str(dst),
            "size_bytes": dst.stat().st_size,
            "wavelength_um": active.SystemData.Wavelengths.GetWavelength(1).Wavelength,
        }

    return {_LIGHT: lightning_trace, _GROUP: convert_to_nsc_group}
