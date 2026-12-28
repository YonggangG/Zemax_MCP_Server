"""Original generated demonstrations. Requires an empty new output directory."""

from __future__ import annotations

import hashlib
import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any

from zemax_mcp.zos.real_backend import RealZOSBackend

BRIEF = {
    "format": "5.64 mm diameter image circle, infinity, F/d/C, 0/5/10 deg",
    "focus": "15.3 mm then radial quick focus",
    "table": [{"surface": 1, "halfWidthMm": 0.02}],
    "sampling": "uniform thickness; nominal demo only",
}
SPEC = {
    "requirements": [
        {"id": "efl", "metric": "efl", "unit": "mm", "min": 15.8, "max": 16.2},
        {
            "id": "contrast",
            "metric": "mtf",
            "method": "fft",
            "frequency": 60,
            "frequencyUnit": "cycles/mm",
            "fields": [1, 2, 3],
            "directions": ["S", "T"],
            "wavelength": "polychromatic",
            "min": 0.3,
        },
        {
            "id": "dist",
            "metric": "distortion",
            "transform": "absolute",
            "max": 2,
            "unit": "percent",
        },
        {"id": "length", "metric": "total_track", "unit": "mm", "max": 22},
        {"id": "speed", "metric": "working_fno", "max": 2.9, "min": 2.7},
    ]
}


def camera(b: RealZOSBackend, root: Path) -> list[Any]:
    c = b.dispatch
    c("set_aperture", value=16 / 2.8)
    c("set_fields", fields=[{"x": 0.0, "y": v} for v in [0.0, 5.0, 10.0]])
    c("set_wavelengths", preset="FdC_Visible")
    c("set_ray_aiming", ray_aiming="Real")
    c("set_surface", surface_number=1, radius=16.2, material="N-BK7", thickness=2.0)
    c("add_surface", radius=-16.2, thickness=15.3)
    rows = []
    for name in ("baseline", "candidate", "failed"):
        if name == "candidate":
            c("quick_focus")
        if name == "failed":
            c("set_surface", surface_number=1, radius=24.0)
        file = root / (name + ".zos")
        b.save_file(str(file))
        a = c("verify_spec", spec=SPEC)
        b.new_system(sequential=True)
        b.open_file(str(file))
        z = c("verify_spec", spec=SPEC)
        assert a["verdict"] == z["verdict"] and all(
            abs(u["actual"] - v["actual"]) < 1e-6
            for u, v in zip(a["requirements"], z["requirements"], strict=True)
        )
        rows.append(
            {
                "name": name,
                "verdict": z["verdict"],
                "values": [v["actual"] for v in z["requirements"]],
            }
        )
    assert rows[-1]["verdict"] == "FAIL"
    return rows


def nsc(b: RealZOSBackend, root: Path) -> list[Any]:
    b.new_system(sequential=False)
    c = b.dispatch
    c("nsc_set_object", object_number=1, object_type="SourcePoint")
    c("nsc_add_object", object_type="DetectorRectangle")
    c("nsc_add_object", object_type="DetectorRectangle")
    for j, params in [
        (1, {2: 2000, 3: 1.0, 6: 8.0}),
        (2, {1: 0.5, 2: 2.0, 3: 8, 4: 8}),
        (3, {1: 2.0, 2: 2.0, 3: 16, 4: 16}),
    ]:
        for k, value in params.items():
            c("nsc_set_object_parameter", object_number=j, parameter=k, value=value)
    c("nsc_set_object", object_number=3, z_position=10.0, material="ABSORB")
    rows = []
    for name, x in [("clear", 3.0), ("baffled", 0.95)]:
        c("nsc_set_object", object_number=2, x_position=x, z_position=5.0, material="ABSORB")
        file = root / (name + ".zos")
        b.save_file(str(file))
        b.new_system(sequential=False)
        b.open_file(str(file))
        ratios = []
        flux = []
        for i in range(3):
            pair = f"{name}{i}.ZRD"
            trace = c(
                "nsc_ray_trace",
                rays=2000,
                split=False,
                scatter=False,
                clear_detectors=True,
                ignore_errors=False,
                use_polarization=False,
                save_zrd=True,
                zrd_file=pair,
            )
            assert (
                trace["completed"]
                and trace["detectors_cleared"]
                and Path(trace["zrd_path"]) == root / pair
            )
            read = c("zrd_read", file_path=str(root / pair), max_rays=2001, max_segments=5000)
            assert not read["truncated"] and read["rays_scanned"] == 2000
            pixels = c(
                "nsc_detector_data", object_number=3, quantity="incoherentFlux", max_values=256
            )["values"]
            power = sum(pixels)
            blocked = c(
                "nsc_detector_data", object_number=2, quantity="incoherentFlux", max_values=64
            )["statistics"]["sum"]
            assert len(pixels) == 256 and power > 0 and abs(power + blocked - 1) < 1e-5
            roi = sum(
                v for j, v in enumerate(pixels) if (j % 16 - 7.5) ** 2 + (j // 16 - 7.5) ** 2 > 16
            )
            ratios.append(roi / power)
            flux.append(power)
        rows.append(
            {
                "name": name,
                "detectedW": statistics.mean(flux),
                "outerRatio": statistics.mean(ratios),
                "repeatSd": statistics.stdev(ratios),
            }
        )
    assert rows[0]["detectedW"] > rows[1]["detectedW"]
    return rows


def main(root: Path) -> None:
    if os.environ.get("ZEMAX_MCP_LIVE") != "1" or not __debug__:
        raise RuntimeError("requires live opt-in and checks enabled")
    root.mkdir()
    os.environ.update(ZEMAX_MCP_WORKSPACE=str(root), ZEMAX_MCP_HISTORY="1")
    b = RealZOSBackend()
    b.connect("standalone")
    assert b.ownership.name == "OWNED"
    try:
        assert b._application is not None and b._application.IsValidLicenseForAPI
        print("OpticStudio", b._application.OpticStudioVersion)
        a = camera(b, root)
        print(a)
        z = nsc(b, root)
        print(z)
    finally:
        b.disconnect(save=False)
    report = {
        "brief": BRIEF,
        "spec": SPEC,
        "camera": a,
        "nsc": z,
        "checksums": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.iterdir()
            if p.suffix.lower() in (".zos", ".zrd")
        },
    }
    (root / "results.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).absolute())
