import math
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.folds import Scan


def test_scan_bounds() -> None:
    for angles in ([0], [0] * 12, [0, 0], [0, math.inf]):
        with pytest.raises(ValidationError):
            Scan.model_validate({"surfaceNumber": 2, "axis": "X", "scanAnglesDeg": angles})


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_fold_native(tmp_path: Path) -> None:
    b = RealZOSBackend()
    b.connect("standalone")
    try:
        assert b._application is not None and b._application.IsValidLicenseForAPI
        call = b.dispatch
        call("set_aperture", value=4.0)
        call("set_ray_aiming", ray_aiming="Real")
        call("set_surface", surface_number=1, thickness=10.0)
        for gap in (20.0, 5.0):
            call("add_surface", thickness=gap)
        source = tmp_path / "original.zos"
        b.save_file(str(source))
        before = source.read_bytes()
        for axis in ("X", "Y"):
            q = {"surfaceNumber": 2, "axis": axis}
            f = call("add_fold_mirror", request=q)
            assert abs(f["samples"][0]["beamAxis"][2]) < 1e-8
            path = tmp_path / f"{axis}.zos"
            scan = call(
                "add_scan_mirror",
                request={**q, "scanAnglesDeg": [-1.0, 0.0, 1.0], "filePath": str(path)},
            )
            assert path.is_file() and scan["reopened"]
            assert scan["samples"][2]["beamAxis"][2] == pytest.approx(math.sin(math.radians(2)))
        assert source.read_bytes() == before and b._require_system().LDE.NumberOfSurfaces == 5
        b.open_file(str(path))
        rows = call("scan_pupil_check", request={"scanSurface": 1, "pupilSurface": 5})["samples"]
        assert len(rows) == 3 and max(r["localWalkMm"] for r in rows) < 1e-6
        assert all(abs(r["signedLocalXRatio"]) == pytest.approx(1.0) for r in rows)
        assert b._require_system().MCE.CurrentConfiguration == 1
        print(rows)
    finally:
        b.disconnect(save=False)


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_directional_tolerance(tmp_path: Path) -> None:
    b = RealZOSBackend()
    b.connect("standalone")
    try:
        c = b.dispatch
        c("set_surface", surface_number=1, radius=40.0, thickness=5.0, material="N-BK7")
        c("add_surface", radius=-40.0, thickness=38.0)
        c("set_aperture", value=4.0)
        c("set_ray_aiming", ray_aiming="Real")
        c("tolerance_wizard")
        b.save_file(str(tmp_path / "new.zos"))
        for axis, comp in [("X", "ParaxialFocus"), ("Y", "None")]:
            crit = "RMSSpot" + axis
            r = c(
                "run_tolerancing",
                criterion=crit,
                compensation=comp,
                monte_carlo_runs=2,
                save_report=True,
            )
            assert r["succeeded"] and r["criterion"] == crit and r["compensation"] == comp
            report = Path(r["result_filename"]).read_text("utf16")
            assert f"RMS Spot {axis} in Millimeters" in report
            assert ("Paraxial Focus compensation only" in report) == (axis == "X")
            nominal = next(
                line for line in report.splitlines() if line.startswith("Nominal Criterion")
            )
            assert 0 < float(nominal.split(":")[1]) < 0.02
            assert "Number of traceable Monte Carlo files generated: 2" in report
    finally:
        b.disconnect(save=False)
