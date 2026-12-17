"""Verified diagnostics for pure NSC systems; no CLR import at registration."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.adapters.enums import enum_name
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems.nsc import NSCSubsystem, analysis_copy, check_pair, select_detector

_OBJECT = {"type": "integer", "minimum": 1, "description": "One-based NSC object number"}
_FACE = {
    "objectNumber": _OBJECT,
    "faceNumber": {"type": "integer", "minimum": 0, "description": "Zero-based native face number"},
}
_CATEGORY = "non-sequential"
SPECS: dict[str, tuple[str, str, dict[str, Any], tuple[str, ...]]] = {
    "nsc_list_object_types": (
        "List installed NSC display names; not parameter or placement guarantees.",
        _CATEGORY,
        {},
        (),
    ),
    "nsc_single_ray_trace": (
        "Trace one global NSC ray without splitting, scattering, polarization or saved rays.",
        _CATEGORY,
        {
            **{
                k: {
                    "type": "number",
                    "default": float(k == "n"),
                    "description": "Global coordinate in lens units"
                    if k in "xyz"
                    else "Direction cosine",
                }
                for k in "xyzlmn"
            },
            "wavelength": {
                "type": "integer",
                "minimum": 1,
                "default": 1,
                "description": "One-based wavelength",
            },
        },
        (),
    ),
    "nsc_path_analysis": (
        "Premium NSC path sequences and flux. Paired ZRD, up to 10000 rays; no filter files.",
        _CATEGORY,
        {
            "zrdFile": {
                "type": "string",
                "description": "Paired .ZRD basename beside saved non-project lens",
            }
        },
        ("zrdFile",),
    ),
    "nsc_geometric_mtf": (
        "Native geometric MTF for Detector Rectangle in mm. Select its paired lens-directory ZRD.",
        _CATEGORY,
        {
            "objectNumber": _OBJECT,
            "zrdFile": {
                "type": "string",
                "description": "Existing paired .ZRD basename, up to 256 MiB",
            },
            "maximumFrequency": {
                "type": "number",
                "exclusiveMinimum": 0,
                "description": "Maximum spatial frequency in cycles/mm",
            },
            "filter": {"type": "string", "description": "Optional O<n> origin or H<n> hit filter"},
        },
        ("objectNumber", "zrdFile", "maximumFrequency"),
    ),
    "nsc_get_face_properties": (
        "Read one NSC coating/scatter face, including editability.",
        _CATEGORY,
        _FACE,
        tuple(_FACE),
    ),
    "nsc_set_face_properties": (
        "Set an available coating on one writable custom NSC face in an owned system.",
        _CATEGORY,
        {
            **_FACE,
            "coating": {
                "type": "string",
                "description": "Exact available coating name; None clears",
            },
        },
        (*_FACE, "coating"),
    ),
}


def _metadata(system: Any) -> dict[str, Any]:
    return {
        "configuration": int(system.MCE.CurrentConfiguration),
        "lens_units": enum_name(system.SystemData.Units.LensUnits),
    }


def _segments(results: Any, wavelength: int, expected_um: float) -> dict[str, Any]:
    op = "nsc_single_ray_trace"
    data = results.NSCSingleRayTraceData
    if (
        results.NumberOfMessages
        or data is None
        or not data.IsValid
        or data.WaveIndex != wavelength
        or not math.isclose(data.WavelengthUM, expected_um, rel_tol=1e-7)
        or not 2 <= data.NumberOfSegments <= 1024
    ):
        raise BackendError(op, "invalid, mismatched or oversized trace; expected 2..1024 segments")
    segments = []
    # Native ReadSegmentFull is one-based; segment 0 in the report is the launch record.
    for index in range(1, int(data.NumberOfSegments) + 1):
        row = data.ReadSegmentFull(index)
        if not row or len(row) != 30 or not row[0]:
            raise BackendError(op, "failed to read a full ray segment")
        status = enum_name(row[6])
        if "RayError" in status or not all(
            math.isfinite(v) for v in (*row[7:13], row[19], row[20])
        ):
            raise BackendError(op, "invalid ray segment")
        segments.append(
            {
                "segment": index - 1,
                "level": row[1],
                "parent": row[2],
                "hit_object": row[3] if index > 1 else None,
                "hit_face": row[4] if index > 1 else None,
                "status": status,
                "position": list(row[7:10]),
                "direction": list(row[10:13]),
                "intensity": row[19],
                "path_length": row[20],
            }
        )
    if "Terminated" not in segments[-1]["status"]:
        raise BackendError(op, "incomplete ray trace")
    return {
        "wavelength": wavelength,
        "wavelength_um": float(data.WavelengthUM),
        "segments": segments,
    }


def _mtf(results: Any, maximum: float) -> dict[str, Any]:
    op = "nsc_geometric_mtf"
    if results.NumberOfMessages or results.NumberOfDataSeries != 1:
        raise BackendError(op, "expected one valid native MTF series")
    series = results.GetDataSeries(0)
    x = series.XData.Data
    y = series.YData.Data
    count = len(x)
    if (
        not 2 <= count <= 2000
        or y.GetLength(0) != count
        or y.GetLength(1) != 2
        or list(series.SeriesLabels) != ["Tangential", "Sagittal"]
        or x[0] != 0
        or not math.isclose(x[count - 1], maximum)
        or any(not x[i - 1] < x[i] for i in range(1, count))
    ):
        raise BackendError(op, "unexpected MTF shape, labels or frequency range")
    curves = [[float(y[i, j]) for i in range(count)] for j in range(2)]
    if any(
        not math.isclose(c[0], 1.0, abs_tol=1e-7) or not all(0 <= v <= 1.000001 for v in c)
        for c in curves
    ):
        raise BackendError(op, "empty or unnormalized MTF; check detector, ZRD and filter")
    return {
        "frequency": list(x),
        "frequency_units": "cycles/mm",
        "maximum_frequency": x[count - 1],
        "tangential": curves[0],
        "sagittal": curves[1],
        "decimated": False,
    }


def _paths(results: Any, objects: int) -> dict[str, Any]:
    op = "nsc_path_analysis"
    data = results.PathAnalysisData
    if (
        results.NumberOfMessages
        or data is None
        or not 1 <= data.TotalRays <= 10000
        or not 1 <= data.NumPaths <= 256
        or not data.TotalHits
    ):
        raise BackendError(
            op, "expected 1..10000 rays and 1..256 nonempty paths; use a smaller ZRD"
        )
    flux_in, flux_out = float(data.TotalFluxIn), float(data.TotalFluxOut)
    if not all(math.isfinite(v) and v > 0 for v in (flux_in, flux_out)):
        raise BackendError(op, "invalid native flux")
    entries = list(data.Paths)
    if len(entries) != data.NumPaths:
        raise BackendError(op, "native path count mismatch")
    # 250115 raises ArgumentException rather than returning null for an empty bucket.
    try:
        other = data.GetPathUncategorized()
    except Exception as exc:
        if (
            type(exc).__name__ != "ArgumentException"
            or str(exc).splitlines()[0].strip() != "There are no uncategorized paths."
        ):
            raise BackendError(op, "cannot determine uncategorized flux") from exc
        other = None
    if other is not None:
        raise BackendError(op, "uncategorized paths present; full path accounting required")
    paths: list[dict[str, Any]] = []
    for entry in entries:
        count = int(entry.NumberOfObjectsInPath)
        flux = float(entry.TotalPathFlux)
        if not (1 <= count <= 64 and entry.RaysInPath > 0 and math.isfinite(flux) and flux >= 0):
            raise BackendError(op, "invalid or oversized path entry")
        matrix = entry.PathObjectAndFaceList
        if matrix.GetLength(0) != count or matrix.GetLength(1) != 2:
            raise BackendError(op, "object/face dimensions disagree")
        seq = [[int(matrix[i, 0]), int(matrix[i, 1])] for i in range(count)]
        if seq[0][0] != entry.PathSource or any(not 1 <= i <= objects or f < 0 for i, f in seq):
            raise BackendError(op, "invalid source, object or face for this system")
        paths.append(
            {
                "path_number": int(entry.PathNumber),
                "source": int(entry.PathSource),
                "branches": int(entry.RaysInPath),
                "object_faces": seq,
                "flux": flux,
            }
        )
    if (
        not math.isclose(math.fsum(p["flux"] for p in paths), flux_out, rel_tol=1e-7)
        or sum(p["branches"] for p in paths) != data.TotalHits
    ):
        raise BackendError(op, "path totals disagree with native summary")
    return {
        "total_rays": int(data.TotalRays),
        "total_hits": int(data.TotalHits),
        "total_flux_in": flux_in,
        "total_flux_out": flux_out,
        "uncategorized_flux": 0.0,
        "flux_units": "native ZRD power units",
        "paths": paths,
    }


class _Diagnostics(NSCSubsystem):
    def paths(self, *, zrd_file: str) -> dict[str, Any]:
        op = "nsc_path_analysis"
        system = self._system()
        if enum_name(system.TheApplication.LicenseStatus) not in (
            "PremiumEdition",
            "EnterpriseEdition",
        ):
            raise BackendError(op, "Premium or Enterprise required")
        check_pair(system, zrd_file, None)

        def configure(k: Any) -> None:
            if k is None or zrd_file not in k.AvailableRayDatabaseFiles:
                raise BackendError(op, "native Path Analysis or paired file unavailable")
            k.GeneratePathFilters = False
            k.RayDatabaseFile = zrd_file
            k.FilterString = ""
            k.FirstRay = 1
            k.LastRay = 10000
            k.RelativeMinimumFlux = 0.0
            if (
                k.GeneratePathFilters
                or k.RayDatabaseFile != zrd_file
                or k.FilterString
                or k.FirstRay != 1
                or k.LastRay != 10000
                or k.RelativeMinimumFlux != 0
            ):
                raise BackendError(op, "native path settings rejected")

        with analysis_copy(system) as scratch:
            result = AnalysisRunner(scratch, self._api()).run(
                "PathAnalysis",
                settings_first=True,
                configure=configure,
                extract=lambda r: _paths(r, system.NCE.NumberOfObjects),
            )
        return {**_metadata(system), **result, "zrd_file": zrd_file, "generated_filters": False}

    def list_types(self) -> dict[str, Any]:
        nce = self._nce()
        sources = list(nce.AvailableSourceNames())
        detectors = list(nce.AvailableDetectorNames())
        names = list(nce.AllAvailableObjectNames())
        if (
            not sources
            or not detectors
            or not set(sources + detectors) <= set(names)
            or len(names) > 1000
        ):
            raise BackendError("nsc_list_object_types", "inconsistent native object lists")
        return {"sources": sources, "detectors": detectors, "objects": names}

    def single(
        self,
        *,
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        l: float = 0.0,  # noqa: E741 - native L, M, N direction cosines
        m: float = 0.0,
        n: float = 1.0,
        wavelength: int = 1,
    ) -> dict[str, Any]:
        op = "nsc_single_ray_trace"
        system = self._system()
        waves = system.SystemData.Wavelengths
        values = (x, y, z, l, m, n)
        if (
            not all(math.isfinite(v) for v in values)
            or not math.isclose(math.hypot(l, m, n), 1.0, abs_tol=1e-10)
            or not 1 <= wavelength <= waves.NumberOfWavelengths
        ):
            raise BackendError(op, "expected finite launch, unit direction and valid wavelength")
        expected = float(waves.GetWavelength(wavelength).Wavelength)

        def configure(settings: Any) -> None:
            settings.Wavelength.SetWavelengthNumber(wavelength)
            params = {
                "SaveRaysFile": "",
                "RefObject": 0,
                "SplitNSCRays": False,
                "ScatterNSCRays": False,
                "UsePolarization": False,
                **{"RaySource" + k: v for k, v in zip("XYZLMN", values, strict=True)},
            }
            for key, value in params.items():
                setattr(settings, key, value)
            if settings.Wavelength.GetWavelengthNumber() != wavelength or any(
                getattr(settings, k) != v for k, v in params.items()
            ):
                raise BackendError(op, "single ray settings rejected")

        with analysis_copy(system) as scratch:
            result = AnalysisRunner(scratch, self._api()).run(
                "NSCSingleRayTrace",
                factory_name="New_NSCSingleRayTrace",
                configure=configure,
                extract=lambda r: _segments(r, wavelength, expected),
            )
        return {**_metadata(system), **result, "frame": "global", "saved_rays": False}

    def mtf(
        self,
        object_number: int,
        zrd_file: str,
        maximum_frequency: float,
        *,
        filter: str | None = None,
    ) -> dict[str, Any]:
        op = "nsc_geometric_mtf"
        system = self._system()
        meta = _metadata(system)
        if (
            enum_name(self._object(object_number).Type) != "DetectorRectangle"
            or meta["lens_units"] != "Millimeters"
            or enum_name(system.SystemData.Units.MTFUnits) != "CyclesPerMillimeter"
            or not math.isfinite(maximum_frequency)
            or maximum_frequency <= 0
        ):
            raise BackendError(
                op, "expected Detector Rectangle, mm, cycles/mm and positive maximumFrequency"
            )
        check_pair(system, zrd_file, filter)

        def configure(settings: Any) -> None:
            select_detector(settings, object_number, zrd_file, filter)
            settings.MaximumFrequency = maximum_frequency
            if settings.MaximumFrequency != maximum_frequency:
                raise BackendError(op, "maximumFrequency rejected")

        with analysis_copy(system) as scratch:
            result = AnalysisRunner(scratch, self._api()).run(
                "NSCGeometricMtf",
                factory_name="New_NSCGeometricMtf",
                configure=configure,
                extract=lambda r: _mtf(r, maximum_frequency),
            )
        return {
            **meta,
            **result,
            "object_number": object_number,
            "zrd_file": zrd_file,
            "filter": filter,
        }

    def _face(self, object_number: int, face_number: int) -> Any:
        data = self._object(object_number).CoatScatterData
        if (
            data is None
            or not data.IsCoatScatterAvailable
            or not 0 <= face_number < data.NumberOfFaces
        ):
            raise BackendError("nsc_get_face_properties", "unavailable or out-of-range face")
        face = data.GetFaceData(face_number)
        if face is None or not face.IsValid or face.FaceNumber != face_number:
            raise BackendError("nsc_get_face_properties", "invalid native face")
        return face

    def get_face(self, object_number: int, face_number: int) -> dict[str, Any]:
        face = self._face(object_number, face_number)
        return {
            "object_number": object_number,
            "face_number": face_number,
            "face_name": str(face.FaceName),
            "coating": str(face.Coating),
            "scatter_model": enum_name(face.CurrentScatterModel),
            "scatter_rays": int(face.NumberOfRays),
            "read_only": bool(face.IsReadOnly),
            "custom": bool(face.IsCustom),
            "profile": bool(face.IsProfile),
            "editable": not face.IsReadOnly and face.IsCustom and not face.IsProfile,
        }

    def set_face(self, object_number: int, face_number: int, coating: str) -> dict[str, Any]:
        op = "nsc_set_face_properties"
        before = self.get_face(object_number, face_number)
        face = self._face(object_number, face_number)
        if not before["editable"] or not coating or coating not in face.GetAvailableCoatings():
            raise BackendError(op, "expected writable custom face and available coating")
        try:
            face.Coating = coating
            result = self.get_face(object_number, face_number)
            if result != {**before, "coating": coating}:
                raise BackendError(op, "coating readback failed")
            return result
        except Exception:
            face.Coating = before["coating"]
            if self.get_face(object_number, face_number) != before:
                raise BackendError(op, "could not restore face after edit failure") from None
            raise


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def owned() -> Any:
        if ownership() != ApplicationOwnership.OWNED:
            raise BackendError("nsc", "owned standalone connection required")
        return system()

    ops = _Diagnostics(owned, api)
    return {
        "nsc_list_object_types": ops.list_types,
        "nsc_single_ray_trace": ops.single,
        "nsc_get_face_properties": ops.get_face,
        "nsc_set_face_properties": ops.set_face,
        "nsc_geometric_mtf": ops.mtf,
        "nsc_path_analysis": ops.paths,
    }
