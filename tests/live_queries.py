"""Batch 5: physical checks on disposable sequential and NSC systems."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await call("set_aperture", value=10.0)
    await call(
        "set_wavelengths", wavelengthsUm=[0.4861327, 0.5875618, 0.6562725], primaryWavelength=2
    )
    await call(
        "set_surface", surfaceNumber=1, radius=50.0, thickness=5.0, material="N-BK7", isStop=True
    )
    await call("add_surface", radius=-50.0, thickness=47.0)
    await call("set_ray_aiming", rayAiming="Real")
    pupil = await call("get_pupil")
    stop = await call("get_surface", surfaceNumber=1)
    assert pupil["entrance_pupil_diameter"] == pytest.approx(2 * stop["semi_diameter"]) == 10
    assert abs(pupil["entrance_pupil_position"]) < 1e-7
    indices = await call("get_refractive_indices", surfaceNumber=1)
    f, d, c = indices["indices"]
    assert f > d > c and abs(d - 1.5168) < 1e-5 and abs(d - indices["catalog_nd"]) < 1e-5
    air = await call("get_refractive_indices", surfaceNumber=2)
    assert air["indices"] == pytest.approx([1.0] * 3)
    frame = await call("get_global_matrix", surfaceNumber=2)
    np.testing.assert_allclose(frame["rotation"], np.eye(3), atol=1e-10)
    assert frame["origin"] == pytest.approx([0, 0, 5])
    thick = await call("evaluate_operand", operandType="CTVA", int1=1)
    assert thick["value"] == 5
    invalid: list[tuple[str, dict[str, Any]]] = [
        ("evaluate_operand", {"operandType": "ZPLM"}),
        ("get_global_matrix", {"surfaceNumber": 1, "objectNumber": 1}),
        ("get_refractive_indices", {"surfaceNumber": 99}),
    ]
    for name, params in invalid:
        with pytest.raises(RuntimeError):
            await call(name, **params)
    await call("set_surface", surfaceNumber=2, material="MIRROR")
    with pytest.raises(RuntimeError):
        await call("get_refractive_indices", surfaceNumber=2)
    await load_double_gauss(call, root)
    await call("save_file", filePath=str(root / "clean.zos"))
    mfe = await call("get_merit_function", includeValues=False)
    first = await call("get_first_order_data")
    assert not first["needs_save"] and first["primary_wavelength"] == 2
    efl = await call("evaluate_operand", operandType="EFFL", int2=2)
    y = await call("evaluate_operand", operandType="REAY", int1=12, int2=2, data2=0.5)
    assert await call("get_first_order_data") == first
    assert mfe == await call("get_merit_function", includeValues=False)
    ray = await call("ray_trace", hy=0.5, wavelength=2)
    assert abs(y["value"] - ray["y"]) < 1e-7 and ray["y"] > 10
    text = (await call("cardinal_points", wavelength=2))["text"]
    match = re.search(r"Focal Length\s*:\s*([-+.\d]+)\s+([-+.\d]+)", text)
    assert match and abs(float(match[2]) - first["efl"]) < 1e-5
    assert abs(efl["value"] - first["efl"]) < 1e-8 and first["real_working_f_number"] > 0
    await call("new_system", sequential=False)
    for name in ("get_first_order_data", "get_pupil"):
        with pytest.raises(RuntimeError):
            await call(name)
    await call(
        "set_wavelengths", wavelengthsUm=[0.4861327, 0.5875618, 0.6562725], primaryWavelength=2
    )
    for i in (1, 2):
        if i == 2:
            await call("nsc_add_object", objectType="StandardLens")
        await call(
            "nsc_set_object",
            objectNumber=i,
            objectType="StandardLens",
            material="N-BK7",
            xPosition=3.0,
            zPosition=10.0,
            tiltAboutZ=90.0,
            refObject=i - 1,
        )
        trans = await call("get_global_matrix", objectNumber=i)
        r = np.array(trans["rotation"])
        np.testing.assert_allclose(r.T @ r, np.eye(3), atol=1e-10)
        assert np.linalg.det(r) == pytest.approx(1)
        np.testing.assert_allclose(
            r @ [1, 0, 0] + trans["origin"], [3, 1, 10] if i == 1 else [2, 3, 20], atol=1e-9
        )
    ns = await call("get_refractive_indices", objectNumber=1)
    assert ns["indices"] == pytest.approx(indices["indices"])
    return {
        "get_pupil": pupil,
        "get_first_order_data": {**first, "cardinal_efl": float(match[2])},
        "get_global_matrix": {
            "sequential_z": frame["origin"][2],
            "nested_origin": trans["origin"],
            "determinant": float(np.linalg.det(r)),
        },
        "get_refractive_indices": {
            "sequential": indices["indices"],
            "nsc": ns["indices"],
            "air": air["indices"],
        },
        "evaluate_operand": {
            "EFFL": efl["value"],
            "CTVA": thick["value"],
            "REAY": y["value"],
            "traced_y": ray["y"],
            "unchanged_mfe": True,
        },
    }
