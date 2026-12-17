"""Opt-in native PNG round trip using an installed, asymmetric color target."""

from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    image = import_module("PIL.Image")
    await load_double_gauss(call, root)
    lens = root / "saved.zos"
    await call("save_file", filePath=str(lens))
    original = lens.read_bytes()
    system = await call("get_system")
    state = await call("get_first_order_data")
    assert not state["needs_save"]
    out = root / "simulation.png"
    invalid: list[dict[str, Any]] = [
        {"confirmTemporaryImage": False},
        {"confirmTemporaryImage": True, "inputFile": "../untrusted.bmp"},
    ]
    for bad in invalid:
        with pytest.raises(RuntimeError):
            await call("image_simulation", filePath=str(out), **bad)
        assert not out.exists()
    observations = []
    for w, h, pitch in [(120, 100, 0.4), (160, 128, 0.32)]:
        path = root / f"simulation{w}.png"
        reply = await call(
            "image_simulation",
            filePath=str(path),
            confirmTemporaryImage=True,
            xPixels=w,
            yPixels=h,
            pixelSize=pitch,
        )
        assert reply["temporary_image_removed"] and reply["size_bytes"] == path.stat().st_size
        assert reply["pixel_size_mm"] == pitch and reply["field_height_degrees"] == 20.0
        assert reply["wavelengths_um"] == [row["wavelength"] for row in system["wavelengths"]]
        with image.open(path) as png:
            assert png.format == "PNG" and png.size == (w, h)
            rgb = np.array(png.convert("RGB"))
        centers = []
        for i in range(3):
            ch = rgb[:, :, i]
            assert [int(ch.min()), int(ch.max())] == reply["rgb_extrema"][i] == [0, 255]
            y, x = np.where(ch > 127)
            assert len(x) > w * h * 0.05
            centers.append([float(x.mean()), float(y.mean())])
        red, green, blue = centers
        assert green[0] < red[0] < blue[0] and red[1] < min(green[1], blue[1])
        separation = (blue[0] - green[0]) * pitch
        assert 11 < separation < 13
        observations.append(
            {
                "dimensions": [w, h],
                "pitch_mm": pitch,
                "rgb_centroids_xy": centers,
                "green_blue_mm": separation,
            }
        )
        saved = path.read_bytes()
        with pytest.raises(RuntimeError):
            await call("image_simulation", filePath=str(path), confirmTemporaryImage=True)
        assert path.read_bytes() == saved
    assert observations[0]["green_blue_mm"] == pytest.approx(
        observations[1]["green_blue_mm"], abs=0.15
    )
    assert (
        system == await call("get_system")
        and state == await call("get_first_order_data")
        and lens.read_bytes() == original
    )
    return {
        "image_simulation": {
            "edition": (await call("info"))["edition"],
            "runs": observations,
            "source_unchanged": True,
            "temporary_image_removed": True,
            "overwrite_rejected": True,
        }
    }
