"""Offline checks for isolated native exports and project exchange."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import exchange


@pytest.mark.parametrize(
    "name", ["bad.txt", "NUL.step", "a:stream.step", "../x.step", "sub/x.step"]
)
def test_destination_rejects_unsafe_paths(tmp_path: Path, name: str) -> None:
    with pytest.raises(BackendError):
        exchange._destination("export_cad", str(tmp_path / name), ".step")
    with pytest.raises(BackendError):
        exchange._destination("export_cad", "relative.step", ".step")


def test_no_parent_link_or_dangling_destination(tmp_path: Path) -> None:
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        # Creating symlinks can require elevated rights on Windows. Simulate
        # the junction marker without modifying OS permissions on those hosts.
        link.mkdir()
        with (
            patch.object(exchange, "_redirect", side_effect=lambda p: p == link),
            pytest.raises(BackendError, match="junctions"),
        ):
            exchange._destination("export_cad", str(link / "out.step"), ".step")
        return
    with pytest.raises(BackendError):
        exchange._destination("export_cad", str(link / "out.step"), ".step")
    broken = tmp_path / "broken.step"
    broken.symlink_to(tmp_path / "not-there")
    with pytest.raises(BackendError):
        exchange._destination("export_cad", str(broken), ".step")


@pytest.mark.parametrize("failure", ["missing", "empty", "extra", "race"])
def test_publish_is_no_replace_and_cleanup(tmp_path: Path, failure: str) -> None:
    out = tmp_path / "out.step"
    with (
        pytest.raises(FileExistsError if failure == "race" else BackendError),
        exchange._stage("export_cad", out) as path,
    ):
        if failure != "missing":
            path.write_bytes(b"" if failure == "empty" else b"native")
        if failure == "extra":
            (path.parent / "other").touch()
        if failure == "race":
            out.write_bytes(b"original")
    assert not path.parent.exists()
    if failure == "race":
        assert out.read_bytes() == b"original"
    else:
        assert not out.exists()


def test_native_timeout_cancels_and_closes() -> None:
    t = Mock(IsAsynchronous=True, IsRunning=True, CanCancel=True, Succeeded=True)
    t.RunAndWaitWithTimeout.return_value = "TimedOut"
    with pytest.raises(BackendError, match="TimedOut"), exchange._tool("export_layout", t):
        exchange._run("export_layout", t)
    t.Cancel.assert_called_once()
    t.Close.assert_called_once()
    t.Run.assert_not_called()


def test_synchronous_failure_closes_and_hides_private_paths() -> None:
    t = Mock(IsAsynchronous=False, IsRunning=False, Succeeded=False, ErrorMessage="private")
    t.Run.return_value = True
    with pytest.raises(BackendError) as err, exchange._tool("export_cad", t):
        exchange._run("export_cad", t)
    assert "private" not in str(err.value)
    t.Run.assert_called_once()
    t.Close.assert_called_once()
    t.RunAndWaitWithTimeout.assert_not_called()


def _ops(system: Mock, ownership: str = "owned") -> exchange.Exchange:
    api = Mock()
    api.Tools.General.CADFileType.STEP = "STEP"
    return exchange.Exchange(lambda: system, lambda: api, lambda: ownership)


def test_borrowed_and_nonsequential_rejected_before_native_access(tmp_path: Path) -> None:
    system = Mock(Mode="NonSequential")
    for ownership, message in [("borrowed", "owned"), ("none", "owned"), ("owned", "sequential")]:
        with pytest.raises(BackendError, match=message):
            _ops(system, ownership).export_layout(file_path=str(tmp_path / "out.png"))
    system.CopySystem.assert_not_called()


def test_layout_uses_copy_and_rejects_active_alias(tmp_path: Path) -> None:
    s = Mock(Mode="Sequential", SystemID=1)
    copy = s.CopySystem.return_value
    copy.SystemID = 2
    out = tmp_path / "section.png"

    def layout(clone: Any, path: Path) -> dict[str, Any]:
        assert clone is copy and not out.exists()
        path.write_bytes(b"png")
        return {"width": 800}

    with (
        patch.object(exchange, "context", return_value={}),
        patch.object(exchange, "_layout", side_effect=layout),
    ):
        result = _ops(s).export_layout(file_path=str(out))
    assert result["width"] == 800 and out.read_bytes() == b"png"
    copy.Close.assert_called_once_with(False)
    s.CopySystem.return_value = s
    with pytest.raises(BackendError, match="separate"):
        _ops(s).export_layout(file_path=str(tmp_path / "other.png"))
    s.Close.assert_not_called()


def test_step_solid_required_and_zero_rays(tmp_path: Path) -> None:
    s = Mock(Mode="Sequential", SystemID=1)
    s.LDE.NumberOfSurfaces = 4
    copy = s.CopySystem.return_value
    copy.SystemID = 2
    tool = copy.Tools.OpenExportCAD.return_value
    tool.IsAsynchronous = True
    tool.IsRunning = False
    tool.Succeeded = True
    tool.Configuration = 1
    out = tmp_path / "lens.step"

    def write(seconds: float) -> str:
        assert seconds == 60 and not out.exists()
        assert tool.NumberOfRays == 0 and not tool.ExportRayFootprint and not tool.ExportChiefRay
        assert tool.SurfacesAsSolids and (tool.FirstSurface, tool.LastSurface) == (1, 2)
        Path(tool.OutputFileName).write_bytes(
            b"ISO-10303-21;\n#1 = ADVANCED_FACE('f');\n#2=CLOSED_SHELL('s');\n"
            b"#3=MANIFOLD_SOLID_BREP('b');\nEND-ISO-10303-21;"
        )
        return "Completed"

    tool.RunAndWaitWithTimeout.side_effect = write
    with patch.object(exchange, "context", return_value={"configuration": 1}):
        result = _ops(s).export_cad(file_path=str(out), first_surface=1, last_surface=2)
    assert result["geometry_entities"]["CLOSED_SHELL"] == 1
    tool.Close.assert_called_once()
    copy.Close.assert_called_once_with(False)
    for content in [b"invalid", b"ISO-10303-21;\nEND-ISO-10303-21;"]:
        out.write_bytes(content)
        with pytest.raises(BackendError):
            exchange._step_metrics(out)


@pytest.mark.parametrize(("start", "end"), [(1, 1), (0, 1), (1, 3), (True, 2)])
def test_cad_checks_range_before_copy(tmp_path: Path, start: int, end: int) -> None:
    s = Mock(Mode="Sequential")
    s.LDE.NumberOfSurfaces = 4
    with pytest.raises(BackendError, match="two surfaces"):
        _ops(s).export_cad(
            file_path=str(tmp_path / "lens.step"), first_surface=start, last_surface=end
        )
    s.CopySystem.assert_not_called()


def _archive(s: Mock, path: Path) -> Mock:
    scratch = s.TheApplication.CreateNewSystem.return_value
    scratch.SystemID = 2
    t: Mock = scratch.Tools.OpenRestoreProject.return_value
    t.SetFileName.return_value = "Okay"
    t.ArchiveFile = str(path)
    t.GetOutputFolder.side_effect = lambda: t.SetOutputFolder.call_args.args[0]
    t.NumberOfFilesInArchive = 2
    t.NumberOfAdditionalFiles = 0
    t.SetAllFilesToProject.return_value = False
    t.UseProjectFile.return_value = True
    entries = [
        SimpleNamespace(Name=n, KnownFolder=k, Source="Project", RelativePath="")
        for n, k in [("lens.zos", "Project"), ("glass.AGF", "GlassCat")]
    ]
    t.GetFile.side_effect = entries.__getitem__
    t.GetFileNameInArchive.side_effect = lambda i: entries[i].Name
    t.IsAsynchronous = False
    t.IsRunning = False
    t.Succeeded = True
    return t


@pytest.mark.parametrize(
    "problem",
    ["root", "traversal", "nested", "additional", "folder", "redirect", "selection", "device"],
)
def test_restore_rejects_nonlocal_and_unverified_members(tmp_path: Path, problem: str) -> None:
    s = Mock(Mode="Sequential", SystemID=1)
    archive = tmp_path / "test.zprj"
    archive.write_bytes(b"project")
    t = _archive(s, archive)
    entry = t.GetFile(1)
    if problem == "root":
        entry.Source = "Root"
    if problem == "traversal":
        entry.Name = "../escape.agf"
    if problem == "device":
        entry.Name = "COM1.agf"
    if problem == "nested":
        entry.RelativePath = "subdir"
    if problem == "additional":
        t.NumberOfAdditionalFiles = 1
    if problem == "folder":
        entry.KnownFolder = "DllObjects"
    if problem == "redirect":
        t.GetOutputFolder.side_effect = lambda: str(tmp_path)
    if problem == "selection":
        t.UseProjectFile.return_value = False
    with pytest.raises(BackendError):
        _ops(s).restore_zprj(
            file_path=str(archive), output_folder=str(tmp_path / "restore"), trusted=True
        )
    t.Run.assert_not_called()
    t.Close.assert_called_once()
    s.TheApplication.CreateNewSystem.return_value.Close.assert_called_once_with(False)
    s.Close.assert_not_called()


def test_project_preflight_and_complete_inventory(tmp_path: Path) -> None:
    s = Mock(Mode="Sequential", SystemID=1, IsProjectDirectory=False, NeedsSave=False)
    archive = tmp_path / "trusted.zprj"
    with pytest.raises(BackendError, match="project"):
        _ops(s).create_zprj(file_path=str(archive))
    s.IsProjectDirectory = True
    s.NeedsSave = True
    with pytest.raises(BackendError, match="unmodified"):
        _ops(s).create_zprj(file_path=str(archive))
    s.Tools.OpenCreateProject.assert_not_called()
    archive.write_bytes(b"project")
    out = tmp_path / "restored"
    with pytest.raises(BackendError, match="trusted"):
        _ops(s).restore_zprj(file_path=str(archive), output_folder=str(out), trusted=False)
    s.TheApplication.CreateNewSystem.assert_not_called()
    t = _archive(s, archive)
    scratch = s.TheApplication.CreateNewSystem.return_value
    scratch.SystemFile = str(out / "lens.zos")
    scratch.IsProjectDirectory = True

    def run() -> bool:
        t.SetAllFilesToProject.assert_called_once()
        t.UseProjectFile.assert_called_once_with(1)
        t.SetFilesNoOverwrite.assert_called_once()
        (out / "lens.zos").write_bytes(b"lens")
        (out / "GLASSCAT").mkdir()
        (out / "GLASSCAT/glass.AGF").write_bytes(b"glass")
        (out / "GLASSCAT/glass.BGF").write_bytes(b"binary")
        return True

    t.Run.side_effect = run
    restored = _ops(s).restore_zprj(file_path=str(archive), output_folder=str(out), trusted=True)
    assert restored["archive_file_count"] == 2 and restored["restored_file_count"] == 3
    scratch.Close.assert_called_once_with(False)
    with pytest.raises(BackendError, match="inventory"):
        exchange._verify_tree(out, {Path("lens.zos")})


def test_create_reads_back_archive_before_publishing(tmp_path: Path) -> None:
    lens = tmp_path / "lens.zos"
    lens.write_bytes(b"lens")
    s = Mock(
        Mode="Sequential",
        IsProjectDirectory=True,
        SystemID=1,
        SystemFile=str(lens),
        NeedsSave=False,
    )
    archive = tmp_path / "saved.zprj"
    create = s.Tools.OpenCreateProject.return_value
    create.IsAsynchronous = False
    create.IsRunning = False
    create.Succeeded = True
    create.GetArchiveFileName.side_effect = lambda: create.SetArchiveFileName.call_args.args[0]

    def run() -> bool:
        assert create.UseDataCompression and not archive.exists()
        staged = Path(create.GetArchiveFileName())
        staged.write_bytes(b"archive")
        _archive(s, staged)
        return True

    create.Run.side_effect = run
    data = _ops(s).create_zprj(file_path=str(archive))
    assert data["archive_file_count"] == 2 and archive.read_bytes() == b"archive"
    s.TheApplication.CreateNewSystem.return_value.Tools.OpenRestoreProject.return_value.Run.assert_not_called()
    create.Close.assert_called_once()
    assert lens.read_bytes() == b"lens"
