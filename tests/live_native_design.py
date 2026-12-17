"""Native design operations: compare predictions, reopen results, check originals."""

from pathlib import Path
from typing import Any

import pytest


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await call("set_aperture", value=10.0)
    await call("set_surface", surfaceNumber=1, radius=50.0, material="N-BK7", thickness=5.0)
    await call("add_surface", radius=-50.0, thickness=45.0)
    await call("set_ray_aiming", rayAiming="Real")
    await call("optimization_wizard", addBoundaryConstraints=False, rings=4)
    src = root / "original.zos"
    await call("save_file", filePath=str(src))
    original = src.read_bytes()

    async def state() -> tuple[Any, ...]:
        return (
            await call("get_system"),
            await call("get_first_order_data"),
            await call("get_ray_aiming"),
            await call("get_merit_function", includeValues=False),
        )

    initial = await state()
    adjust = root / "adjusted.zos"
    aim = root / "aim.zos"
    invalid: dict[str, dict[str, Any]] = {
        "quick_adjust": {"surfaceNumber": 0},
        "find_best_asphere": {"firstSurface": 1, "lastSurface": 2},
        "convert_asphere_types": {"surfaceNumber": 1, "asphereType": "ExtendedAsphere"},
        "ray_aiming_wizard": {"filePath": str(src)},
    }
    for key, bad in invalid.items():
        with pytest.raises(RuntimeError):
            await call(key, **bad)
    radius = await call("quick_adjust", surfaceNumber=1, parameter="Radius")
    assert (
        not radius["output_file"]
        and radius["on_axis_rms_after_mm"] < radius["on_axis_rms_before_mm"]
    )
    gap = await call("quick_adjust", surfaceNumber=2, filePath=str(adjust))
    assert gap["reopened"] and gap["before_mm"] == 45 and 46 < gap["after_mm"] < 48
    assert gap["on_axis_rms_after_mm"] < gap["on_axis_rms_before_mm"]
    wizard = await call("ray_aiming_wizard", filePath=str(aim))
    assert wizard["original"]["RayAiming"] == "Real" and wizard["reopened"] and wizard["changed"]
    assert await state() == initial and src.read_bytes() == original
    await call("open_file", filePath=str(aim))
    assert (await call("get_ray_aiming"))["ray_aiming"] == wizard["recommended"]["RayAiming"]
    await call("open_file", filePath=str(adjust))
    assert (await call("get_surface", surfaceNumber=2))["thickness"] == pytest.approx(
        gap["after_mm"]
    )
    assert (await call("rms_spot", sampling=4))["rms_spot_radius"] == pytest.approx(
        gap["on_axis_rms_after_mm"]
    )
    await call("open_file", filePath=str(src))
    for n in [1, 2]:
        await call("set_variable", surface=n, cell="radius")
    baseline = await state()
    initial_merit = (await call("merit_value"))["merit_value"]
    winners = {}
    for kind in ["Conic", "Polynomial_4thOrder"]:
        winner = await call(
            "find_best_asphere",
            firstSurface=1,
            lastSurface=2,
            asphereType=kind,
            filePath=str(root / (kind + ".zos")),
        )
        assert winner["reopened"] and winner["best_surface"] in (1, 2)
        assert (
            winner["initial_merit"] == pytest.approx(initial_merit)
            and winner["best_merit"] < initial_merit
        )
        winners[kind] = {"surface": winner["best_surface"], "merit": winner["recalculated_merit"]}
        assert await state() == baseline
    await call("open_file", filePath=str(root / "Conic.zos"))
    assert (await call("merit_value"))["merit_value"] == pytest.approx(
        winners["Conic"]["merit"], abs=1e-10
    )
    await call("open_file", filePath=str(src))
    await call("set_aspheric_surface", surfaceNumber=1, conic=-0.4, alpha2=2e-5, alpha3=-1e-7)
    before = await state()
    rays = [[0, 0, 0, y] for y in (-0.95, -0.5, 0, 0.5, 0.95)]

    async def intercepts() -> list[float]:
        hits = (await call("batch_ray_trace", rays=rays))["results"]
        assert len(hits) == len(rays) and all(
            h["success"] and not h["error_code"] and not h["vignette_code"] for h in hits
        )
        return [h["y"] for h in hits]

    ref = await intercepts()
    differences = {}
    for target in ["ExtendedAsphere", "EvenAsphere"]:
        path = root / (target + ".zos")
        result = await call(
            "convert_asphere_types", surfaceNumber=1, asphereType=target, filePath=str(path)
        )
        assert result["reopened"] and result["max_sag_error_mm"] < 1e-6 and await state() == before
        await call("open_file", filePath=str(path))
        before = await state()
        delta = max(abs(x - y) for x, y in zip(ref, await intercepts(), strict=True))
        assert delta < 1e-5, delta
        differences[target] = {
            "max_ray_error_mm": delta,
            "max_sag_error_mm": result["max_sag_error_mm"],
        }
    assert src.read_bytes() == original
    return {
        "quick_adjust": {
            "thickness_mm": gap["after_mm"],
            "radius_mm": radius["after_mm"],
            "rms_before_mm": gap["on_axis_rms_before_mm"],
            "rms_after_mm": gap["on_axis_rms_after_mm"],
        },
        "ray_aiming_wizard": {
            "original": "Real",
            "recommended": wizard["recommended"]["RayAiming"],
            "original_unchanged": True,
        },
        "find_best_asphere": {"start": initial_merit, "winners": winners, "source_unchanged": True},
        "convert_asphere_types": {"round_trip": differences, "radial_samples": 65},
    }
