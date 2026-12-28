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
def test_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Path(zemax_mcp.__file__).resolve().parent == Path("src/zemax_mcp").resolve()
    with TemporaryDirectory(prefix="candidates-") as folder:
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
            call("set_surface_solve", surface_number=1, property="radius", solve_type="Variable")
            call("add_operand", operand_type="EFFL", target=44.0, weight=1.0, int2=1)
            spec = {
                "configurations": [1],
                "requirements": [
                    {"id": "f", "metric": "efl", "unit": "mm", "min": 38.0, "max": 46.0}
                ],
            }
            start = call("optimization_trial", action="start", spec=spec, budget={"maxCycles": 1})
            out = call("optimization_trial", action="step", run_id=start["runId"])
            assert out["cycles"] == 1 and out["termination"] == "cycle budget"
            trial = out["history"][1]
            assert trial["finalMerit"] < trial["initialMerit"]
            result = call(
                "compare_designs",
                baseline_id=start["lastRecoverableId"],
                candidate_ids=[out["lastRecoverableId"]],
                spec=spec,
            )
            print(
                "merit",
                trial["initialMerit"],
                trial["finalMerit"],
                "EFL",
                [(x["samples"], x["reason"]) for x in result["designs"]],
            )
            assert result["bestId"] == out["bestId"] == start["lastRecoverableId"]
            assert trial["auditRegressions"] or trial["lostCoverage"]
            print("regressions", trial["auditRegressions"], trial["lostCoverage"])
            assert (
                call("get_first_order_data")["efl"] == pytest.approx(efl)
                and source.read_bytes() == data
                and s.NeedsSave
            )
        finally:
            b.disconnect(save=False)
    assert not Path(folder).exists()
