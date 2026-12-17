"""Real stdio checks on a generated singlet and point-source detector pair."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from tests.live_batch10 import parameters


async def _convert(call: Any, root: Path) -> dict[str, Any]:
    await call("new_system", sequential=True)
    await call("set_aperture", value=10.0)
    await call("set_wavelengths", wavelengthsUm=[0.5875618])
    await call("set_surface", surfaceNumber=1, thickness=5.0, isStop=True)
    await call("add_surface", radius=50.0, thickness=5.0, material="N-BK7")
    await call("add_surface", radius=-50.0, thickness=47.0)
    await call("set_ray_aiming", rayAiming="Real")
    original, output = root / "singlet.zos", root / "mixed.zos"
    await call("save_file", filePath=str(original))
    source = original.read_bytes()
    prescription = await call("get_system")
    with pytest.raises(RuntimeError):
        await call("lightning_trace")
    with pytest.raises(RuntimeError):
        await call("convert_to_nsc_group", filePath=str(original))

    async def fan() -> list[list[float]]:
        rays = [[0, 0, x, y] for x, y in [(0.0, 0.0), (0.25, -0.45), (-0.65, 0.5)]]
        rows = (await call("batch_ray_trace", rays=rays))["results"]
        assert len(rows) == 3 and all(r["error_code"] == r["vignette_code"] == 0 for r in rows)
        return [[r[key] for key in ("x", "y", "z", "l", "m", "n")] for r in rows]

    before = await fan()
    assert before[1][3] < 0 < before[1][4]
    files = set(root.iterdir())
    result = await call("convert_to_nsc_group", filePath=str(output))
    assert set(root.iterdir()) == files | {output} and output.stat().st_size == result["size_bytes"]
    assert result["surface_count"] == 6 and result["group_surface"] == 2
    assert result["object_types"] == ["StandardLens"] and result["material"] == "N-BK7"
    assert result["radii_mm"] == [50, -50] and result["thickness_mm"] == 5
    assert len(result["image_xyz_mm_lmn"]) == 5 and result["max_position_error_mm"] <= 1e-7
    assert result["max_direction_error"] <= 1e-9
    saved = output.read_bytes()
    with pytest.raises(RuntimeError):
        await call("convert_to_nsc_group", filePath=str(output))
    assert original.read_bytes() == source and output.read_bytes() == saved
    assert (
        await call("get_system") == prescription
        and not (await call("get_first_order_data"))["needs_save"]
    )
    await call("open_file", filePath=str(output))
    surfaces = (await call("lde_summary"))["surfaces"]
    assert len(surfaces) == 6 and surfaces[2]["type"] == "NonSequential"
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    after = await fan()
    for expected, actual in zip(before, after, strict=True):
        assert actual[:3] == pytest.approx(expected[:3], abs=1e-7)
        assert actual[3:] == pytest.approx(expected[3:], abs=1e-9)
    return {
        "surface_count": len(surfaces),
        "group_surface": 2,
        "object_types": result["object_types"],
        "material": result["material"],
        "max_position_error_mm": result["max_position_error_mm"],
        "max_direction_error": result["max_direction_error"],
        "reopened_oblique_ray": after[1],
        "reopened_ray_count": len(after),
        "source_unchanged": True,
        "no_overwrite": True,
    }


async def _lightning(call: Any, root: Path) -> dict[str, Any]:
    await call("new_system", sequential=False)
    await call(
        "nsc_set_object", objectNumber=1, objectType="SourcePoint", xPosition=0.75, yPosition=-0.5
    )
    await parameters(call, 1, {2: 32768, 3: 2.0, 6: 10.0})
    await call("nsc_add_object", objectType="DetectorRectangle")
    await call("nsc_set_object", objectNumber=2, zPosition=10.0, material="ABSORB")
    await parameters(call, 2, {1: 4.0, 2: 4.0, 3: 65, 4: 48})
    with pytest.raises(RuntimeError):
        await call("lightning_trace")
    await parameters(call, 2, {3: 64})
    await call("nsc_ray_trace", rays=32768, split=False, ignoreErrors=False)
    path = root / "point.zos"
    await call("save_file", filePath=str(path))
    saved, files = path.read_bytes(), set(root.iterdir())
    reference = await call("nsc_detector_data", objectNumber=2)
    values = reference["values"]
    total = math.fsum(values)
    assert total == pytest.approx(2.0) and reference["shape"] == [48, 64]
    measurements = []
    for sampling in (16, 64):
        result = await call("lightning_trace", sampling=sampling)
        assert result["ray_sampling"] == result["edge_sampling"] == f"S_{sampling}X"
        assert result["shape"] == reference["shape"] and result["detector_object"] == 2
        grid = result["incoherent_flux_w"]
        assert math.fsum(grid) == pytest.approx(result["total_flux_w"])
        assert result["total_flux_w"] == pytest.approx(total, rel=0.01)
        assert result["centroid_mm"] == pytest.approx([0.75, -0.5], abs=0.01)
        delta = math.fsum(abs(a - b) for a, b in zip(values, grid, strict=True)) / total
        assert 0.001 < delta < 0.1
        measurements.append(
            {
                "sampling": sampling,
                "total_flux_w": result["total_flux_w"],
                "centroid_mm": result["centroid_mm"],
                "relative_grid_l1": delta,
            }
        )
        assert await call("nsc_detector_data", objectNumber=2) == reference
    assert path.read_bytes() == saved and set(root.iterdir()) == files
    return {
        "shape": reference["shape"],
        "reference_rays": 32768,
        "reference_flux_w": total,
        "measurements": measurements,
        "active_detector_unchanged": True,
    }


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    return {
        "convert_to_nsc_group": await _convert(call, root),
        "lightning_trace": await _lightning(call, root),
    }
