"""Standalone layout, CAD and project exchange on isolated local paths."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name
from zemax_mcp.zos.protocol import ApplicationOwnership

from .diagnostics import context
from .zar import _safe_name

Result = dict[str, Any]
Accessor = Callable[[], Any]
_PROJECT_SCOPE = "One .zos, optional .zda, flat local AGF/coatings/ABg only; no additional files."


def _file(ext: str) -> Result:
    return {
        "type": "string",
        "description": f"New absolute .{ext} path in a caller-owned local folder; no overwrite",
    }


SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    "export_layout": (
        "Export an 800 x 480 sequential cross-section PNG with all fields and wavelengths. "
        "Owned standalone; requires images extra.",
        "advanced-analysis",
        {"filePath": _file("png")},
        ("filePath",),
    ),
    "export_cad": (
        "Export a sequential surface range as STEP solids in the current configuration "
        "without rays. Owned standalone.",
        "advanced-analysis",
        {
            "filePath": _file("step"),
            "firstSurface": {"type": "integer", "description": "First physical surface, one-based"},
            "lastSurface": {
                "type": "integer",
                "description": "Last physical surface, inclusive, before image",
            },
        },
        ("filePath", "firstSurface", "lastSurface"),
    ),
    "create_zprj": (
        "Archive a saved unmodified sequential project in owned standalone mode. " + _PROJECT_SCOPE,
        "lifecycle",
        {"filePath": _file("zprj")},
        ("filePath",),
    ),
    "restore_zprj": (
        "Restore a trusted project in a separate owned standalone system. " + _PROJECT_SCOPE,
        "lifecycle",
        {
            "filePath": {"type": "string", "description": "Existing trusted local .zprj path"},
            "outputFolder": {
                "type": "string",
                "description": "New absolute isolated local folder; must not exist",
            },
            "trusted": {
                "type": "boolean",
                "description": "Explicitly confirm the archive is from a trusted source",
            },
        },
        ("filePath", "outputFolder", "trusted"),
    ),
}


def _redirect(path: Path) -> bool:
    return (
        bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        or path.is_symlink()
    )


def _destination(operation: str, raw: str, suffix: str, *, existing: bool = False) -> Path:
    path = Path(raw)
    if (
        not path.is_absolute()
        or path.anchor.startswith(("\\\\", "//"))
        or not path.name
        or not all(_safe_name(part) for part in path.parts[1:])
        or (suffix and path.suffix.lower() != suffix)
    ):
        raise BackendError(
            operation, f"provide an absolute local path for a new {suffix or 'folder'}"
        )
    if (
        not path.parent.is_dir()
        or any(_redirect(p) for p in path.parents)
        or path.parent.resolve() != path.parent
    ):
        raise BackendError(operation, "use an existing parent without links or junctions")
    if existing:
        if (
            not path.is_file()
            or _redirect(path)
            or not path.stat().st_size
            or path.stat().st_nlink != 1
        ):
            raise BackendError(operation, "expected a nonempty local input file without links")
    elif os.path.lexists(path):
        raise BackendError(operation, "destination already exists")
    return path


@contextmanager
def _stage(operation: str, destination: Path) -> Iterator[Path]:
    """Let native writers see only a private directory; never replace a racing file."""
    with TemporaryDirectory(prefix="exchange-", dir=destination.parent) as folder:
        root = Path(folder)
        staged = root / ("export" + destination.suffix.lower())
        yield staged
        if (
            list(root.iterdir()) != [staged]
            or _redirect(staged)
            or not staged.is_file()
            or not staged.stat().st_size
            or staged.stat().st_nlink != 1
        ):
            raise BackendError(operation, "expected one nonempty, local output file")
        if os.name == "nt":
            staged.rename(destination)  # Windows rename refuses existing destinations.
        else:
            os.link(staged, destination)


@contextmanager
def _tool(operation: str, tool: Any) -> Iterator[Any]:
    if tool is None:
        raise BackendError(operation, "native tool unavailable or another tool is open")
    try:
        yield tool
    finally:
        try:
            if tool.IsRunning and tool.CanCancel:
                tool.Cancel()
        finally:
            if tool.Close() is False:
                raise BackendError(operation, "could not close native tool")


def _run(operation: str, tool: Any) -> None:
    if tool.IsAsynchronous:
        status = enum_name(tool.RunAndWaitWithTimeout(60.0))
    else:
        status = "Completed" if tool.Run() else "FailedToStart"
    if status != "Completed" or tool.IsRunning or not tool.Succeeded:
        raise BackendError(operation, f"native operation failed ({status})")


@contextmanager
def _scratch(operation: str, active: Any, scratch: Any) -> Iterator[Any]:
    if scratch is None or scratch.SystemID == active.SystemID:
        raise BackendError(operation, "a separate optical system is required")
    try:
        yield scratch
    finally:
        if scratch.Close(False) is False:
            raise BackendError(operation, "failed to close temporary system")


def _set(tool: Any, operation: str, **values: Any) -> None:
    for key, value in values.items():
        setattr(tool, key, value)
    for key, value in values.items():
        if getattr(tool, key) != value:
            raise BackendError(operation, f"native setting rejected: {key}")


def _layout(system: Any, path: Path) -> Result:
    # Native SaveImageAsFile rejects PNG on 2025 R1.01. Use its RGB channel instead.
    from importlib import import_module

    try:
        image = import_module("PIL.Image")
    except ImportError as exc:
        raise BackendError("export_layout", "install the images extra for PNG output") from exc
    import numpy as np
    from System import Array, Int32  # type: ignore[import-not-found]

    op = "export_layout"
    width, height = 800, 480
    last = system.LDE.NumberOfSurfaces - 1
    with _tool(op, system.Tools.Layouts.OpenCrossSectionExport()) as t:
        t.SetFieldsAll()
        t.SetWavelengthsAll()
        _set(
            t,
            op,
            SaveImageAsFile=False,
            OutputPixelWidth=width,
            OutputPixelHeight=height,
            StartSurface=1,
            EndSurface=last,
            NumberOfRays=5,
            Configuration=system.MCE.CurrentConfiguration,
        )
        if t.Field != -1 or t.Wavelength != -1:
            raise BackendError(op, "all fields and wavelengths required")
        _run(op, t)
        pixels = t.ImageExportData
        if not pixels or (pixels.Width, pixels.Height) != (width, height):
            raise BackendError(op, "missing or incorrect image dimensions")
        planes = [Array.CreateInstance(Int32, width * height) for _ in range(3)]
        pixels.FillValues(width * height, *planes)
        rgb = np.stack([np.asarray(p) for p in planes], axis=1).reshape(height, width, 3)
        if rgb.min() < 0 or rgb.max() > 255 or not (rgb != rgb[0, 0]).any():
            raise BackendError(op, "invalid or uniform cross-section image")
        data = rgb.astype(np.uint8)
    with image.fromarray(data) as png, path.open("xb") as stream:
        png.save(stream, format="PNG")
    with image.open(path) as check:
        if check.format != "PNG" or not np.array_equal(np.asarray(check), data):
            raise BackendError(op, "PNG verification failed")
    return {
        "format": "PNG",
        "layout": "cross_section",
        "width": width,
        "height": height,
        "rays": 5,
        "first_surface": 1,
        "last_surface": last,
        "fields": "all",
        "wavelengths": "all",
    }


def _step_metrics(path: Path) -> Result:
    op = "export_cad"
    if not path.is_file() or _redirect(path) or not 0 < path.stat().st_size <= 64 * 1024**2:
        raise BackendError(op, "expected a local STEP file up to 64 MiB")
    raw = path.read_bytes().strip()
    if not raw.startswith(b"ISO-10303-21;") or not raw.endswith(b"END-ISO-10303-21;"):
        raise BackendError(op, "invalid STEP signature")
    counts = {}
    for name in ("ADVANCED_FACE", "CLOSED_SHELL", "MANIFOLD_SOLID_BREP"):
        count = len(re.findall(rb"#\d+\s*=\s*" + name.encode() + rb"\s*\(", raw))
        if not count:
            raise BackendError(op, "STEP output lacks solid geometry")
        counts[name] = count
    return {"format": "STEP", "geometry_entities": counts}


_FOLDERS = {
    "Project": ("", {".zos", ".zda"}),
    "GlassCat": ("GLASSCAT", {".agf"}),
    "Coatings": ("COATINGS", {".dat"}),
    "ABgData": ("ABG_DATA", {".dat"}),
}


def _members(op: str, t: Any) -> set[Path]:
    count = int(t.NumberOfFilesInArchive)
    if t.NumberOfAdditionalFiles or not 1 <= count <= 256:
        raise BackendError(op, "expected 1..256 local entries and no additional files")
    members = set()
    for i in range(count):
        item = t.GetFile(i)
        name = str(t.GetFileNameInArchive(i))
        if (
            not item
            or item.Name != name
            or not _safe_name(name)
            or item.RelativePath
            or enum_name(item.Source) != "Project"
        ):
            raise BackendError(op, "unsafe or non-project archive entry")
        group = enum_name(item.KnownFolder)
        folder, types = _FOLDERS.get(group, ("", set()))
        member = Path(folder) / name
        if member.suffix.lower() not in types or member in members:
            raise BackendError(op, "unsupported or duplicate project member")
        members.add(member)
    lenses = [p for p in members if p.suffix.lower() == ".zos"]
    if len(lenses) != 1 or any(
        p.suffix.lower() == ".zda" and p.stem.casefold() != lenses[0].stem.casefold()
        for p in members
    ):
        raise BackendError(op, "one .zos and only its matching .zda are supported")
    return members


def _verify_tree(root: Path, members: set[Path]) -> int:
    # Opening a project can compile a local BGF alongside its AGF.
    optional = {p.with_suffix(".BGF") for p in members if p.suffix.lower() == ".agf"}
    found = set()
    for path in root.rglob("*"):
        if _redirect(path) or path.resolve() != path:
            raise BackendError("restore_zprj", "redirected output in restored tree")
        if path.is_dir():
            continue
        if not path.is_file() or path.stat().st_nlink != 1 or not path.stat().st_size:
            raise BackendError("restore_zprj", "invalid restored file")
        found.add(path.relative_to(root))
    if not members <= found <= members | optional:
        raise BackendError("restore_zprj", "restored project does not match archive inventory")
    return len(found)


class Exchange:
    def __init__(self, system: Accessor, api: Accessor, ownership: Accessor) -> None:
        self.system = system
        self.api = api
        self.ownership = ownership

    def _active(self, op: str) -> Any:
        if self.ownership() != ApplicationOwnership.OWNED:
            raise BackendError(op, "requires an owned standalone connection")
        s = self.system()
        if enum_name(s.Mode) != "Sequential":
            raise BackendError(op, "sequential system required")
        return s

    def export_layout(self, *, file_path: str) -> Result:
        op = "export_layout"
        active = self._active(op)
        destination = _destination(op, file_path, ".png")
        # Layout settings mark a system dirty even if no file is saved.
        with _stage(op, destination) as path, _scratch(op, active, active.CopySystem()) as s:
            result = {**context(s), **_layout(s, path)}
        return {**result, "file_path": str(destination), "size_bytes": destination.stat().st_size}

    def export_cad(self, *, file_path: str, first_surface: int, last_surface: int) -> Result:
        op = "export_cad"
        active = self._active(op)
        destination = _destination(op, file_path, ".step")
        if (
            type(first_surface) is not int
            or type(last_surface) is not int
            or not 1 <= first_surface < last_surface <= active.LDE.NumberOfSurfaces - 2
        ):
            raise BackendError(op, "select at least two surfaces between object and image")
        with _stage(op, destination) as path, _scratch(op, active, active.CopySystem()) as s:
            meta = context(s)
            with _tool(op, s.Tools.OpenExportCAD()) as t:
                t.SetSingleConfiguration(meta["configuration"])
                _set(
                    t,
                    op,
                    FileType=self.api().Tools.General.CADFileType.STEP,
                    OutputFileName=str(path),
                    FirstSurface=first_surface,
                    LastSurface=last_surface,
                    NumberOfRays=0,
                    ExportChiefRay=False,
                    ExportRayFootprint=False,
                    ExportDummySurfaces=False,
                    SurfacesAsSolids=True,
                )
                if t.Configuration != meta["configuration"]:
                    raise BackendError(op, "configuration mismatch")
                _run(op, t)
            metrics = _step_metrics(path)
        return {
            **meta,
            **metrics,
            "first_surface": first_surface,
            "last_surface": last_surface,
            "rays": 0,
            "file_path": str(destination),
            "size_bytes": destination.stat().st_size,
        }

    def _project(self, active: Any, archive: Path, root: Path | None) -> Result:
        op = "restore_zprj" if root else "create_zprj"
        scratch = active.TheApplication.CreateNewSystem(self.api().SystemType.Sequential)
        with _scratch(op, active, scratch), _tool(op, scratch.Tools.OpenRestoreProject()) as t:
            if enum_name(t.SetFileName(str(archive))) != "Okay" or Path(t.ArchiveFile) != archive:
                raise BackendError(op, "native project archive readback failed")
            members = _members(op, t)
            if root is None:
                return {"archive_file_count": len(members)}
            root.mkdir()
            if not t.SetOutputFolder(str(root)):
                raise BackendError(op, "project output folder rejected")
            # 2025 R1.01 returns false for fixed Project (.zos/.zda) rows even
            # when every source is Project. Require per-dependency success AND
            # read back every row rather than relying on the aggregate status.
            t.SetAllFilesToProject()
            for i in range(len(members)):
                if enum_name(t.GetFile(i).KnownFolder) != "Project" and not t.UseProjectFile(i):
                    raise BackendError(op, "cannot isolate project dependency")
            t.SetFilesNoOverwrite()
            if (
                _members(op, t) != members
                or Path(t.GetOutputFolder()) != root
                or root.resolve() != root
                or _redirect(root)
                or any(root.iterdir())
            ):
                raise BackendError(op, "isolated extraction could not be confirmed")
            _run(op, t)
            lens = Path(scratch.SystemFile)
            if (
                not scratch.IsProjectDirectory
                or lens.parent != root
                or Path(lens.name) not in members
                or lens.suffix.lower() != ".zos"
            ):
                raise BackendError(op, "restored project lens was not local")
        return {
            "output_folder": str(root),
            "lens_path": str(lens),
            "archive_file_count": len(members),
            "restored_file_count": _verify_tree(root, members),
            "project_directory": True,
        }

    def create_zprj(self, *, file_path: str) -> Result:
        op = "create_zprj"
        s = self._active(op)
        if not s.IsProjectDirectory or s.NeedsSave:
            raise BackendError(op, "requires an existing saved, unmodified project")
        _destination(op, str(s.SystemFile), ".zos", existing=True)
        destination = _destination(op, file_path, ".zprj")
        with _stage(op, destination) as path:
            with _tool(op, s.Tools.OpenCreateProject()) as t:
                _set(t, op, UseDataCompression=True)
                if not t.SetArchiveFileName(str(path)) or Path(t.GetArchiveFileName()) != path:
                    raise BackendError(op, "project archive destination rejected")
                _run(op, t)
            _destination(op, str(path), ".zprj", existing=True)
            result = self._project(s, path, None)
        return {
            **result,
            "archive_path": str(destination),
            "size_bytes": destination.stat().st_size,
            "use_data_compression": True,
        }

    def restore_zprj(self, *, file_path: str, output_folder: str, trusted: bool) -> Result:
        op = "restore_zprj"
        if trusted is not True:
            raise BackendError(op, "trusted=true required for project restore")
        active = self._active(op)
        archive = _destination(op, file_path, ".zprj", existing=True)
        root = _destination(op, output_folder, "")
        return self._project(active, archive, root)


def build_operation_map(
    system: Accessor, api: Accessor, ownership: Accessor
) -> dict[str, Callable[..., Result]]:
    ops = Exchange(system, api, ownership)
    return {name: getattr(ops, name) for name in SPECS}
