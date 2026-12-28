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
def test_yield(monkeypatch: pytest.MonkeyPatch) -> None:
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

            assert s.NeedsSave
            before = b._snapshots.binding(s)
            spec = {"requirements": [{"metric": "efl", "id": "f", "min": 40.34, "max": 40.36}]}
            request = {
                "spec": spec,
                "temperatureC": 20,
                "seed": 47,
                "runs": 4,
                "minimumYield": 0.5,
                "table": [{"surface": 1, "halfWidthMm": 0.25}],
            }
            result = call("yield_study", request={**request, "travelLimitMm": 0.001})
            print(result["summary"], result["saturated"])
            assert (
                result["summary"]["valid"] == 4
                and result["saturated"] == 4
                and len(result["rules"][0]["sensitivity"]) == 2
            )
            assert b._snapshots.binding(s) == before
            a = call("snapshot")["snapshotId"]
            call("set_surface", surface_number=1, radius=42.001)
            candidate = call("snapshot")["snapshotId"]
            state = b._snapshots.binding(s)
            result = call(
                "compare_yield",
                request={
                    "baselineId": a,
                    "candidateId": candidate,
                    "study": {**request, "runs": 2},
                    "minimumDelta": 0.0,
                    "validationSeed": 54,
                },
            )
            print([v["paired"] for v in result["rounds"]])
            assert not result["recommend"] and all(
                v["candidate"]["valid"] == 2 and v["baseline"]["valid"] == 2
                for v in result["rounds"]
            )
            assert b._snapshots.binding(s) == state and source.read_bytes() == data
        finally:
            b.disconnect(save=False)
