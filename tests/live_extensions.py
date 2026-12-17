"""Opt-in numerical checks for new modes of previously registered tools."""

from pathlib import Path
from typing import Any

import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    results: dict[str, Any] = {}
    for mode in ("normalized", "direct", "polarized", "directPolarized"):
        direct = mode.startswith("direct")
        args: dict[str, Any] = {"startSurface": 1} if direct else {}
        ray = [0, 0, 0, 0, 0, 1] if direct else [0, 0, 0, 0]
        out = await call("batch_ray_trace", mode=mode, rays=[ray, ray], wavelength=2, **args)
        assert len(out["results"]) == 2
        for r in out["results"]:
            assert r["success"] and not r["error_code"] and abs(r["n"] - 1) < 1e-8
            if "polarized" in mode.lower():
                assert 0 < r["intensity"] < 1 and r["intensity"] == pytest.approx(
                    sum(r[f"e{axis}_{part}"] ** 2 for axis in "xyz" for part in ("real", "imag")),
                    abs=1e-6,
                )
        results[mode] = r["intensity"]
    assert results["directPolarized"] == pytest.approx(results["polarized"])
    assert results["direct"] == pytest.approx(results["normalized"])
    with pytest.raises(RuntimeError):
        await call("batch_ray_trace", mode="direct", startSurface=1, rays=[[0] * 6])
    chief = await call("rms_spot", reference="chief", hy=0.5, wavelength=2)
    row = (await call("add_operand", operandType="RSCH", int1=3, int2=2, data2=0.5))["row"]
    await call("merit_value")
    measured = (await call("get_merit_function", startRow=row, endRow=row, includeValues=True))[
        "operands"
    ][0]
    value = measured["value"]
    assert value > 0 and chief["rms_spot_radius"] == pytest.approx(value), (chief, measured)
    glass = await call("get_glasses", catalogs="SCHOTT", nativeMaterial="N-BK7")
    assert abs(glass["nd"] - 1.5168) < 1e-5
    trans = glass["internal_transmission"]
    assert len(trans) > 3 and all(
        0 < r["transmission"] <= 1 and r["thickness_mm"] > 0 for r in trans
    )
    await call("new_system", sequential=True)
    await call("set_aperture", value=8.0)
    await call("set_surface", surfaceNumber=1, radius=50.0, material="N-BK7", thickness=5.0)
    await call("add_surface", radius=-50.0, thickness=47.5)
    await call("set_ray_aiming", rayAiming="Real")
    fields = await call(
        "set_fields",
        fields=[{"x": 0, "y": 0}, {"x": 0, "y": 5, "vcy": 0.1}],
        normalization="Rectangular",
    )
    system = await call("get_system")
    assert system["field_normalization"] == "Rectangular" and fields["fields"] == system["fields"]
    assert system["fields"][1]["vcy"] == pytest.approx(0.1)
    computed = await call("set_fields", vignetting="compute")
    assert (await call("get_system"))["fields"] == computed["fields"]
    cleared = await call("set_fields", vignetting="clear", normalization="Radial")
    assert cleared["fields"][1]["vcy"] == 0
    equal = await call("set_fields", equalAreaCount=3, maximumField=10.0)
    y = sorted(r["y"] for r in equal["fields"])
    assert y == pytest.approx([0, 50**0.5, 10])
    with pytest.raises(RuntimeError):
        await call("set_wavelengths", preset="FdC_Visible", wavelengthsUm=[0.55])
    fd = await call("set_wavelengths", preset="FdC_Visible")
    assert len(fd["wavelengths"]) == 3 and fd["primary_wavelength"] == 2
    for count in (2, 4, 6, 8, 10, 12):
        q = await call(
            "set_wavelengths", gaussianQuadrature={"minimum": 0.48, "maximum": 0.66, "steps": count}
        )
        wave = q["wavelengths"]
        assert len(wave) == count and all(
            0.47999 < r["wavelength"] < 0.66001 and r["weight"] > 0 for r in wave
        )
        assert (await call("get_system"))["wavelengths"] == wave
    return {
        "batch_ray_trace": results,
        "get_glasses": {"nd": glass["nd"], "transmission_points": len(trans)},
        "rms_spot": {"chief": value},
        "set_fields": {"equal_area_y": y, "cleared": True},
        "get_system": {
            "normalization": system["field_normalization"],
            "vcy": system["fields"][1]["vcy"],
        },
        "set_wavelengths": {"preset_primary": 2, "orders": [2, 4, 6, 8, 10, 12]},
    }
