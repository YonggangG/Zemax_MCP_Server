"""Native OpticStudio ZAR operations. Restore only archives from trusted sources."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from typing import Any
from uuid import uuid4

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name


def _safe_name(name: str) -> bool:
    return (
        bool(name)
        and not name.endswith((" ", "."))
        and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
        and not PureWindowsPath(name).is_reserved()
    )


def _path(operation: str, raw: str, *, folder: bool = False) -> Path:
    path = Path(raw)
    if not path.is_absolute() or not path.name or not all(_safe_name(p) for p in path.parts[1:]):
        raise BackendError(operation, "provide an absolute path without traversal or device names")
    if not folder and path.suffix.lower() != ".zar":
        raise BackendError(operation, "filePath must end in .zar")
    if not path.parent.is_dir() or path.resolve() != path or path.is_symlink():
        raise BackendError(operation, "use an existing parent directory and no links or junctions")
    return path


def _check_timeout(operation: str, seconds: float) -> None:
    if not 0 < seconds <= 300:
        raise BackendError(operation, "timeoutSeconds must be greater than 0 and at most 300")


@contextmanager
def _tool(operation: str, tool: Any) -> Iterator[Any]:
    if tool is None:
        raise BackendError(
            operation, "native archive tool unavailable; check for another open tool"
        )
    try:
        yield tool
    finally:
        try:
            if tool.IsRunning and tool.CanCancel:
                tool.Cancel()
        finally:
            if tool.Close() is False:
                raise BackendError(
                    operation, "could not close archive tool; check for partial output"
                )


def _run(operation: str, tool: Any, seconds: float, destination: Path) -> None:
    if tool.IsAsynchronous:
        status = enum_name(tool.RunAndWaitWithTimeout(float(seconds)))
    else:
        # 2025 R1.01 returns FailedToStart for timed waits on synchronous ZAR tools,
        # even when it wrote the file. Use the documented blocking call, never retry.
        status = "Completed" if tool.Run() else "FailedToStart"
    if status != "Completed" or tool.IsRunning or not tool.Succeeded:
        raise BackendError(
            operation,
            f"{status}: {tool.ErrorMessage or 'archive operation failed'}; "
            f"check for partial output at {destination}",
        )


def create(system: Any, file_path: str, compress: bool, seconds: float) -> dict[str, Any]:
    operation = "create_zar"
    _check_timeout(operation, seconds)
    path = _path(operation, file_path)
    if path.exists():
        raise BackendError(operation, "archive already exists; choose a new filePath")
    if system.IsProjectDirectory:
        raise BackendError(operation, "lens projects require .zprj rather than .zar")
    if system.NeedsSave or not Path(str(system.SystemFile)).is_file():
        raise BackendError(operation, "save the current lens before creating an archive")

    # The native writer has no overwrite switch. Publish only a completed archive.
    staged = path.with_name(f"{uuid4().hex}.zar")
    with _tool(operation, system.Tools.OpenCreateZAR()) as tool:
        tool.UseDataCompression = compress
        if not tool.SetArchiveFileName(str(staged)) or Path(tool.GetArchiveFileName()) != staged:
            raise BackendError(operation, "OpticStudio rejected the archive destination")
        _run(operation, tool, seconds, staged)
    if not staged.is_file() or staged.stat().st_size == 0:
        raise BackendError(operation, "OpticStudio did not produce a nonempty archive")
    size = staged.stat().st_size
    if os.name == "nt":
        staged.rename(path)  # Windows refuses to replace an existing destination.
    else:
        os.link(staged, path)
        staged.unlink()
    return {"archive_path": str(path), "size_bytes": size, "use_data_compression": compress}


def _configure_restore(tool: Any, archive: Path, folder: Path) -> int:
    operation = "restore_zar"
    status = enum_name(tool.SetFileName(str(archive)))
    if status != "Okay":
        raise BackendError(operation, f"cannot read archive: {status}")
    count = int(tool.NumberOfFilesInArchive)
    if not 1 <= count <= 10000:
        raise BackendError(operation, "expected 1 to 10000 archive entries")
    for index in range(count):
        name = tool.GetFileNameInArchive(index)
        if not name or not _safe_name(str(name)):
            raise BackendError(operation, f"unsafe archive member at index {index}")

    folder.mkdir(exist_ok=True)
    if any(folder.iterdir()):
        raise BackendError(operation, "outputFolder must be new or empty")
    if not tool.SetOutputFolder(str(folder)):
        raise BackendError(operation, "OpticStudio rejected outputFolder")
    # Without project extraction, dependencies can land in global Zemax folders.
    tool.ExtractAllFilesToProjectDirectory = True
    tool.SetFilesNoOverwrite()
    if not tool.ExtractAllFilesToProjectDirectory or Path(tool.GetOutputFolder()) != folder:
        raise BackendError(operation, "could not verify project-directory extraction")
    return count


def restore(
    application: Any,
    active: Any,
    system_type: Any,
    file_path: str,
    output_folder: str,
    seconds: float,
) -> dict[str, Any]:
    operation = "restore_zar"
    _check_timeout(operation, seconds)
    archive = _path(operation, file_path)
    folder = _path(operation, output_folder, folder=True)
    if not archive.is_file() or not archive.stat().st_size:
        raise BackendError(operation, "expected an existing nonempty .zar archive")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise BackendError(operation, "outputFolder must be new or empty")

    # Restore may load the lens into the calling system. Never borrow the active one.
    scratch = application.CreateNewSystem(system_type)
    if scratch is None or (active is not None and scratch.SystemID == active.SystemID):
        raise BackendError(operation, "a separate optical system is required for restore")
    try:
        with _tool(operation, scratch.Tools.OpenRestoreZAR()) as tool:
            count = _configure_restore(tool, archive, folder)
            _run(operation, tool, seconds, folder)
    finally:
        if scratch.Close(False) is False:
            raise BackendError(operation, "could not close temporary restore system")

    lenses = sorted(
        str(p)
        for p in folder.iterdir()
        if p.suffix.lower() in {".zos", ".zmx"}
        and p.is_file()
        and p.resolve().parent == folder
        and p.stat().st_size > 0
    )
    if not lenses:
        raise BackendError(operation, f"no restored lens found; check partial output at {folder}")
    return {
        "archive_path": str(archive),
        "output_folder": str(folder),
        "archive_file_count": count,
        "lens_paths": lenses,
        "project_directory": True,
    }
