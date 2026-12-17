"""Batch 7: native surface geometry and reversible changes on a disposable singlet."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await call("set_aperture", value=10.0)
    await call("set_wavelengths", wavelengthsUm=[0.5875618])
    await call(
        "set_surface", surfaceNumber=1, radius=50.0, thickness=5.0, material="N-BK7", isStop=True
    )
    await call("add_surface", radius=0.0, thickness=47.0)
    await call("set_ray_aiming", rayAiming="Real")
    await call("save_file", filePath=str(root / "batch7-singlet.zos"))
    original = await call("get_environment")
    assert not original["needs_save"]
    points = [[0.0, 0.0], [3.0, -2.0], [2.5, 0.0]]
    plane = (await call("get_sag", surfaceNumber=2, points=points))["points"]
    sphere = (await call("get_sag", surfaceNumber=1, points=points))["points"]
    assert all(p["success"] and p["sag"] == 0 for p in plane)
    for (x, y), point in zip(points, sphere, strict=True):
        root_z = math.sqrt(50**2 - x * x - y * y)
        assert point["success"] and point["sag"] == pytest.approx(50 - root_z, abs=1e-10)
        if x or y:
            assert point["alternate_sag"] == pytest.approx(50 + root_z)
    maps = {}
    for kind, unit, value in [
        ("sag", "mm", sphere[2]["sag"]),
        ("xSlope", "dimensionless", 2.5 / math.sqrt(50**2 - 2.5**2)),
        ("tangentialCurvature", "1/mm", 1 / 50),
    ]:
        grid = await call("surface_map", surfaceNumber=1, mapType=kind)
        assert grid["units"] == unit and grid["shape"] == [33, 33]
        assert (
            grid["settings"]["RemoveOption"] == "None" and not grid["settings"]["ReverseDirection"]
        )
        assert grid["x"][24] == pytest.approx(2.5) and grid["y"][16] == pytest.approx(0)
        assert not grid["valid_mask"][0][0] and grid["values"][0][0] is None
        assert grid["valid_mask"][16][24] and grid["values"][16][24] == pytest.approx(
            value, abs=1e-8
        )
        if kind == "xSlope":
            assert grid["values"][24][16] == pytest.approx(0) and grid["values"][16][
                8
            ] == pytest.approx(-value)
        maps[kind] = {
            "at_x_2_5_mm": grid["values"][16][24],
            "units": unit,
            "valid_samples": grid["valid_samples"],
        }
    aperture = await call("get_surface_aperture", surfaceNumber=2)
    tilt = await call("get_surface_tilt_decenter", surfaceNumber=2)
    assert aperture["aperture_type"] == "None" and not aperture["is_picked_up"]
    assert tilt["after_mode"] == "Explicit" and tilt["coordinate_return"] == "None"
    assert tilt["before_order"] == tilt["after_order"] == "Decenter_Tilt"
    invalid: list[tuple[str, dict[str, Any]]] = [
        ("get_sag", {"surfaceNumber": 1, "points": [[0]]}),
        ("surface_map", {"surfaceNumber": 1, "mapType": "unverified"}),
        ("get_surface_aperture", {"surfaceNumber": 0}),
        ("get_surface_tilt_decenter", {"surfaceNumber": 3}),
        (
            "set_surface_aperture",
            {
                "surfaceNumber": 2,
                "apertureType": "CircularAperture",
                "minimumRadius": 3.0,
                "maximumRadius": 2.0,
            },
        ),
        (
            "set_surface_aperture",
            {
                "surfaceNumber": 2,
                "apertureType": "RectangularAperture",
                "xHalfWidth": 0.0,
                "yHalfWidth": 2.0,
            },
        ),
        ("set_surface_tilt_decenter", {"surfaceNumber": 2, "beforeTiltZ": 90.0}),
        (
            "set_environment",
            {"temperatureC": 20.0, "pressureAtm": -1.0, "adjustIndexToEnvironment": True},
        ),
    ]
    for name, params in invalid:
        with pytest.raises(RuntimeError):
            await call(name, **params)
    assert await call("get_environment") == original
    assert await call("get_surface_aperture", surfaceNumber=2) == aperture
    assert await call("get_surface_tilt_decenter", surfaceNumber=2) == tilt
    shapes = {}
    for shape, dimensions in [
        ("CircularAperture", {"minimumRadius": 0.2, "maximumRadius": 4.8}),
        ("RectangularAperture", {"xHalfWidth": 4.0, "yHalfWidth": 3.0}),
    ]:
        updated = await call(
            "set_surface_aperture",
            surfaceNumber=2,
            apertureType=shape,
            decenterX=0.15,
            decenterY=-0.25,
            **dimensions,
        )
        assert updated == await call("get_surface_aperture", surfaceNumber=2)
        assert updated["aperture_type"] == shape
        expected = (
            {"minimum_radius": 0.2, "maximum_radius": 4.8}
            if shape == "CircularAperture"
            else {"x_half_width": 4.0, "y_half_width": 3.0}
        )
        assert updated["dimensions"] == {**expected, "decenter_x": 0.15, "decenter_y": -0.25}
        shapes[shape] = updated["dimensions"]
    restored = await call("set_surface_aperture", surfaceNumber=2, apertureType="None")
    assert restored == {**aperture, "needs_save": True}
    before = await call("get_global_matrix", surfaceNumber=3)
    offsets = {
        "beforeDecenterX": 0.4,
        "beforeDecenterY": -0.2,
        "beforeTiltZ": 10.0,
        "afterDecenterY": 0.35,
        "afterTiltX": 2.0,
    }
    changed = await call("set_surface_tilt_decenter", surfaceNumber=2, **offsets)
    assert changed == await call("get_surface_tilt_decenter", surfaceNumber=2)
    assert changed["before_decenter_y"] == -0.2 and changed["after_decenter_y"] == 0.35
    frame = await call("get_global_matrix", surfaceNumber=2)
    downstream = await call("get_global_matrix", surfaceNumber=3)
    assert frame["origin"] == pytest.approx([0.4, -0.2, 5.0])
    assert frame["rotation"][1][0] == pytest.approx(math.sin(math.radians(10)))
    assert downstream["rotation"][2][1] == pytest.approx(math.sin(math.radians(2)))
    assert downstream["origin"][2] == pytest.approx(5 + 47 * math.cos(math.radians(2)))
    reset = await call("set_surface_tilt_decenter", surfaceNumber=2, **dict.fromkeys(offsets, 0.0))
    assert reset == {**tilt, "needs_save": True}
    assert await call("get_global_matrix", surfaceNumber=3) == before

    async def index() -> float:
        return float((await call("get_refractive_indices", surfaceNumber=1))["indices"][0])

    n0 = await index()
    vacuum = await call(
        "set_environment", temperatureC=35.0, pressureAtm=0.0, adjustIndexToEnvironment=True
    )
    assert vacuum == await call("get_environment")
    assert (
        vacuum["pressure_atm"] == 0
        and vacuum["temperature_c"] == 35
        and vacuum["adjust_index_to_environment"]
    )
    n1 = await index()
    assert n1 > n0 + 1e-4
    restored = await call(
        "set_environment",
        temperatureC=original["temperature_c"],
        pressureAtm=original["pressure_atm"],
        adjustIndexToEnvironment=original["adjust_index_to_environment"],
    )
    assert restored == {**original, "needs_save": True} and await index() == pytest.approx(
        n0, abs=1e-10
    )
    await call("add_configuration_operand", operandType="TEMP")
    controlled = await call("get_environment")
    with pytest.raises(RuntimeError, match="set_environment"):
        await call(
            "set_environment", temperatureC=35.0, pressureAtm=0.0, adjustIndexToEnvironment=True
        )
    assert await call("get_environment") == controlled
    return {
        "get_sag": {
            "plane": plane[1]["sag"],
            "sphere": sphere[1]["sag"],
            "alternate": sphere[1]["alternate_sag"],
        },
        "surface_map": {**maps, "saved_lens_unchanged": True},
        "get_surface_aperture": {
            "initial_type": aperture["aperture_type"],
            "picked_up": aperture["is_picked_up"],
        },
        "set_surface_aperture": {**shapes, "restored": True},
        "get_surface_tilt_decenter": {
            "before_order": changed["before_order"],
            "after_order": changed["after_order"],
            "after_mode": changed["after_mode"],
            "coordinate_return": changed["coordinate_return"],
            "before_y": changed["before_decenter_y"],
            "after_y": changed["after_decenter_y"],
        },
        "set_surface_tilt_decenter": {
            "origin": frame["origin"],
            "downstream_origin": downstream["origin"],
            "restored": True,
        },
        "get_environment": {
            "temperature_c": vacuum["temperature_c"],
            "pressure_atm": vacuum["pressure_atm"],
            "adjusted": vacuum["adjust_index_to_environment"],
        },
        "set_environment": {
            "n_initial": n0,
            "n_vacuum": n1,
            "restored": True,
            "temp_conflict_rejected": True,
        },
    }
