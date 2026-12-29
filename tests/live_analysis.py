"""Quantitative checks for the 26 sequential analysis wrappers."""

from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

import pytest


def double_gauss(samples: Path) -> Path:
    """Prefer the historic ZOS, but 26 R1.04 also ships this fixture as ZMX."""
    src = samples / "Sequential" / "Objectives" / "Double Gauss 28 degree field.zos"
    return src if src.is_file() else src.with_suffix(".zmx")


async def load_double_gauss(call: Any, root: Path) -> None:
    info = await call("info")
    src = double_gauss(Path(info["samples_dir"]))
    dst = root / ("objective" + src.suffix)
    if not dst.exists():
        shutil.copyfile(src, dst)
    await call("open_file", filePath=str(dst))
    await call("set_ray_aiming", rayAiming="Real")
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    data = await call("get_system", includeSurfaces=False)
    assert len(data["fields"]) == len(data["wavelengths"]) == 3 and data["number_of_surfaces"] == 13


def curve_metrics(name: str, data: dict[str, Any]) -> dict[str, Any]:
    curves = data["series"]
    assert curves, name
    values = []
    for curve in curves:
        x = curve["x"]
        assert len(x) > 1 and len(set(x)) > 1 and all(map(math.isfinite, x)), name
        assert curve["y_columns"], name
        for column in curve["y_columns"]:
            assert len(column) == len(x) and all(map(math.isfinite, column)), name
            values.extend(column)
    assert min(values) < max(values), name
    if "mtf" in name or "encircled_energy" in name:
        assert min(values) >= -1e-6 and max(values) <= 1.00001, (name, min(values), max(values))
    if name in {"fft_mtf", "geometric_mtf"}:
        assert len(curves) == 3 and curves[0]["x"][-1] == pytest.approx(50)
        assert curves[0]["y_columns"][0][0] == pytest.approx(1, abs=1e-5)
    if name.endswith("_vs_field"):
        assert len(curves) == 1 and curves[0]["x"][-1] == pytest.approx(1)
    if name == "analysis_series":
        assert all(2 <= len(c["x"]) <= 8 and c["decimated"] for c in curves)
    if name.endswith("_fan"):
        assert len(curves) >= 3
    return {
        "series": len(curves),
        "points": len(curves[0]["x"]),
        "x_end": curves[0]["x"][-1],
        "minimum": min(values),
        "maximum": max(values),
    }


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    facts: dict[str, Any] = {}
    batch = await call("batch_ray_trace", rays=[[0, 0, 0, 0], [0, 0.5, 0, 0]], wavelength=2)
    ref = await call("ray_trace", hy=0.5, wavelength=2)
    assert batch["ray_count"] == len(batch["results"]) == 2
    assert all(
        r["success"] and not r["error_code"] and not r["vignette_code"] for r in batch["results"]
    )
    assert abs(batch["results"][0]["y"]) < 1e-6 and abs(ref["y"]) > 1
    assert batch["results"][1]["y"] == pytest.approx(ref["y"])
    facts["batch_ray_trace"] = {"successful_rays": 2, "reference_y": ref["y"]}
    series: dict[str, dict[str, Any]] = {
        "analysis_series": {"analysisType": "FftMtf", "maxPoints": 8},
        "run_analysis": {"analysisType": "FftMtf"},
        "chromatic_focal_shift": {},
        "diffraction_encircled_energy": {"sampling": 2},
        "geometric_encircled_energy": {"sampling": 2},
        "fft_mtf": {"frequency": 50, "sampling": 2},
        "geometric_mtf": {"maxFrequency": 50},
        "fft_mtf_vs_field": {"frequency1": 10, "sampling": 2},
        "geometric_mtf_vs_field": {"frequency1": 10},
        "field_curvature_distortion": {},
        "relative_illumination": {},
        "lateral_color": {},
        "longitudinal_aberration": {},
        "opd_fan": {},
        "pupil_aberration_fan": {},
        "ray_fan": {},
    }
    for name, args in series.items():
        facts[name] = curve_metrics(name, await call(name, **args))
    destination = root / "mtf.json"
    exported = await call(
        "export_analysis", analysisType="FftMtf", filePath=str(destination), format="json"
    )
    assert destination.stat().st_size == exported["size_bytes"] > 0
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["analysis_type"] == "FftMtf"
    facts["export_analysis"] = curve_metrics("export_analysis", payload)
    grids: dict[str, dict[str, Any]] = {
        "fft_psf": {"sampling": 1, "imageSampling": 1},
        "huygens_psf": {"pupilSampling": 1, "imageSampling": 1},
        "pop": {"startSurface": 1, "endSurface": 10, "samplingX": 32, "samplingY": 32},
        "geometric_image_analysis": {"raysX1000": 1, "showAs": "FalseColor"},
    }
    for name, args in grids.items():
        grid = (await call(name, **args))["grids"][0]
        ny, nx = grid["shape"]
        assert ny == len(grid["values"]) > 1 and all(len(row) == nx for row in grid["values"])
        if name != "geometric_image_analysis":
            assert [ny, nx] == [32, 32]
        values = [v for row in grid["values"] for v in row]
        assert all(map(math.isfinite, values)) and max(values) > 0 and min(values) >= -1e-8, name
        facts[name] = {
            "shape": [ny, nx],
            "peak": max(values),
            "positive_cells": sum(v > 0 for v in values),
        }
    text = (await call("cardinal_points", wavelength=2))["text"]
    match = re.search(r"Focal Length\s*:\s*([-+.\d]+)\s+([-+.\d]+)", text)
    assert match and 95 < float(match[2]) < 105 and "Principal Planes" in text
    facts["cardinal_points"] = {"image_focal_length": float(match[2])}
    text = (await call("seidel_coefficients", wavelength=2))["text"]
    assert "SPHA" in text and "COMA" in text
    match = re.search(r"^\s*1\s+([-+.\d]+)\s+([-+.\d]+)", text, re.M)
    assert match and math.isfinite(float(match[1])) and float(match[1]) != 0
    facts["seidel_coefficients"] = {"first_surface_spherical": float(match[1])}
    for name, args in [
        ("spot_diagram", {"field": 1, "wavelength": 1, "rings": 3}),
        ("spot_rms", {}),
    ]:
        spots = (await call(name, **args))["spots"]
        assert len(spots) == (1 if name == "spot_diagram" else 9)
        assert all(0 < r["rms_radius"] <= r["geometric_radius"] < math.inf for r in spots), spots
        facts[name] = {"rows": len(spots), "first_rms": spots[0]["rms_radius"]}
    return facts
