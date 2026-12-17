"""Batch 5 imaging: compare each mode against independent optical data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    # Fixed-focus reference analyses open windows directly and mark a clean lens dirty.
    references = {
        "fft": await call("fft_mtf", wavelength=2, frequency=50, sampling=2),
        "huygens": await call(
            "huygens_mtf",
            wavelength=2,
            maximumFrequency=50,
            field=2,
            pupilSampling=3,
            imageSampling=3,
        ),
        "geometric": await call("geometric_mtf", wavelength=2, maxFrequency=50),
    }
    await call("save_file", filePath=str(root / "saved.zos"))
    prescription = await call("get_system")
    before = await call("get_first_order_data")
    assert not before["needs_save"]
    facts: dict[str, Any] = {}
    mtf = {}
    for method, fixed in references.items():
        series = fixed["series"][0 if method == "huygens" else 1]
        assert series["x"][-1] == pytest.approx(50)
        target = [col[-1] for col in series["y_columns"]]
        data = await call(
            "through_focus_mtf",
            method=method,
            frequency=50,
            deltaFocus=0.05,
            numberOfSteps=11,
            field=2,
            wavelength=2,
            sampling=2 if method == "fft" else 3,
        )
        assert data["settings"]["NumberOfSteps"] == 11 and data["settings"]["Frequency"] == 50
        zero = []
        for key in ("Tangential", "Sagittal"):
            curve = data["curves"][key]
            values = curve["modulation"]
            assert min(values) < max(values) and 0 < max(values) <= 1.001
            assert curve["peak_focus"] == data["focus"][values.index(max(values))]
            assert curve["boundary_peak"] == (values.index(max(values)) in (0, len(values) - 1))
            zero.append(float(np.interp(0.0, data["focus"], values)))
        assert zero == pytest.approx(target, abs=0.015), (method, zero, target)
        mtf[method] = {
            "point_count": data["point_count"],
            "zero_shift": zero,
            "fixed_focus": target,
            "planes": 11,
            "frequency": 50,
        }
    second = await call("through_focus_mtf", frequency=25, deltaFocus=0.025, numberOfSteps=7)
    assert second["focus"][0] == pytest.approx(-0.025) and second["focus"][-1] == pytest.approx(
        0.025
    )
    facts["through_focus_mtf"] = mtf
    maps = []
    for sampling, tilt in [(1, False), (2, True), (3, False)]:
        n = 32 << (sampling - 1)
        data = await call(
            "wavefront_map",
            field=2,
            wavelength=1 if tilt else 2,
            sampling=sampling,
            removeTilt=tilt,
            referenceToPrimary=tilt,
        )
        assert data["shape"] == [n, n] and len(data["x"]) == len(data["y"]) == n
        assert (
            data["settings"]["RemoveTilt"] == tilt
            and data["settings"]["ReferenceToPrimary"] == tilt
        )
        assert 0 < data["valid_samples"] == data["listing_matches"] < n * n
        assert data["valid_mask"][n // 2][n // 2] and not data["valid_mask"][0][0]
        grid = np.array(data["values"], dtype=float)
        np.testing.assert_array_equal(np.isfinite(grid), data["valid_mask"])
        assert np.nanmax(grid) > np.nanmin(grid)
        maps.append(
            {
                "size": n,
                "tilt_removed": tilt,
                "matches": data["listing_matches"],
                "peak_to_valley_waves": float(np.nanmax(grid) - np.nanmin(grid)),
            }
        )
    facts["wavefront_map"] = {"maps": maps}
    grids = []
    for index, grid_method, aspect in [(5, 0, 1.0), (3, 1, 1.5)]:
        data = await call(
            "grid_distortion",
            fieldWidth=14,
            gridNumber=index,
            aspect=aspect,
            method=grid_method,
            wavelength=2,
        )
        assert data["shape"] == [2 * index + 3] * 2
        points = data["points"]
        errors = []
        for p in [
            points[len(points) // 2],
            points[-1],
            points[0],
            points[len(points) - (index + 2)],
        ]:
            x, y = p["field"]
            ray = await call("ray_trace", hx=x / 14, hy=y / 14, wavelength=2)
            assert ray["success"] and not ray["error_code"] and not ray["vignette_code"]
            errors.append(max(abs(ray["x"] - p["real"][0]), abs(ray["y"] - p["real"][1])))
        assert max(errors) < 0.0002, errors
        assert (
            points[-1]["real"] != points[-1]["predicted"]
            and abs(points[-1]["distortion_percent"]) > 0
        )
        grids.append(
            {
                "method": grid_method,
                "points": len(points),
                "corner_percent": points[-1]["distortion_percent"],
                "max_error_mm": max(errors),
            }
        )
    facts["grid_distortion"] = {"grids": grids}
    for name, args in [
        ("through_focus_mtf", {"frequency": 10, "numberOfSteps": 4}),
        ("wavefront_map", {"field": 4}),
        ("grid_distortion", {"fieldWidth": 14, "gridNumber": 99}),
    ]:
        with pytest.raises(RuntimeError):
            await call(name, **args)
    after = await call("get_first_order_data")
    assert after == before, (after, before)
    final = await call("get_system")
    for key, value in prescription.items():
        if key == "surfaces":
            for i, row in enumerate(value):
                for k, v in row.items():
                    assert final[key][i][k] == v, (i, k, v, final[key][i][k])
        else:
            assert final[key] == value, key
    return facts
