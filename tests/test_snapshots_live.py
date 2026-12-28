"""Opt-in disposable checkpoint round trip. No interactive connection."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

import zemax_mcp
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.real_backend import RealZOSBackend


@pytest.mark.live_zemax
@pytest.mark.skipif(
    os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires authorized standalone license"
)
def test_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Path(zemax_mcp.__file__).resolve().parent == Path("src/zemax_mcp").resolve()
    with TemporaryDirectory(prefix="checkpoint-") as folder:
        monkeypatch.setenv("ZEMAX_MCP_WORKSPACE", folder)
        b = RealZOSBackend()
        b.connect("standalone")
        assert b.ownership == ApplicationOwnership.OWNED
        try:
            assert b._application is not None and b._application.IsValidLicenseForAPI
            s = b._require_system()
            source = Path(folder) / "original.zos"
            call = b.dispatch
            call("set_surface", surface_number=1, radius=40.0, thickness=5.0, material="N-BK7")
            call("add_surface", radius=-40.0, thickness=38.0)
            call("set_aperture", value=5.0)
            call("set_ray_aiming", ray_aiming="Real")
            b.save_file(str(source))
            data = source.read_bytes()
            call("set_surface", surface_number=1, radius=42.0)
            efl = call("get_first_order_data")["efl"]
            assert s.NeedsSave
            a = call("snapshot", label="unsaved A")["snapshotId"]
            assert (
                s.NeedsSave
                and Path(s.SystemFile) == source
                and s.LDE.GetSurfaceAt(1).Radius == pytest.approx(42.0)
            )
            call("set_surface", surface_number=1, radius=50.0)
            assert call("diff", left_id=a)["count"] > 0
            preview = call("restore", snapshot_id=a)
            assert preview["preview"] and s.LDE.GetSurfaceAt(1).Radius == pytest.approx(50.0)
            out = call("restore", snapshot_id=a, confirmation=preview["confirmation"], apply=True)
            assert out["verified"] and call("diff", left_id=a)["count"] == 0
            assert call("get_first_order_data")["efl"] == pytest.approx(efl) and s.LDE.GetSurfaceAt(
                1
            ).Radius == pytest.approx(42.0)
            assert Path(s.SystemFile) != source and source.read_bytes() == data
            assert call("diff", left_id=out["recoveryId"])["count"] > 0
            call("add_operand", operand_type="EFFL", target=50.0, weight=1.0, int2=1)
            count = s.MFE.NumberOfOperands
            guarded = call("remove_operand", row=count, auto_snapshot=True)
            key = guarded["snapshotId"]
            assert s.MFE.NumberOfOperands == count - 1
            assert any(
                v["path"].startswith("/merit") for v in call("diff", left_id=key)["differences"]
            )
            token = call("snapshot_cleanup", snapshot_id=key)["confirmation"]
            call("snapshot_cleanup", snapshot_id=key, apply=True, confirmation=token)
            assert key not in call("snapshot_cleanup")["ids"] and source.read_bytes() == data
            print("restored EFL", efl, "MFE count before removal", count)
            b.new_system(sequential=False)
            call("nsc_add_object", object_type="SourcePoint")
            nsc = call("snapshot")["snapshotId"]
            assert call("diff", left_id=nsc)["count"] == 0
            call("nsc_add_object", object_type="DetectorRectangle")
            assert call("diff", left_id=nsc)["count"] > 0
        finally:
            b.disconnect(save=False)
    assert not Path(folder).exists()
