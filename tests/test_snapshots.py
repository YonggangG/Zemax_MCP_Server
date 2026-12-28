"""Fault injection uses synthetic numbers only, no OpticStudio or DLLs."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems import snapshots as snap


class Lens:
    Mode = "Sequential"
    SystemID = 1
    NeedsSave = True
    SystemFile = "original.zos"
    failures = 0
    closed = False

    def __init__(self, value: float = 10) -> None:
        self.value = value
        self.MCE = self
        self.config = 2

    def SetCurrentConfiguration(self, n: int) -> None:
        self.config = n

    def CopySystem(self) -> Lens:
        copy = Lens(self.value)
        copy.SystemID = 2
        copy.config = self.config
        return copy

    def Close(self, save: bool) -> bool:
        self.closed = True
        return True

    def SaveAs(self, path: str) -> bool:
        assert self.SystemID != 1
        self.SystemFile = path
        Path(path).write_text(json.dumps(self.value))
        return True

    def LoadFile(self, path: str, save: bool) -> bool:
        self.SystemFile = path
        self.value = json.loads(Path(path).read_text())
        self.config = 1
        if self.failures:
            self.failures -= 1
            self.value = 0
            return False
        return True


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[RealZOSBackend, Lens]:
    monkeypatch.setenv("ZEMAX_MCP_WORKSPACE", str(tmp_path))
    b = RealZOSBackend()
    s = Lens()
    b._application = SimpleNamespace(OpticStudioVersion="test")
    b._system = s
    b._ownership = ApplicationOwnership.OWNED
    monkeypatch.setattr(
        snap,
        "state",
        lambda obj, api: {
            "mode": obj.Mode,
            "configuration": obj.config,
            "surfaces": [{"radius": obj.value}],
        },
    )
    return b, s


def test_cycle(setup: tuple[RealZOSBackend, Lens]) -> None:
    b, s = setup
    call = b.dispatch
    a = call("snapshot", label="A")["snapshotId"]
    s.value = 12
    key = call("snapshot", parent_id=a)["snapshotId"]
    assert s.SystemFile == "original.zos" and s.NeedsSave
    assert call("diff", left_id=a, right_id=key)["count"] == 1
    token = call("restore", snapshot_id=a)["confirmation"]
    assert s.value == 12
    result = call("restore", snapshot_id=a, apply=True, confirmation=token)
    assert result["verified"] and s.value == 10 and s.config == 2
    assert call("diff", left_id=key, right_id=result["recoveryId"])["count"] == 0
    assert Path(s.SystemFile).name == "working.zos" and call("diff", left_id=a)["count"] == 0
    with pytest.raises(BackendError):
        call("restore", snapshot_id=a, apply=True, confirmation=token)
    token = call("snapshot_cleanup", snapshot_id=key)["confirmation"]
    assert key in b._snapshots.store.ids()
    call("snapshot_cleanup", snapshot_id=key, apply=True, confirmation=token)
    assert key not in call("snapshot_cleanup")["ids"]


@pytest.mark.parametrize("failures", [1, 2])
def test_recovery(setup: tuple[RealZOSBackend, Lens], failures: int) -> None:
    b, s = setup
    key = b.snapshot()["snapshotId"]
    s.value = 14
    s.failures = failures
    token = b.restore(snapshot_id=key)["confirmation"]
    with pytest.raises(BackendError, match="locked" if failures == 2 else "recovered"):
        b.dispatch("restore", snapshot_id=key, apply=True, confirmation=token)
    if failures == 2:
        with pytest.raises(BackendError, match="recovery failed"):
            b.dispatch("optimize")
        with pytest.raises(BackendError, match="without saving"):
            b.disconnect(save=True)
    else:
        assert s.value == 14 and s.config == 2


def test_stale_and_corrupt(setup: tuple[RealZOSBackend, Lens]) -> None:
    b, s = setup
    key = b.snapshot()["snapshotId"]
    token = b.restore(snapshot_id=key)["confirmation"]
    s.value = 20
    with pytest.raises(BackendError, match="stale"):
        b.restore(snapshot_id=key, apply=True, confirmation=token)
    b._snapshots.store.path(key).write_bytes(b"corrupt")
    with pytest.raises(BackendError, match="corrupt"):
        b.restore(snapshot_id=key)
    assert s.value == 20
    for unsafe in ["../outside", "A" * 64, "C:/foo", "a" * 65, ""]:
        with pytest.raises(BackendError):
            b.diff(left_id=unsafe)


def test_guards(setup: tuple[RealZOSBackend, Lens], monkeypatch: pytest.MonkeyPatch) -> None:
    b, s = setup

    def mutate() -> dict[str, bool]:
        s.value += 1
        return {"changed": True}

    b._operations["optimize"] = mutate
    assert "snapshotId" not in b.dispatch("optimize")
    assert "snapshotId" in b.dispatch("optimize", auto_snapshot=True)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=0))
    with pytest.raises(BackendError, match="insufficient"):
        b.dispatch("optimize", auto_snapshot=True)
    assert s.value == 12
    b._ownership = ApplicationOwnership.BORROWED
    with pytest.raises(BackendError, match="owned"):
        b.snapshot()


def test_redirect(setup: tuple[RealZOSBackend, Lens], monkeypatch: pytest.MonkeyPatch) -> None:
    b, _ = setup
    monkeypatch.setattr(snap, "_redirect", lambda p: p.name == ".zemax-snapshots")
    with pytest.raises(BackendError, match="redirected"):
        b.snapshot()


def test_compare() -> None:
    assert snap.compare([1.0], [1.00000000001])["count"] == 0
    assert snap.compare([1.0], [1.00000000001], 0, 0)["count"] == 1
    assert snap.compare([1.0], [])["ambiguous"]
    with pytest.raises(BackendError):
        snap.compare([], [], float("nan"))


def test_native_tde_sentinels() -> None:
    table = snap.tolerance_state(
        {"operands": [{"minimum": float("nan"), "maximum": 0.0, "nominal": float("inf")}]}
    )
    assert json.loads(json.dumps(table, allow_nan=False))["operands"][0] == {
        "minimum": "nan",
        "maximum": 0.0,
        "nominal": "inf",
    }
