"""Disposable two-source NSC system with paired ray databases, then a color detector."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest


async def parameters(call: Any, number: int, settings: dict[int, float]) -> None:
    for key, value in settings.items():
        result = await call(
            "nsc_set_object_parameter", objectNumber=number, parameter=key, value=value
        )
        assert result["value"] == value


async def two_sources(call: Any, root: Path) -> None:
    for i, power, x in [(1, 1.0, -0.75), (3, 2.0, 0.75)]:
        if i == 3:
            await call("nsc_add_object", objectType="SourcePoint")
        row = await call("nsc_set_object", objectNumber=i, objectType="SourcePoint", xPosition=x)
        assert row["type"] == "SourcePoint"
        await parameters(call, i, {2: 64, 3: power, 6: 1.0})
        if i == 1:
            await call("nsc_add_object", objectType="DetectorRectangle")
            await call("nsc_set_object", objectNumber=2, zPosition=10.0, material="ABSORB")
            await parameters(call, 2, {1: 4.0, 2: 4.0, 3: 16, 4: 16})
    await call("save_file", filePath=str(root / "pair.zos"))


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    async def invalid(name: str, **kwargs: Any) -> None:
        with pytest.raises(RuntimeError):
            await call(name, **kwargs)

    await invalid("nsc_list_object_types")
    await call("new_system", sequential=False)
    kinds = await call("nsc_list_object_types")
    for group, name in [
        ("sources", "Source Point"),
        ("detectors", "Detector Rectangle"),
        ("detectors", "Detector Color"),
    ]:
        assert name in kinds[group] and name in kinds["objects"]
    assert "Standard Lens" in kinds["objects"]
    await two_sources(call, root)
    await invalid("nsc_single_ray_trace", n=0.0)
    await invalid("nsc_single_ray_trace", wavelength=999)
    ray = await call("nsc_single_ray_trace", x=0.125)
    start, end = ray["segments"]
    assert not ray["saved_rays"] and not list(root.glob("*.ZRD"))
    assert start["position"] == pytest.approx([0.125, 0, 0]) and start["status"] == "Parent"
    assert end["position"] == pytest.approx([0.125, 0, 10]) and end["status"] == "Terminated"
    assert (
        end["hit_object"] == 2 and end["hit_face"] == 0 and end["path_length"] == pytest.approx(10)
    )
    assert ray["wavelength"] == 1 and ray["wavelength_um"] == pytest.approx(0.55)
    formats = ["UncompressedFullData", "CompressedBasicData", "CompressedFullData"]
    pair = ""
    for index, fmt in enumerate(formats):
        pair = f"paths{index}.ZRD"
        trace = await call(
            "nsc_ray_trace",
            rays=128,
            split=False,
            ignoreErrors=False,
            saveZrd=True,
            zrdFile=pair,
            zrdFormat=fmt,
        )
        assert (
            trace["saved_zrd"]
            and trace["zrd_format"] == fmt
            and Path(trace["zrd_path"]) == root / pair
        )
        read = await call("zrd_read", filePath=str(root / pair), maxRays=129)
        assert not read["truncated"] and read["rays_scanned"] == 128
        assert read["hit_object_counts"] == {"1": 64, "2": 128, "3": 64}
        assert read["status_counts"] == {"Parent": 128, "Terminated": 128}
        for source in (1, 3):
            flux = sum(
                r["segments"][-1]["intensity"]
                for r in read["rays"]
                if r["segments"][0]["hit_object"] == source
            )
            assert flux == pytest.approx(1.0 if source == 1 else 2.0)
    before = (root / pair).read_bytes()
    await invalid("nsc_ray_trace", saveZrd=True, zrdFile=pair)
    await invalid("nsc_ray_trace", saveZrd=True, zrdFile="../bad.ZRD")
    assert (root / pair).read_bytes() == before
    await invalid("nsc_detector_viewer", objectNumber=2, filter="O1")
    await invalid("nsc_detector_viewer", objectNumber=2, zrdFile="missing.ZRD")
    await invalid("nsc_detector_viewer", objectNumber=2, zrdFile=pair, filter="O2")

    async def grid_sum(**args: Any) -> float:
        result = await call("nsc_detector_viewer", objectNumber=2, **args)
        grid = result["grids"][0]
        assert grid["shape"] == [16, 16] and not grid["rgb"] and not grid["truncated"]
        return math.fsum(grid["values"])

    coherent = await grid_sum(dataType="CoherentIrradiance")
    datasets = {}
    for quantity in (
        "coherentReal",
        "coherentImaginary",
        "coherentAmplitude",
        "coherentPower",
        "coherentPhaseDegrees",
    ):
        datasets[quantity] = (await call("nsc_detector_data", objectNumber=2, quantity=quantity))[
            "values"
        ]
    powers = datasets["coherentPower"]
    assert sum(powers) == pytest.approx(3.0) and coherent == pytest.approx(400 * sum(powers))
    pixel = powers.index(max(powers))
    for quantity, values in datasets.items():
        value = await call("nsc_detector_pixel", objectNumber=2, pixel=pixel + 1, quantity=quantity)
        assert value["value"] == pytest.approx(values[pixel])
    assert datasets["coherentAmplitude"][pixel] ** 2 == pytest.approx(powers[pixel])
    # No in-memory detector energy: results must come from the selected database.
    await call("nsc_clear_detectors", objectNumber=2)
    assert (await call("nsc_detector_pixel", objectNumber=2, pixel=0))["value"] == 0.0
    totals = [await grid_sum(zrdFile=pair, filter=expr) for expr in ("H2", "O1", "O3")]
    assert totals == pytest.approx([1200, 400, 800])
    await invalid("nsc_geometric_mtf", objectNumber=1, zrdFile=pair, maximumFrequency=0.75)
    await invalid("nsc_geometric_mtf", objectNumber=2, zrdFile=pair, maximumFrequency=-1.0)
    await invalid(
        "nsc_geometric_mtf", objectNumber=2, zrdFile=pair, maximumFrequency=0.75, filter="H1"
    )
    mtf = []
    for expr in ("H2", "O1"):
        result = await call(
            "nsc_geometric_mtf", objectNumber=2, zrdFile=pair, maximumFrequency=0.75, filter=expr
        )
        assert result["filter"] == expr and result["zrd_file"] == pair
        assert len(result["frequency"]) == 300 and result["frequency"][-1] == 0.75
        assert result["tangential"][0] == result["sagittal"][0] == 1.0
        mtf.append(result["sagittal"])
    assert max(abs(a - b) for a, b in zip(*mtf, strict=True)) > 0.25
    assert (await call("nsc_detector_pixel", objectNumber=2, pixel=0))["value"] == 0.0
    assert (root / pair).read_bytes() == before
    await call("nsc_add_object", objectType="StandardLens")
    await call("nsc_set_object", objectNumber=4, zPosition=5.0, material="N-BK7")

    async def faces() -> list[dict[str, Any]]:
        return [
            await call("nsc_get_face_properties", objectNumber=4, faceNumber=i) for i in range(3)
        ]

    original = await faces()
    assert (
        original[1]["editable"] and original[1]["coating"] == original[1]["scatter_model"] == "None"
    )
    await invalid("nsc_get_face_properties", objectNumber=1, faceNumber=0)
    await invalid("nsc_get_face_properties", objectNumber=4, faceNumber=3)
    await invalid("nsc_set_face_properties", objectNumber=4, faceNumber=1, coating="NotACoating")
    assert await faces() == original
    front = await call("nsc_set_face_properties", objectNumber=4, faceNumber=1, coating="AR")
    assert front == {**original[1], "coating": "AR"} and await faces() == [
        original[0],
        front,
        original[2],
    ]
    await call("nsc_ray_trace", rays=128, split=False, usePolarization=True, ignoreErrors=False)
    transmitted = (await call("nsc_detector_pixel", objectNumber=2, pixel=0))["value"]
    assert 0 < transmitted <= 3.00001
    await call("nsc_set_face_properties", objectNumber=4, faceNumber=1, coating="None")
    assert await faces() == original
    await call("new_system", sequential=False)
    await call("nsc_set_object", objectNumber=1, objectType="SourcePoint")
    await parameters(call, 1, {2: 128, 3: 1.0, 6: 4.0})
    await call("nsc_add_object", objectType="DetectorColor")
    await call("nsc_set_object", objectNumber=2, zPosition=10.0, material="ABSORB")
    await parameters(call, 2, {1: 4.0, 2: 4.0, 3: 16, 4: 16})
    await call("nsc_ray_trace", rays=128, split=False, ignoreErrors=False)
    rgb = (await call("nsc_detector_viewer", objectNumber=2, showAs="TrueColor"))["grids"][0]
    assert rgb["rgb"] and rgb["shape"] == [16, 16] and len(rgb["values"]) == 256
    assert all(len(c) == 3 for c in rgb["values"]) and max(c[1] for c in rgb["values"]) > 0
    bb = {"temperatureK": 5000.0, "spectrumCount": 20, "wavelengthFrom": 0.4, "wavelengthTo": 0.7}
    spectrum = await call(
        "nsc_set_source_spectrum", objectNumber=1, mode="BlackBodySpectrum", settings=bb
    )
    assert spectrum["settings"]["IsValid"] and spectrum["mode"] == "BlackBodySpectrum"
    assert all(spectrum["settings"][k[0].upper() + k[1:]] == v for k, v in bb.items())
    await invalid("nsc_set_source_spectrum", objectNumber=1, mode="SystemWavelengths", settings=bb)
    assert spectrum == await call("nsc_get_source_spectrum", objectNumber=1)
    return {
        "nsc_list_object_types": {
            **{key: len(kinds[key]) for key in ("sources", "detectors", "objects")},
            "rgb_cells": len(rgb["values"]),
            "temperature_k": spectrum["settings"]["TemperatureK"],
        },
        "nsc_single_ray_trace": {
            "segments": 2,
            "hit_object": end["hit_object"],
            "status": end["status"],
            "end": end["position"],
            "wavelength_um": ray["wavelength_um"],
        },
        "nsc_geometric_mtf": {
            "endpoint": result["frequency"][-1],
            "samples": len(mtf[0]),
            "sagittal_endpoints": [curve[-1] for curve in mtf],
            "paired_zrd_formats": formats,
            "viewer_sums": totals,
            "coherent_power": sum(powers),
        },
        "nsc_get_face_properties": {
            "faces": [f["face_number"] for f in original],
            "scatter_model": original[1]["scatter_model"],
            "editable": original[1]["editable"],
        },
        "nsc_set_face_properties": {
            "coating": front["coating"],
            "unchanged_neighbors": 2,
            "restored": True,
            "transmitted_power": transmitted,
        },
    }
