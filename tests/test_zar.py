from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.registry import get_tool_spec
from zemax_mcp.tools.wrappers import dispatch_tool
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems import zar


@pytest.fixture
def tool() -> Mock:
    native = Mock(IsRunning=False, Succeeded=True, ErrorMessage="", NumberOfFilesInArchive=2)
    native.IsAsynchronous = True
    native.RunAndWaitWithTimeout.return_value = "Completed"
    native.SetFileName.return_value = "Okay"
    native.GetFileNameInArchive.side_effect = ["source.zos", "source.zda"]
    native.GetArchiveFileName.side_effect = lambda: native.SetArchiveFileName.call_args.args[0]
    native.GetOutputFolder.side_effect = lambda: native.SetOutputFolder.call_args.args[0]
    return native


def _system(root: Path, tool: Mock) -> Any:
    lens = root / "source.zos"
    lens.write_bytes(b"lens")
    return SimpleNamespace(
        SystemID=1,
        SystemFile=str(lens),
        IsProjectDirectory=False,
        NeedsSave=False,
        Tools=SimpleNamespace(OpenCreateZAR=lambda: tool),
    )


def _application(tool: Mock) -> Mock:
    app = Mock()
    scratch = app.CreateNewSystem.return_value
    scratch.SystemID = 2
    scratch.Tools.OpenRestoreZAR.return_value = tool
    return app


def test_contract_and_dispatch() -> None:
    cases: list[tuple[str, list[str], dict[str, Any], dict[str, Any]]] = [
        (
            "create_zar",
            ["filePath"],
            {"useDataCompression": False},
            {"use_data_compression": False},
        ),
        (
            "restore_zar",
            ["filePath", "outputFolder"],
            {"outputFolder": "out"},
            {"output_folder": "out"},
        ),
    ]
    for op, required, args, expected in cases:
        spec = get_tool_spec("zemax_" + op)
        assert spec.input_schema["required"] == required
        assert spec.capability_status == "production"
        session = Mock()
        asyncio.run(
            dispatch_tool(session, spec, {"filePath": "a.zar", "timeoutSeconds": 15, **args})
        )
        session.dispatch.assert_called_once_with(
            op, file_path="a.zar", timeout_seconds=15, **expected
        )


def test_create_and_restore(tmp_path: Path, tool: Mock) -> None:
    system = _system(tmp_path, tool)
    path = tmp_path / "archive.ZAR"
    out = tmp_path / "new project"

    def write_archive(seconds: float) -> str:
        assert seconds == 35 and tool.UseDataCompression is False
        Path(tool.GetArchiveFileName()).write_bytes(b"archive")
        return "Completed"

    tool.RunAndWaitWithTimeout.side_effect = write_archive
    result = zar.create(system, str(path), False, 35)
    assert result["size_bytes"] == 7 and path.read_bytes() == b"archive"
    tool.Close.assert_called_once()
    with pytest.raises(BackendError, match="already exists"):
        zar.create(system, str(path), True, 35)
    assert path.read_bytes() == b"archive"

    def extract(seconds: float) -> str:
        assert seconds == 60 and tool.ExtractAllFilesToProjectDirectory is True
        tool.SetFilesNoOverwrite.assert_called_once()
        (out / "source.zos").write_bytes(b"restored")
        return "Completed"

    tool.RunAndWaitWithTimeout.side_effect = extract
    app = _application(tool)
    restored = zar.restore(app, system, 0, str(path), str(out), 60)
    assert restored["lens_paths"] == [str(out / "source.zos")]
    assert restored["archive_file_count"] == 2
    assert [call.args[0] for call in tool.GetFileNameInArchive.call_args_list] == [0, 1]
    assert Path(system.SystemFile).read_bytes() == b"lens"
    assert tool.Close.call_count == 2
    app.CreateNewSystem.return_value.Close.assert_called_once_with(False)
    with pytest.raises(BackendError, match="empty"):
        zar.restore(app, system, 0, str(path), str(out), 60)
    app.CreateNewSystem.assert_called_once()


@pytest.mark.parametrize("seconds", [0, -1, 301, float("nan"), float("inf")])
def test_timeout_preflight(tmp_path: Path, seconds: float) -> None:
    with pytest.raises(BackendError, match="timeoutSeconds"):
        zar.create(None, str(tmp_path / "test.zar"), True, seconds)


def test_synchronous_run_does_not_retry_on_failure(tmp_path: Path, tool: Mock) -> None:
    tool.IsAsynchronous = False
    tool.Run.return_value = False
    with pytest.raises(BackendError, match="FailedToStart"):
        zar.create(_system(tmp_path, tool), str(tmp_path / "out.zar"), True, 60)
    tool.Run.assert_called_once()
    tool.RunAndWaitWithTimeout.assert_not_called()
    tool.Close.assert_called_once()


def test_create_preconditions(tmp_path: Path, tool: Mock) -> None:
    system = _system(tmp_path, tool)
    for bad in ["relative.zar", str(tmp_path / "x.zip"), str(tmp_path / "missing" / "x.zar")]:
        with pytest.raises(BackendError):
            zar.create(system, bad, True, 60)
    path = str(tmp_path / "test.zar")
    system.NeedsSave = True
    with pytest.raises(BackendError, match="save"):
        zar.create(system, path, True, 60)
    system.IsProjectDirectory = True
    with pytest.raises(BackendError, match="zprj"):
        zar.create(system, path, True, 60)
    tool.RunAndWaitWithTimeout.assert_not_called()


@pytest.mark.parametrize("failure", ["setup", "timeout", "native", "empty"])
def test_create_failure_closes_tool(tmp_path: Path, tool: Mock, failure: str) -> None:
    if failure == "setup":
        tool.SetArchiveFileName.return_value = False
    elif failure == "timeout":
        tool.RunAndWaitWithTimeout.return_value = "TimedOut"
        tool.IsRunning = tool.CanCancel = True
    elif failure == "native":
        tool.Succeeded = False
        tool.ErrorMessage = "failure"
    path = tmp_path / "test.zar"
    with pytest.raises(BackendError):
        zar.create(_system(tmp_path, tool), str(path), True, 60)
    assert not path.exists()
    if failure == "timeout":
        tool.Cancel.assert_called_once()
    tool.Close.assert_called_once()


@pytest.mark.parametrize("failure", ["invalid", "path", "redirect", "count", "no lens", "start"])
def test_restore_failure_cleanup(tmp_path: Path, tool: Mock, failure: str) -> None:
    archive = tmp_path / "lens.zar"
    archive.write_bytes(b"archive")
    app = _application(tool)
    if failure == "invalid":
        tool.SetFileName.return_value = "InvalidVersion"
    elif failure == "path":
        tool.GetFileNameInArchive.side_effect = [r"..\escape.dll"]
    elif failure == "redirect":
        tool.GetOutputFolder.side_effect = lambda: str(tmp_path)
    elif failure == "count":
        tool.NumberOfFilesInArchive = 10001
    elif failure == "start":
        tool.RunAndWaitWithTimeout.return_value = "FailedToStart"
    with pytest.raises(BackendError):
        zar.restore(app, None, 0, str(archive), str(tmp_path / "out"), 60)
    if failure not in {"no lens", "start"}:
        tool.RunAndWaitWithTimeout.assert_not_called()
    tool.Close.assert_called_once()
    app.CreateNewSystem.return_value.Close.assert_called_once_with(False)


def test_restore_never_uses_active_lens(tmp_path: Path, tool: Mock) -> None:
    archive = tmp_path / "lens.zar"
    archive.write_bytes(b"archive")
    backend = RealZOSBackend()
    backend._ownership = ApplicationOwnership.BORROWED
    with pytest.raises(BackendError, match="standalone"):
        backend.dispatch("restore_zar", file_path=str(archive), output_folder=str(tmp_path / "out"))
    app = _application(tool)
    active = app.CreateNewSystem.return_value
    with pytest.raises(BackendError, match="separate"):
        zar.restore(app, active, 0, str(archive), str(tmp_path / "out"), 60)
    active.Close.assert_not_called()
    active.Tools.OpenRestoreZAR.assert_not_called()
