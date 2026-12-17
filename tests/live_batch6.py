"""Independent optical references for the eight image-quality tools."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    fixed = (await call("fft_mtf", frequency=20, sampling=2, wavelength=2))["series"][0]
    h = [
        (await call("huygens_mtf", maximumFrequency=f, wavelength=2))["series"][0]["y_columns"][0][
            -1
        ]
        for f in (10, 20)
    ]
    psf = (await call("fft_psf", sampling=2, imageSampling=3, wavelength=2))["grids"][0]
    await call("save_file", filePath=str(root / "baseline.zos"))
    before = await call("get_system")
    grid = await call("mtf_map", frequency=20, wavelength=2)
    assert (
        np.shape(grid["values"]) == (5, 7)
        and grid["x_degrees"][-1] == 5
        and grid["y_degrees"][0] == -3
    )
    center = grid["values"][2][3]
    assert abs(center - fixed["y_columns"][0][-1]) < 0.012
    scan = await call("huygens_mtf_vs_field", frequency1=10, frequency2=20, wavelength=2)
    origin = [v["y_columns"][0][0] for v in scan["series"]]
    assert origin == pytest.approx(h, abs=0.005)
    radius = (await call("rms_vs_field", wavelength=2))["series"][0]
    for i in [0, -1]:
        ref = await call("rms_spot", wavelength=2, sampling=3, hy=radius["x"][i] / 14.0)
        assert radius["y_columns"][0][i] == pytest.approx(1000 * ref["rms_spot_radius"], abs=0.01)
    fit = await call("zernike_coefficients", wavelength=2)
    z = await call("zernike_vs_field", term=4, wavelength=2)
    assert 0 <= fit["rms_fit_error"] < 0.001 and len(fit["terms"]) == 37
    assert z["coefficients"][0] == pytest.approx(fit["terms"][3]["coefficient"], abs=1e-6)
    section = (await call("psf_cross_section", wavelength=2))["series"][0]
    profile = np.array(section["y_columns"][0])
    image = np.array(psf["values"])
    assert (section["x"][2] - section["x"][0]) == pytest.approx(psf["dx"])
    residual = float(np.max(abs(profile[2::2] - image[63] / image.max())))
    assert residual < 1e-4
    line, edge = [
        np.array(
            (await call("line_edge_spread", spread=kind, wavelength=2))["series"][0]["y_columns"][0]
        )
        for kind in ("line", "edge")
    ]
    error = float(np.max(abs((line.cumsum() - line / 2) / line.sum() - edge)))
    assert error < 0.002 and edge[-1] > 0.99 and line.max() == pytest.approx(1, abs=0.002)
    with pytest.raises(RuntimeError):
        await call("rms_vs_focus", minimumFocus=1, maximumFocus=0)
    assert (
        await call("get_system") == before
        and not (await call("get_first_order_data"))["needs_save"]
    )
    await call("new_system", sequential=True)
    await call("set_aperture", value=8.0)
    await call("set_surface", surfaceNumber=1, radius=50.0, material="N-BK7", thickness=5.0)
    await call("add_surface", radius=-50.0, thickness=47.5)
    await call("set_ray_aiming", rayAiming="Real")
    original = await call("get_system")
    curve = (await call("rms_vs_focus", minimumFocus=-2.0, maximumFocus=2.0))["series"][0]
    spot = curve["y_columns"][0]
    idx = spot.index(min(spot))
    assert 0 < idx < len(spot) - 1 and await call("get_system") == original
    return {
        "mtf_map": {"center": center, "fixed": fixed["y_columns"][0][-1]},
        "huygens_mtf_vs_field": {"on_axis": origin, "reference": h},
        "rms_vs_field": {
            "center_um": radius["y_columns"][0][0],
            "edge_um": radius["y_columns"][0][-1],
        },
        "rms_vs_focus": {"minimum_um": spot[idx], "shift_mm": curve["x"][idx]},
        "zernike_coefficients": {
            "fit_rms_waves": fit["rms_fit_error"],
            "z4": fit["terms"][3]["coefficient"],
        },
        "zernike_vs_field": {"on_axis_z4": z["coefficients"][0]},
        "psf_cross_section": {"max_slice_error": residual},
        "line_edge_spread": {"max_integration_error": error},
    }
