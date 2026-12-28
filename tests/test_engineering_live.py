"""Opt-in disposable checkpoint round trip. No interactive connection."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest

import zemax_mcp
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.real_backend import RealZOSBackend


@pytest.mark.live_zemax
@pytest.mark.skipif(
    os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires authorized standalone license"
)
def test_studies(monkeypatch: pytest.MonkeyPatch) -> None:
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
            call("set_fields", fields=[dict(x=0.0, y=0.0), dict(x=0.0, y=5.0)])
            call("set_wavelengths", preset="FdC_Visible")
            before = b._snapshots.binding(s)
            spec = {
                "requirements": [{"metric": "efl", "id": "f", "unit": "mm", "min": 38, "max": 42}]
            }
            out = call(
                "glass_trial",
                request={"spec": spec, "surface": 1, "candidates": ["N-BK7", "N-F2", "NOT_REAL"]},
            )
            rows = out["trials"]
            print([(r["material"], r["status"]) for r in rows])
            assert rows[-1]["status"] == "REJECTED"
            a, noop, sub = [r["result"] for r in rows[:3]]
            for key in ["axialColorMm", "lateralColorMm"]:
                assert (
                    a[key] == pytest.approx(noop[key], abs=1e-8) and abs(a[key] - sub[key]) > 1e-6
                )
            assert a["quality"] == noop["quality"]
            assert b._snapshots.binding(s) == before
            print("axial", a["axialColorMm"], sub["axialColorMm"])
            report = call(
                "thermal_study",
                request={
                    "spec": spec,
                    "temperaturesC": [20, 40],
                    "housingPpmPerK": 23.0,
                    "detector": "housing",
                    "travelLimitMm": 0.5,
                },
            )
            assert report["complete"]
            ref, hot = report["rows"]

            def get(row: dict[str, Any]) -> float:
                return float(row["fixed"]["requirements"][0]["actual"])

            assert all(v["value"] is not None for v in a["quality"])
            print("thermal", get(ref), get(hot), hot["travelMm"])
            assert (
                get(ref) == pytest.approx(call("get_first_order_data")["efl"])
                and abs(get(hot) - get(ref)) > 1e-6
            )
            assert b._snapshots.binding(s) == before and source.read_bytes() == data
        finally:
            b.disconnect(save=False)
