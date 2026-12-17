"""Non-sequential editor, ray-trace, and detector operation handlers."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path, PureWindowsPath
from typing import Any
from uuid import uuid4

from zemax_mcp.errors import BackendError, UnsupportedOperationError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.adapters.cells import cell_snapshot, set_cell_value
from zemax_mcp.zos.adapters.enums import enum_member, enum_name
from zemax_mcp.zos.interop import get_member, to_python

SystemProvider = Callable[[], Any]
ApiProvider = Callable[[], Any]
Operation = Callable[..., Any]


@contextmanager
def analysis_copy(system: Any) -> Iterator[Any]:
    # Even opening a native NSC analysis dirties its system in 2025 R1.01.
    copy = system.CopySystem()
    if copy is None or copy.SystemID == system.SystemID:
        raise BackendError("nsc", "a separate optical system is required for analysis")
    try:
        if copy.SystemFile != system.SystemFile:
            raise BackendError("nsc", "analysis copy lost the lens directory")
        yield copy
    finally:
        if copy.Close(False) is False:
            raise BackendError("nsc", "could not close analysis copy")


def _zrd_path(system: Any, name: str, *, writing: bool = False) -> Path:
    lens = Path(str(system.SystemFile))
    if (
        not lens.is_absolute()
        or not lens.is_file()
        or lens.resolve() != lens
        or system.IsProjectDirectory
    ):
        raise BackendError("nsc", "save a non-project lens in a local directory first")
    if (
        not re.fullmatch(r"[\w-][\w .-]{0,119}\.[zZ][rR][dD]", name)
        or PureWindowsPath(name).is_reserved()
    ):
        raise BackendError("nsc", "zrdFile must be a .ZRD basename")
    path = lens.parent / name
    if path.is_symlink() or path.resolve() != path:
        raise BackendError("nsc", "redirected ZRD paths are not supported")
    if writing:
        if path.exists():
            raise BackendError("nsc_ray_trace", "zrdFile already exists; choose a new name")
    elif not path.is_file() or not 0 < path.stat().st_size <= 256 * 1024**2:
        raise BackendError("nsc", "expected a nonempty paired ZRD up to 256 MiB")
    return path


def check_pair(system: Any, zrd_file: str | None, expression: str | None) -> None:
    if zrd_file is not None:
        _zrd_path(system, zrd_file)
    if expression:
        if not zrd_file or not re.fullmatch("[OH][1-9][0-9]{0,5}", expression):
            raise BackendError("nsc", "filter requires zrdFile and O<n> or H<n>")
        index = int(expression[1:])
        if index > system.NCE.NumberOfObjects or (
            expression[0] == "O"
            and not enum_name(system.NCE.GetObjectAt(index).Type).startswith("Source")
        ):
            raise BackendError("nsc", "invalid filter object")


def select_detector(
    settings: Any, number: int, zrd_file: str | None, expression: str | None
) -> None:
    settings.Detector.SetDetectorNumber(number)
    settings.RayDatabaseFilename = zrd_file or ""
    settings.Filter = expression or ""
    if (
        settings.Detector.GetDetectorNumber() != number
        or settings.RayDatabaseFilename != (zrd_file or "")
        or settings.Filter != (expression or "")
    ):
        raise BackendError("nsc", "detector, paired ZRD or filter rejected")


def _result_values(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else [value]


class NSCSubsystem:
    """Bound operations for a pure non-sequential optical system."""

    MAX_OBJECTS_RETURNED = 1_000
    MAX_PARAMETER_SNAPSHOT = 32
    MAX_DETECTOR_VALUES = 16_384
    MAX_RAY_HINT = 1_000_000

    def __init__(self, require_system: SystemProvider, api: ApiProvider) -> None:
        self._require_system = require_system
        self._api = api

    def operation_map(self) -> dict[str, Operation]:
        return {
            "nsc_summary": self.summary,
            "nsc_get_object": self.get_object,
            "nsc_add_object": self.add_object,
            "nsc_insert_object": self.insert_object,
            "nsc_remove_object": self.remove_object,
            "nsc_set_object": self.set_object,
            "nsc_set_object_parameter": self.set_object_parameter,
            "nsc_get_object_parameter": self.get_object_parameter,
            "nsc_ray_trace": self.ray_trace,
            "nsc_clear_detectors": self.clear_detectors,
            "nsc_detector_data": self.detector_data,
            "nsc_detector_pixel": self.detector_pixel,
            "nsc_get_source_spectrum": self.get_source_spectrum,
            "nsc_set_source_spectrum": self.set_source_spectrum,
            "nsc_save_detector": self.save_detector,
            "nsc_load_detector": self.load_detector,
            "nsc_polar_detector_data": self.polar_detector_data,
            "nsc_polar_detector_pixel": self.polar_detector_pixel,
            "nsc_detector_viewer": self.detector_viewer,
            "nsc_convert_to_sequential": self.convert_to_sequential,
            "nsc_convert_to_nonsequential": self.convert_to_nonsequential,
        }

    def _system(self) -> Any:
        system = self._require_system()
        if "nonsequential" not in enum_name(getattr(system, "Mode", "")).casefold():
            raise BackendError("nsc", "current system is not in pure non-sequential mode")
        return system

    def _nce(self) -> Any:
        return get_member(self._system(), "NCE")

    def _object(self, object_number: int) -> Any:
        nce = self._nce()
        count = int(getattr(nce, "NumberOfObjects", 0))
        if object_number < 1 or object_number > count:
            raise BackendError(
                "nsc_get_object", f"object {object_number} is out of range 1..{count}"
            )
        return get_member(nce, "GetObjectAt")(object_number)

    def _object_type(self, value: str) -> Any:
        return enum_member(self._api().Editors.NCE.ObjectType, value)

    @staticmethod
    def _simple_properties(value: Any, *, limit: int = 64) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name in sorted(name for name in dir(value) if not name.startswith("_")):
            if len(result) >= limit:
                break
            try:
                item = getattr(value, name)
            except Exception:
                continue
            if callable(item) or not isinstance(item, (str, int, float, bool, type(None))):
                continue
            if isinstance(item, float) and not math.isfinite(item):
                item = str(item)
            result[name] = item
        return result

    def _snapshot(self, object_number: int, obj: Any | None = None) -> dict[str, Any]:
        obj = obj or self._object(object_number)
        available = getattr(obj, "AvailableParameters", None)
        parameter_names = list(available()) if callable(available) else []
        parameters: list[dict[str, Any]] = []
        for parameter in range(1, min(len(parameter_names), self.MAX_PARAMETER_SNAPSHOT) + 1):
            try:
                cell = self._parameter_cell(obj, parameter)
                snapshot = cell_snapshot(cell)
            except Exception:
                continue
            snapshot["parameter"] = parameter
            snapshot["name"] = str(parameter_names[parameter - 1])
            parameters.append(snapshot)
        data = getattr(obj, "ObjectData", None)
        return {
            "object_number": object_number,
            "type": enum_name(getattr(obj, "Type", getattr(obj, "TypeName", ""))),
            "type_name": str(getattr(obj, "TypeName", "")),
            "comment": str(getattr(obj, "Comment", "")),
            "material": str(getattr(obj, "Material", "")),
            "ref_object": int(getattr(obj, "RefObject", 0)),
            "inside_of": int(getattr(obj, "InsideOf", 0)),
            "position": {
                "x": float(getattr(obj, "XPosition", 0.0)),
                "y": float(getattr(obj, "YPosition", 0.0)),
                "z": float(getattr(obj, "ZPosition", 0.0)),
            },
            "tilt": {
                "x": float(getattr(obj, "TiltAboutX", 0.0)),
                "y": float(getattr(obj, "TiltAboutY", 0.0)),
                "z": float(getattr(obj, "TiltAboutZ", 0.0)),
            },
            "object_data": self._simple_properties(data) if data is not None else {},
            "parameters": parameters,
            "parameters_truncated": len(parameter_names) > self.MAX_PARAMETER_SNAPSHOT,
        }

    def summary(self) -> dict[str, Any]:
        nce = self._nce()
        count = int(getattr(nce, "NumberOfObjects", 0))
        if count > self.MAX_OBJECTS_RETURNED:
            raise BackendError("nsc_summary", f"object count {count} exceeds response limit")
        return {
            "number_of_objects": count,
            "objects": [self._snapshot(i) for i in range(1, count + 1)],
        }

    def get_object(self, object_number: int) -> dict[str, Any]:
        return self._snapshot(object_number)

    def _change_type(self, obj: Any, object_type: str | None) -> None:
        if not object_type:
            return
        settings = get_member(obj, "GetObjectTypeSettings")(self._object_type(object_type))
        if getattr(settings, "IsValid", True) is False:
            raise BackendError("nsc_set_object", f"object type {object_type!r} is not valid")
        if get_member(obj, "ChangeType")(settings) is False:
            raise BackendError("nsc_set_object", f"could not change object type to {object_type!r}")

    def add_object(
        self, *, object_type: str | None = None, comment: str | None = None
    ) -> dict[str, Any]:
        nce = self._nce()
        obj = get_member(nce, "AddObject")()
        number = int(getattr(obj, "ObjectNumber", getattr(nce, "NumberOfObjects", 0)))
        self._change_type(obj, object_type)
        if comment is not None:
            obj.Comment = comment
        return self._snapshot(number, obj)

    def insert_object(
        self, object_number: int, *, object_type: str | None = None
    ) -> dict[str, Any]:
        nce = self._nce()
        count = int(getattr(nce, "NumberOfObjects", 0))
        if object_number < 1 or object_number > count + 1:
            raise BackendError("nsc_insert_object", f"object_number must be 1..{count + 1}")
        obj = get_member(nce, "InsertNewObjectAt")(object_number)
        self._change_type(obj, object_type)
        return self._snapshot(object_number, obj)

    def remove_object(self, object_number: int) -> dict[str, Any]:
        self._object(object_number)
        removed = get_member(self._nce(), "RemoveObjectAt")(object_number)
        if removed is False:
            raise BackendError("nsc_remove_object", f"could not remove object {object_number}")
        return {"removed": True, "object_number": object_number}

    def set_object(
        self,
        object_number: int,
        *,
        object_type: str | None = None,
        comment: str | None = None,
        material: str | None = None,
        x_position: float | None = None,
        y_position: float | None = None,
        z_position: float | None = None,
        tilt_about_x: float | None = None,
        tilt_about_y: float | None = None,
        tilt_about_z: float | None = None,
        ref_object: int | None = None,
    ) -> dict[str, Any]:
        obj = self._object(object_number)
        self._change_type(obj, object_type)
        changes = {
            "Comment": comment,
            "Material": material,
            "XPosition": x_position,
            "YPosition": y_position,
            "ZPosition": z_position,
            "TiltAboutX": tilt_about_x,
            "TiltAboutY": tilt_about_y,
            "TiltAboutZ": tilt_about_z,
            "RefObject": ref_object,
        }
        for name, value in changes.items():
            if value is not None:
                setattr(obj, name, value)
        return self._snapshot(object_number, obj)

    def _parameter_cell(self, obj: Any, parameter: int) -> Any:
        if parameter < 1 or parameter > 250:
            raise BackendError("nsc_object_parameter", "parameter must be in 1..250")
        column = enum_member(self._api().Editors.NCE.ObjectColumn, f"Par{parameter}")
        getter = getattr(obj, "GetObjectCell", None) or getattr(obj, "GetCellAt", None)
        if not callable(getter):
            raise UnsupportedOperationError(
                "nsc_object_parameter", "object parameter cells unavailable"
            )
        try:
            return getter(column)
        except (TypeError, ValueError):
            # GetCellAt is a physical editor-column accessor; Par1 begins at column 11.
            return getter(parameter + 10)

    def get_object_parameter(self, object_number: int, parameter: int) -> dict[str, Any]:
        cell = self._parameter_cell(self._object(object_number), parameter)
        result = cell_snapshot(cell)
        result.update({"object_number": object_number, "parameter": parameter})
        return result

    def set_object_parameter(
        self, object_number: int, parameter: int, value: Any
    ) -> dict[str, Any]:
        cell = self._parameter_cell(self._object(object_number), parameter)
        if bool(getattr(cell, "IsReadOnly", False)):
            raise BackendError("nsc_set_object_parameter", f"parameter {parameter} is read-only")
        set_cell_value(cell, value)
        return self.get_object_parameter(object_number, parameter)

    @staticmethod
    def _close(resource: Any) -> None:
        close = getattr(resource, "Close", None)
        if callable(close):
            close()

    def _bound_source_rays(self, total_limit: int, cleanup: ExitStack) -> int:
        """Temporarily divide a total analysis-ray limit across enabled NSC sources."""
        nce = self._nce()
        candidates: list[tuple[Any, int]] = []
        for number in range(1, int(getattr(nce, "NumberOfObjects", 0)) + 1):
            obj = get_member(nce, "GetObjectAt")(number)
            kind = enum_name(getattr(obj, "Type", getattr(obj, "TypeName", "")))
            if not kind.casefold().startswith("source"):
                continue
            # INCERow.ObjectData is an IObject proxy, not the derived source interface.
            data = obj.ObjectData
            if not hasattr(data, "NumberOfAnalysisRays"):
                data = self._api().Editors.NCE.IObjectSources(data)
            original = int(data.NumberOfAnalysisRays)
            if original > 0:
                candidates.append((data, original))
        if not candidates:
            return 0
        per_source = total_limit // len(candidates)
        if not per_source:
            raise BackendError("nsc_ray_trace", "rays must cover each active source")
        for data, original in candidates:
            if original > per_source:
                cleanup.callback(setattr, data, "NumberOfAnalysisRays", original)
                data.NumberOfAnalysisRays = per_source
                if data.NumberOfAnalysisRays != per_source:
                    raise BackendError("nsc_ray_trace", "could not limit source rays")
        return len(candidates)

    @staticmethod
    def _check_clear(result: Any) -> None:
        # ZOS-API returns Analysis.ErrorType (Success == 0), not a boolean.
        if enum_name(result) not in {"Success", "0", "None"}:
            raise BackendError("nsc_clear_detectors", f"detector clear failed: {result}")

    def clear_detectors(self, *, object_number: int = 0) -> dict[str, Any]:
        if object_number < 0:
            raise BackendError("nsc_clear_detectors", "object_number must be zero or positive")
        if object_number:
            self._object(object_number)
        tool = get_member(get_member(self._system(), "Tools"), "OpenNSCRayTrace")()
        if tool is None:
            raise BackendError("nsc_clear_detectors", "NSC ray trace tool is unavailable")
        try:
            if object_number == 0:
                result = get_member(tool, "ClearDetectors")(0)
            else:
                clear_one = getattr(tool, "ClearDetectorObject", None)
                result = (
                    clear_one(object_number)
                    if callable(clear_one)
                    else tool.ClearDetectors(object_number)
                )
            self._check_clear(result)
            return {"cleared": True, "object_number": object_number, "result": enum_name(result)}
        finally:
            self._close(tool)

    def ray_trace(
        self,
        *,
        split: bool = True,
        scatter: bool = False,
        clear_detectors: bool = True,
        rays: int = 100_000,
        use_polarization: bool = False,
        ignore_errors: bool = True,
        save_zrd: bool = False,
        zrd_file: str | None = None,
        zrd_format: str = "CompressedFullData",
    ) -> dict[str, Any]:
        if rays < 1 or rays > self.MAX_RAY_HINT:
            raise BackendError("nsc_ray_trace", f"rays must be in 1..{self.MAX_RAY_HINT}")
        if save_zrd and not zrd_file:
            raise BackendError("nsc_ray_trace", "zrd_file is required when save_zrd is true")
        system = self._system()
        resolved_zrd = staged = None
        if save_zrd:
            resolved_zrd = _zrd_path(system, zrd_file or "", writing=True)
            staged = resolved_zrd.with_name(f"{uuid4().hex}.ZRD")
        elif zrd_file is not None:
            raise BackendError("nsc_ray_trace", "zrd_file requires save_zrd=true")
        with ExitStack() as cleanup:
            bounded_sources = self._bound_source_rays(rays, cleanup)
            tool = get_member(get_member(system, "Tools"), "OpenNSCRayTrace")()
            if tool is None:
                raise BackendError("nsc_ray_trace", "NSC ray trace tool is unavailable")
            cleanup.callback(self._close, tool)
            tool.SplitNSCRays = split
            tool.ScatterNSCRays = scatter
            tool.UsePolarization = use_polarization
            tool.IgnoreErrors = ignore_errors
            tool.SaveRays = save_zrd
            if staged is not None:
                tool.SaveRaysFile = staged.name
                tool.Filter = ""
                tool.SavePaths = False
                tool.ZRDFormat = enum_member(self._api().Tools.RayTrace.ZRDFormatType, zrd_format)
                if (
                    not tool.SaveRays
                    or tool.SaveRaysFile != staged.name
                    or tool.Filter
                    or tool.SavePaths
                    or enum_name(tool.ZRDFormat) != zrd_format
                ):
                    raise BackendError("nsc_ray_trace", "ZRD configuration rejected")
            if clear_detectors:
                self._check_clear(tool.ClearDetectors(0))
            ran = get_member(tool, "RunAndWaitForCompletion")()
            if ran is False or not bool(getattr(tool, "Succeeded", True)):
                raise BackendError(
                    "nsc_ray_trace", str(getattr(tool, "ErrorMessage", "ray trace failed"))
                )
            result = {
                "completed": True,
                "split": split,
                "scatter": scatter,
                "use_polarization": use_polarization,
                "ignore_errors": ignore_errors,
                "detectors_cleared": clear_detectors,
                "ray_count_limit": rays,
                "bounded_sources": bounded_sources,
                "saved_zrd": save_zrd,
                "zrd_file": zrd_file,
                "zrd_path": str(resolved_zrd) if resolved_zrd is not None else None,
                "zrd_format": zrd_format if save_zrd else None,
                "total_ray_energy": float(tool.GetTotalRayEnergy())
                if callable(getattr(tool, "GetTotalRayEnergy", None))
                else None,
            }

        if staged is not None and resolved_zrd is not None:
            if not staged.is_file() or staged.resolve() != staged or not staged.stat().st_size:
                raise BackendError("nsc_ray_trace", "no nonempty ZRD was created")
            if os.name == "nt":
                staged.rename(resolved_zrd)  # Windows refuses to replace existing files.
            else:
                os.link(staged, resolved_zrd)
                staged.unlink()
        return result

    @staticmethod
    def _flatten(data: Any) -> tuple[list[Any], list[int]]:
        get_length = getattr(data, "GetLength", None)
        if callable(get_length):
            rows, columns = int(get_length(0)), int(get_length(1))
            values = [data[row, column] for row in range(rows) for column in range(columns)]
            return values, [rows, columns]
        converted = to_python(data)
        if isinstance(converted, list) and converted and isinstance(converted[0], list):
            rows = len(converted)
            columns = max((len(row) for row in converted), default=0)
            return [value for row in converted for value in row], [rows, columns]
        values = list(converted) if isinstance(converted, list) else [converted]
        return values, [len(values)]

    @staticmethod
    def _stats(values: Iterable[Any]) -> dict[str, Any]:
        numeric = [float(value) for value in values if isinstance(value, (int, float))]
        if not numeric:
            return {"count": 0, "sum": 0.0, "min": None, "max": None}
        return {
            "count": len(numeric),
            "sum": sum(numeric),
            "min": min(numeric),
            "max": max(numeric),
        }

    @staticmethod
    def _detector_quantity(data_type: int, quantity: str | None) -> tuple[int, str, str | None]:
        if data_type not in {1, 2, 3}:
            raise BackendError("nsc_detector", "data_type must be 1, 2, or 3")
        choices = {
            "incoherentflux": (1, "incoherent_flux", None),
            "coherentreal": (2, "coherentreal", "Real"),
            "coherentimaginary": (2, "coherentimaginary", "Imaginary"),
            "coherentamplitude": (2, "coherentamplitude", "Amplitude"),
            "coherentpower": (2, "coherent_power", "Power"),
            "coherentphasedegrees": (3, "coherent_phase_degrees", None),
        }
        default = {1: "incoherentflux", 2: "coherentpower", 3: "coherentphasedegrees"}
        key = quantity.casefold() if quantity is not None else default[data_type]
        if key not in choices:
            raise BackendError("nsc_detector", f"invalid detector quantity: {quantity}")
        return choices[key]

    def detector_data(
        self,
        object_number: int,
        *,
        data_type: int = 1,
        max_values: int = 4096,
        quantity: str | None = None,
    ) -> dict[str, Any]:
        self._object(object_number)
        data_type, kind, component = self._detector_quantity(data_type, quantity)
        if max_values < 0 or max_values > self.MAX_DETECTOR_VALUES:
            raise BackendError(
                "nsc_detector_data", f"max_values must be in 0..{self.MAX_DETECTOR_VALUES}"
            )
        nce = self._nce()
        if data_type == 1:
            values, shape = self._flatten(
                get_member(nce, "GetAllDetectorDataSafe")(object_number, 0)
            )
        elif component is not None:
            detector_type = enum_member(self._api().Editors.NCE.DetectorDataType, component)
            values, shape = self._flatten(
                get_member(nce, "GetAllCoherentDataSafe")(object_number, detector_type)
            )
        else:
            real_type = enum_member(self._api().Editors.NCE.DetectorDataType, "Real")
            imaginary_type = enum_member(self._api().Editors.NCE.DetectorDataType, "Imaginary")
            real, shape = self._flatten(
                get_member(nce, "GetAllCoherentDataSafe")(object_number, real_type)
            )
            imaginary, imaginary_shape = self._flatten(
                get_member(nce, "GetAllCoherentDataSafe")(object_number, imaginary_type)
            )
            if shape != imaginary_shape or len(real) != len(imaginary):
                raise BackendError("nsc_detector_data", "coherent detector arrays do not match")
            values = [
                math.degrees(math.atan2(float(y), float(x)))
                for x, y in zip(real, imaginary, strict=True)
            ]
        total = len(values)
        return {
            "object_number": object_number,
            "data_type": data_type,
            "kind": kind,
            "shape": shape,
            "statistics": self._stats(values),
            "values": values[:max_values],
            "returned_values": min(total, max_values),
            "total_values": total,
            "truncated": total > max_values,
        }

    def detector_pixel(
        self, object_number: int, pixel: int, *, data_type: int = 1, quantity: str | None = None
    ) -> dict[str, Any]:
        self._object(object_number)
        data_type, kind, component = self._detector_quantity(data_type, quantity)
        nce = self._nce()
        if data_type == 1:
            result = get_member(nce, "GetDetectorData")(object_number, pixel, 0, 0.0)
        elif component is not None:
            detector_type = enum_member(self._api().Editors.NCE.DetectorDataType, component)
            result = get_member(nce, "GetCoherentData")(object_number, pixel, detector_type, 0.0)
        else:
            get_coherent = get_member(nce, "GetCoherentData")
            types = self._api().Editors.NCE.DetectorDataType
            real = _result_values(
                get_coherent(object_number, pixel, enum_member(types, "Real"), 0.0)
            )
            imaginary = _result_values(
                get_coherent(object_number, pixel, enum_member(types, "Imaginary"), 0.0)
            )
            if any(len(part) > 1 and not part[0] for part in (real, imaginary)):
                raise BackendError("nsc_detector_pixel", "OpticStudio could not read phase data")
            result = (True, math.degrees(math.atan2(float(imaginary[-1]), float(real[-1]))))
        values = _result_values(result)
        success = bool(values[0]) if len(values) > 1 else True
        value = values[-1]
        if not success:
            raise BackendError("nsc_detector_pixel", "OpticStudio could not read detector data")
        return {
            "object_number": object_number,
            "pixel": pixel,
            "data_type": data_type,
            "kind": kind,
            "value": float(value),
        }

    def get_source_spectrum(self, object_number: int) -> dict[str, Any]:
        obj = self._object(object_number)
        sources = getattr(obj, "SourcesData", None)
        if sources is None or not bool(getattr(sources, "IsSourcesAvailable", True)):
            raise BackendError("nsc_get_source_spectrum", "object has no source-spectrum data")
        mode = enum_name(sources.SourceColor)
        settings = sources.SourceColorSettings
        branch = getattr(settings, f"_S_{mode}", settings)
        values = self._simple_properties(branch, limit=32)
        return {"object_number": object_number, "mode": mode, "settings": values}

    def set_source_spectrum(
        self, object_number: int, mode: str, settings: dict[str, Any]
    ) -> dict[str, Any]:
        obj = self._object(object_number)
        sources = getattr(obj, "SourcesData", None)
        if sources is None or not bool(getattr(sources, "IsSourcesAvailable", True)):
            raise BackendError("nsc_set_source_spectrum", "object has no source-spectrum data")
        selected = enum_member(self._api().Editors.NCE.SourceColorMode, mode)
        canonical = enum_name(selected)
        aliases = {
            "x": "X",
            "y": "Y",
            "z": "Z",
            "spectrumCount": "SpectrumCount",
            "wavelengthFrom": "WavelengthFrom",
            "wavelengthTo": "WavelengthTo",
            "temperatureK": "TemperatureK",
            "spectrumFile": "SpectrumFile",
            "chromaticityX": "cx",
            "chromaticityY": "cy",
            "red": "R",
            "green": "G",
            "blue": "B",
            "uPrime": "u",
            "vPrime": "v",
        }
        operation = "nsc_set_source_spectrum"
        fields = {
            "SystemWavelengths": set(),
            "SpectrumFile": {"SpectrumFile"},
            "CIE1931Tristimulus": {"X", "Y", "Z"},
            "CIE1931Chromaticity": {"cx", "cy"},
            "CIE1931RGB": {"R", "G", "B"},
            "CIE1976": {"u", "v"},
            "BlackBodySpectrum": {"TemperatureK"},
            "ColorTemperature": {"TemperatureK"},
            "UniformPowerSpectrum": set(),
            "D65White": set(),
        }
        for kind, allowed in fields.items():
            if kind not in ("SystemWavelengths", "SpectrumFile"):
                allowed.update(("SpectrumCount", "WavelengthFrom", "WavelengthTo"))
        changes = {aliases.get(k, k): v for k, v in settings.items()}
        if not changes.keys() <= fields[canonical] or len(changes) != len(settings):
            raise BackendError(operation, f"invalid or duplicate field for {canonical}")
        for key, value in changes.items():
            if key == "SpectrumFile":
                if not isinstance(value, str) or not re.fullmatch(r"[\w -]+\.[\w]+", value):
                    raise BackendError(operation, "expected installed spectrum file name")
            elif (
                type(value) not in (float, int)
                or not math.isfinite(value)
                or (key == "SpectrumCount" and (type(value) is not int or not 1 <= value <= 1000))
                or (key in ("TemperatureK", "WavelengthFrom", "WavelengthTo") and value <= 0)
            ):
                raise BackendError(operation, f"invalid {key}")
        if changes.get("WavelengthFrom", 0) >= changes.get("WavelengthTo", math.inf):
            raise BackendError(operation, "wavelengths must increase")
        previous = sources.SourceColor
        original = self.get_source_spectrum(object_number)["settings"]
        try:
            sources.SourceColor = selected
            branch = getattr(sources.SourceColorSettings, f"_S_{canonical}", None)
            if branch is None or sources.SourceColor != selected:
                raise BackendError(operation, "typed source settings are unavailable")
            for key, value in changes.items():
                setattr(branch, key, value)
            actual = self.get_source_spectrum(object_number)
            if not actual["settings"].get("IsValid") or any(
                actual["settings"].get(k) != v for k, v in changes.items()
            ):
                raise BackendError(operation, "source spectrum readback failed")
            return actual
        except Exception:
            sources.SourceColor = previous
            name = enum_name(previous)
            old = getattr(sources.SourceColorSettings, f"_S_{name}")
            for key in fields[name] & original.keys():
                setattr(old, key, original[key])
            raise

    def _detector_suffix(self, object_number: int) -> str:
        name = str(getattr(self._object(object_number), "TypeName", "")).casefold()
        for marker, suffix in (
            ("polar", ".ddp"),
            ("rectangle", ".ddr"),
            ("color", ".ddc"),
            ("volume", ".ddv"),
        ):
            if marker in name:
                return suffix
        raise BackendError("nsc_detector_file", "unsupported detector object type")

    def save_detector(
        self, object_number: int, file_path: str, *, overwrite: bool = False
    ) -> dict[str, Any]:
        from pathlib import Path

        path = Path(file_path).expanduser().resolve()
        suffix = self._detector_suffix(object_number)
        if path.suffix.casefold() != suffix:
            raise BackendError("nsc_save_detector", f"detector requires {suffix} file")
        if path.exists() and not overwrite:
            raise BackendError("nsc_save_detector", "destination exists; set overwrite=true")
        if not path.parent.is_dir():
            raise BackendError("nsc_save_detector", "destination parent does not exist")
        if get_member(self._nce(), "SaveDetector")(object_number, str(path)) is False:
            raise BackendError("nsc_save_detector", "OpticStudio did not save detector")
        return {"object_number": object_number, "file_path": str(path), "saved": True}

    def load_detector(
        self, object_number: int, file_path: str, *, append_data: bool = False
    ) -> dict[str, Any]:
        from pathlib import Path

        path = Path(file_path).expanduser().resolve()
        suffix = self._detector_suffix(object_number)
        if not path.is_file() or path.suffix.casefold() != suffix:
            raise BackendError("nsc_load_detector", f"existing {suffix} file is required")
        if get_member(self._nce(), "LoadDetector")(object_number, str(path), append_data) is False:
            raise BackendError("nsc_load_detector", "OpticStudio did not load detector")
        return {
            "object_number": object_number,
            "file_path": str(path),
            "loaded": True,
            "append_data": append_data,
        }

    def polar_detector_data(
        self, object_number: int, quantity: str, *, max_values: int = 4096
    ) -> dict[str, Any]:
        self._detector_suffix(object_number)
        if max_values < 0 or max_values > self.MAX_DETECTOR_VALUES:
            raise BackendError("nsc_polar_detector_data", "max_values exceeds limit")
        enum = enum_member(self._api().Editors.NCE.PolarDetectorDataType, quantity)
        values, shape = self._flatten(self._nce().GetAllPolarDetectorDataSafe(object_number, enum))
        return {
            "object_number": object_number,
            "quantity": quantity,
            "shape": shape,
            "statistics": self._stats(values),
            "values": values[:max_values],
            "total_values": len(values),
            "truncated": len(values) > max_values,
        }

    def polar_detector_pixel(self, object_number: int, pixel: int, quantity: str) -> dict[str, Any]:
        self._detector_suffix(object_number)
        enum = enum_member(self._api().Editors.NCE.PolarDetectorDataType, quantity)
        result = _result_values(self._nce().GetPolarDetectorData(object_number, pixel, enum, 0.0))
        if len(result) > 1 and not bool(result[0]):
            raise BackendError("nsc_polar_detector_pixel", "OpticStudio could not read polar data")
        return {
            "object_number": object_number,
            "pixel": pixel,
            "quantity": quantity,
            "value": float(result[-1]),
        }

    def detector_viewer(
        self,
        object_number: int,
        *,
        show_as: str = "FalseColor",
        data_type: str = "IncoherentIrradiance",
        scale: str = "Linear",
        smoothing: int = 0,
        filter: str | None = None,
        zrd_file: str | None = None,
        max_cells: int = 4096,
    ) -> dict[str, Any]:
        if max_cells < 1 or max_cells > 20_000:
            raise BackendError("nsc_detector_viewer", "max_cells must be in 1..20000")
        system = self._system()
        obj = self._object(object_number)
        if not enum_name(obj.Type).startswith("Detector"):
            raise BackendError("nsc_detector_viewer", "expected detector object")
        check_pair(system, zrd_file, filter)

        def configure(settings: Any) -> None:
            select_detector(settings, object_number, zrd_file, filter)
            settings.ShowAs = enum_member(type(settings.ShowAs), show_as)
            settings.DataType = enum_member(type(settings.DataType), data_type)
            settings.Scale = enum_member(type(settings.Scale), scale)
            settings.Smoothing = smoothing
            settings.OutFile = ""
            if (
                settings.ShowAs != enum_member(type(settings.ShowAs), show_as)
                or settings.DataType != enum_member(type(settings.DataType), data_type)
                or settings.Scale != enum_member(type(settings.Scale), scale)
                or settings.Smoothing != smoothing
                or settings.OutFile
            ):
                raise BackendError("nsc_detector_viewer", "detector settings rejected")

        def extract(results: Any) -> dict[str, Any]:
            if (
                results.NumberOfMessages
                or results.NumberOfDataGridsRgb + results.NumberOfDataGrids != 1
            ):
                raise BackendError("nsc_detector_viewer", "expected one valid detector grid")
            grids = []
            if int(getattr(results, "NumberOfDataGridsRgb", 0)):
                grid = results.GetDataGridRgb(0)
                nx, ny = int(grid.Nx), int(grid.Ny)
                if nx * ny > max_cells:
                    raise BackendError("nsc_detector_viewer", "RGB detector grid exceeds max_cells")
                colors = [[float(c.R), float(c.G), float(c.B)] for c in grid.Values]
                if (
                    not colors
                    or len(colors) != nx * ny
                    or not all(math.isfinite(x) for c in colors for x in c)
                ):
                    raise BackendError("nsc_detector_viewer", "invalid RGB grid")
                grids.append({"shape": [ny, nx], "values": colors, "rgb": True})
            else:
                grid = results.GetDataGrid(0)
                if not 1 <= grid.Nx * grid.Ny <= 1_000_000:
                    raise BackendError("nsc_detector_viewer", "invalid or oversized grid")
                values, shape = self._flatten(grid.Values)
                if not all(math.isfinite(v) for v in values):
                    raise BackendError("nsc_detector_viewer", "invalid grid values")
                grids.append(
                    {
                        "shape": shape,
                        "values": values[:max_cells],
                        "rgb": False,
                        "truncated": len(values) > max_cells,
                    }
                )
            return {
                "object_number": object_number,
                "show_as": show_as,
                "data_type": data_type,
                "scale": scale,
                "zrd_file": zrd_file,
                "filter": filter,
                "smoothing": smoothing,
                "grids": grids,
            }

        with analysis_copy(system) as scratch:
            return AnalysisRunner(scratch, self._api()).run(
                "DetectorViewer",
                factory_name="New_DetectorViewer",
                configure=configure,
                extract=extract,
            )

    def convert_to_nonsequential(self) -> dict[str, Any]:
        system = self._require_system()
        if "nonsequential" in enum_name(getattr(system, "Mode", "")).casefold():
            return {"converted": False, "mode": "NonSequential", "already_in_mode": True}
        if get_member(system, "MakeNonSequential")() is False:
            raise BackendError("nsc_convert_to_nonsequential", "OpticStudio refused conversion")
        return {"converted": True, "mode": enum_name(getattr(system, "Mode", "NonSequential"))}

    def convert_to_sequential(
        self, *, first_object: int | None = None, last_object: int | None = None
    ) -> dict[str, Any]:
        system = self._system()
        count = int(getattr(get_member(system, "NCE"), "NumberOfObjects", 0))
        first = 1 if first_object is None else first_object
        last = count if last_object is None else last_object
        if count == 0:
            raise BackendError("nsc_convert_to_sequential", "cannot convert an empty NSC system")
        if first != 1 or last != count:
            raise UnsupportedOperationError(
                "nsc_convert_to_sequential",
                f"partial object-range conversion is unsafe; select the complete range 1..{count}",
            )
        if get_member(system, "MakeSequential")() is False:
            raise BackendError(
                "nsc_convert_to_sequential",
                "OpticStudio refused conversion; the NSC objects are not sequentially eligible",
            )
        return {
            "converted": True,
            "mode": enum_name(getattr(system, "Mode", "Sequential")),
            "first_object": first,
            "last_object": last,
        }


def build_operation_map(require_system: SystemProvider, api: ApiProvider) -> dict[str, Operation]:
    return NSCSubsystem(require_system, api).operation_map()


__all__ = ["NSCSubsystem", "build_operation_map"]
