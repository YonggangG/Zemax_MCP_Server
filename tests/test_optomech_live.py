"""Opt-in owned singlet only. Run serially with ZEMAX_MCP_LIVE=1."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.review import identity


def _step_rims(path: Path, radius: float, edge: float) -> None:
    # Compare the circular trim edges, not the untrimmed sphere/control-point bounds.
    text = re.sub(r"\s+", "", path.read_text("latin1").upper())
    assert "SI_UNIT(.MILLI.,.METRE.)" in text
    points = {
        key: tuple(map(float, coords.split(",")))
        for key, coords in re.findall(r"#(\d+)=CARTESIAN_POINT\('[^']*',\(([^()]+)\)\);", text)
    }
    axes = dict(re.findall(r"#(\d+)=AXIS2_PLACEMENT_3D\('[^']*',#(\d+),", text))
    centers = [
        points[axes[axis]]
        for axis, r in re.findall(r"CIRCLE\('[^']*',#(\d+),([^()]+)\);", text)
        if math.isclose(float(r), radius, abs_tol=1e-5)
    ]
    assert len(centers) >= 2
    assert max(math.dist(a, b) for a in centers for b in centers) == pytest.approx(edge, abs=1e-5)


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_owned_optomech() -> None:
    with TemporaryDirectory(prefix="optomech-") as root:
        p = Path(root) / "singlet.zos"
        b = RealZOSBackend()
        b.connect("standalone")
        assert b._ownership.name == "OWNED"
        try:
            b.new_system(sequential=True)
            b.dispatch("set_aperture", aperture_type="EPD", value=8.0)
            b.dispatch(
                "set_surface",
                surface_number=1,
                radius=50.0,
                thickness=4.0,
                material="N-BK7",
                semi_diameter=5.0,
                is_stop=True,
            )
            b.dispatch("add_surface", radius=-50.0, thickness=48.0)
            b.dispatch("set_surface", surface_number=2, semi_diameter=5.0)
            b.dispatch("set_ray_aiming", ray_aiming="Real")
            b.dispatch("set_surface_coating", surface_number=1, coating="AR")
            b.save_file(str(p))
            s = b._system
            assert s is not None
            before = identity(s)
            digest = hashlib.sha256(p.read_bytes()).digest()
            env = b.dispatch("optical_envelope")
            assert env["geometricPathMm"] == pytest.approx(4)
            assert env["opticalPathMm"] == pytest.approx(4 * 1.5168, abs=0.01)
            assert env["boundsMm"]["max"][0] == pytest.approx(5)
            edge = b.dispatch("optomech_spacing")["elements"][0]["edgeMm"]
            assert edge == pytest.approx(4 - 2 * (50 - math.sqrt(2475)))
            step = Path(root) / "lens.step"
            b.dispatch("export_cad", file_path=str(step), first_surface=1, last_surface=2)
            _step_rims(step, 5.0, edge)
            for ext in ("json", "csv"):
                path = Path(root) / f"lens.{ext}"
                b.dispatch("export_cad_prescription", request={"filePath": str(path)})
                assert path.stat().st_size
                if ext == "json":
                    assert json.loads(path.read_text("utf8"))["rows"][0]["material"] == "N-BK7"
            screen = b.dispatch("reflection_screen", request={"anglesDeg": [0.0, 30.0]})
            assert screen["samples"][2]["S"] == pytest.approx(0.042, abs=0.001)
            assert screen["samples"][1]["method"] == "nativeCoating"
            point = s.LDE.GetSurfaceAt(1).GetCoatingPerformanceData()
            point.GetCoatingPerformance(
                30.0, screen["wavelengthUm"], b._api().Editors.DirectionOfRayTravel.inward
            )
            assert screen["samples"][1]["P"] == pytest.approx(point.Reflection.P)
            with pytest.raises(BackendError):
                b.dispatch(
                    "optomech_spacing", request={"mounts": [{"frontSurface": 1, "odMm": 1.0}]}
                )
            assert identity(s) == before and s.MCE.CurrentConfiguration == before.configuration
            assert hashlib.sha256(p.read_bytes()).digest() == digest
        finally:
            b.disconnect(save=False)
