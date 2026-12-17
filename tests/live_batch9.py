"""Batch 9: generated Real-aiming singlet; no sample or catalog changes."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    folder = root / "batch9"
    folder.mkdir()
    checkpoint = folder / "singlet.zos"
    await call("set_aperture", value=10.0)
    await call(
        "set_wavelengths", wavelengthsUm=[0.4861327, 0.5875618, 0.6562725], primaryWavelength=2
    )
    await call("set_surface", surfaceNumber=1, thickness=5.0, isStop=True)
    await call("add_surface", radius=50.0, thickness=5.0, material="N-BK7")
    await call("add_surface", radius=-50.0, thickness=47.0)
    await call("set_ray_aiming", rayAiming="Real")
    await call("save_file", filePath=str(checkpoint))
    clean = await call("get_first_order_data")
    assert not clean["needs_save"]
    filters = {"minEfl": 40.0, "maxEfl": 60.0, "minEpd": 10.0, "maxEpd": 26.0, "limit": 3}
    with pytest.raises(RuntimeError):
        await call("search_lens_catalogs", vendor="INVALID_VENDOR_9", **filters)
    catalog = await call("search_lens_catalogs", vendor="THORLABS", **filters)
    assert catalog["vendor"] == "THORLABS" and catalog["matching_lenses"] >= 3
    assert len(catalog["results"]) == 3
    for spec in catalog["results"]:
        assert spec["name"] and 40 <= spec["efl_mm"] <= 60 and 10 <= spec["epd_mm"] <= 26
    with pytest.raises(RuntimeError):
        await call("get_surface_coating", surfaceNumber=4)
    bare = await call("get_surface_coating", surfaceNumber=2)
    assert bare["coating"] == "" and bare["layer_count"] == 0 and not bare["layers"]
    with pytest.raises(RuntimeError):
        await call("set_surface_coating", surfaceNumber=2, coating="NOT_A_COATING_9")
    assert bare == await call("get_surface_coating", surfaceNumber=2)
    with pytest.raises(RuntimeError):
        await call("coating_response", surfaceNumber=2, wavelength=4)
    uncoated = await call("coating_response", surfaceNumber=2, wavelength=1)
    index = (await call("get_refractive_indices", surfaceNumber=2))["indices"][0]
    fresnel = ((index - 1) / (index + 1)) ** 2
    assert uncoated["power_fraction"]["S-Reflect"][0] == pytest.approx(fresnel, abs=1e-9)
    assert clean == await call("get_first_order_data")
    applied = await call("set_surface_coating", surfaceNumber=2, coating="AR")
    assert applied == await call("get_surface_coating", surfaceNumber=2)
    assert applied["coating"] == "AR" and applied["layer_count"] == 1
    response = await call("coating_response", surfaceNumber=2, wavelength=2)
    angles = response["angles_deg"]
    assert len(angles) == 401 and (angles[0], angles[200], angles[-1]) == pytest.approx((0, 30, 60))
    assert response["wavelength_um"] == pytest.approx(0.5875618)
    power = response["power_fraction"]
    for label, point in response["reference_30_deg"].items():
        assert power[label][200] == pytest.approx(point, abs=1e-10)
    for pol in ("S", "P"):
        for r, t in zip(power[pol + "-Reflect"], power[pol + "-Transmit"], strict=True):
            assert r + t == pytest.approx(1.0, abs=1e-9)
    assert power["S-Reflect"][200] > power["P-Reflect"][200] and 0 < power["S-Reflect"][0] < fresnel
    assert bare == await call("set_surface_coating", surfaceNumber=2, coating="")
    thermal_args = {"minTemperature": -10.0, "maxTemperature": 50.0, "configurations": 3}
    tilt_args = {"firstSurface": 2, "lastSurface": 3, "decenterX": 1.0, "tiltY": 5.0, "pivotZ": 2.0}
    with pytest.raises(RuntimeError):
        await call("make_thermal", confirmDisposable=True, **thermal_args)
    await call("open_file", filePath=str(checkpoint))
    original = checkpoint.read_bytes()
    for name, kwargs in [("make_thermal", thermal_args), ("tilt_decenter_elements", tilt_args)]:
        with pytest.raises(RuntimeError):
            await call(name, confirmDisposable=False, **kwargs)
    assert clean == await call("get_first_order_data")
    thermal = await call("make_thermal", confirmDisposable=True, **thermal_args)
    summary = thermal["after"]
    assert thermal["before"]["configuration_count"] == 1 and summary["configuration_count"] == 4
    assert summary["active_configuration"] == summary["pickup_source_configuration"] == 1
    assert summary["temperatures_c"][1:] == pytest.approx([-10, 20, 50])
    assert (
        summary["pickup_types"]["ThermalPickup"] > 0
        and summary["pickup_types"]["ConfigPickup"] == 3
    )
    assert summary["operand_types"]["TEMP"] == 1 and summary["operand_types"]["THIC"] >= 1
    thickness = []
    for i in [2, 4]:
        await call("set_current_configuration", configurationNumber=i)
        thickness.append((await call("get_surface", surfaceNumber=2))["thickness"])
    assert thickness[0] < 5 < thickness[1]
    await call("open_file", filePath=str(checkpoint))
    result = await call("tilt_decenter_elements", confirmDisposable=True, **tilt_args)
    before, after = result["before"], result["after"]
    assert (before["surface_count"], after["surface_count"]) == (5, 9)
    assert after["coordinate_breaks"] == [3, 6] and after["return_pickup_surface"] == 5
    assert before["stop"] == after["stop"] == 1
    a = math.radians(5)
    group = await call("get_global_matrix", surfaceNumber=4)
    assert group["origin"] == pytest.approx([1 - 2 * math.sin(a), 0, 7 - 2 * math.cos(a)], abs=1e-9)
    assert group["rotation"][0] == pytest.approx([math.cos(a), 0, math.sin(a)])
    assert after["downstream"]["origin"] == pytest.approx(before["downstream"]["origin"])
    assert after["downstream"]["origin"] == pytest.approx([0, 0, 57])
    assert checkpoint.read_bytes() == original
    return {
        "search_lens_catalogs": {
            "matching": catalog["matching_lenses"],
            "returned": 3,
            "filters_verified": True,
        },
        "get_surface_coating": {
            "bare_layers": bare["layer_count"],
            "coated_layers": applied["layer_count"],
        },
        "set_surface_coating": {"name": applied["coating"], "restored_bare": True},
        "coating_response": {
            "samples": len(angles),
            "bare_normal": fresnel,
            "coated_normal": power["S-Reflect"][0],
            "native_30_deg": response["reference_30_deg"],
        },
        "make_thermal": {**summary, "glass_thickness_mm": thickness},
        "tilt_decenter_elements": {
            "surface_counts": [before["surface_count"], after["surface_count"]],
            "breaks": after["coordinate_breaks"],
            "first_origin": group["origin"],
            "returned_origin": after["downstream"]["origin"],
            "saved_file_unchanged": True,
        },
    }
