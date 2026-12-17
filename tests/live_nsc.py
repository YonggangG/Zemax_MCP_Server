"""Exercise the NSC editor and detector tools on the caller's disposable blank system."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    """Build and trace an unsaved, narrow-cone point source and an absorbing detector."""
    facts: dict[str, Any] = {}

    async def mode() -> str:
        system = await call(
            "get_system", includeSurfaces=False, includeFields=False, includeWavelengths=False
        )
        return str(system["mode"])

    assert await mode() == "Sequential"
    converted = await call("nsc_convert_to_nonsequential")
    assert converted["converted"] is True and converted["mode"] == "NonSequential"
    assert await mode() == "NonSequential"
    facts["nsc_convert_to_nonsequential"] = {"mode": converted["mode"]}

    blank = await call("nsc_summary")
    assert blank["number_of_objects"] == 1 and blank["objects"][0]["type"] == "NullObject"
    source = await call(
        "nsc_set_object", objectNumber=1, objectType="SourcePoint", comment="source"
    )
    assert source["type"] == "SourcePoint"
    added = await call("nsc_add_object", objectType="DetectorRectangle", comment="receiver")
    assert added["object_number"] == 2
    detector = await call("nsc_get_object", objectNumber=2)
    assert detector["type"] == "DetectorRectangle" and detector["comment"] == "receiver"
    facts["nsc_add_object"] = {"object_number": 2, "type": detector["type"]}

    inserted = await call("nsc_insert_object", objectNumber=2, objectType="NullObject")
    assert inserted["object_number"] == 2
    rows = await call("nsc_summary")
    types = [obj["type"] for obj in rows["objects"]]
    assert rows["number_of_objects"] == 3 and types == [
        "SourcePoint",
        "NullObject",
        "DetectorRectangle",
    ]
    assert rows["objects"][2]["comment"] == "receiver"
    facts["nsc_insert_object"] = {"inserted": 2, "detector_after_insert": 3}
    facts["nsc_summary"] = {"types": types}
    removed = await call("nsc_remove_object", objectNumber=2)
    assert removed["removed"] is True
    rows = await call("nsc_summary")
    assert rows["number_of_objects"] == 2
    assert [obj["comment"] for obj in rows["objects"]] == ["source", "receiver"]
    facts["nsc_remove_object"] = {"remaining": rows["number_of_objects"]}

    placed = await call("nsc_set_object", objectNumber=2, zPosition=10.0, material="ABSORB")
    detector = await call("nsc_get_object", objectNumber=2)
    assert detector["position"]["z"] == placed["position"]["z"] == 10.0
    assert detector["type"] == "DetectorRectangle" and detector["material"] == "ABSORB"
    facts["nsc_set_object"] = {"z": detector["position"]["z"], "material": detector["material"]}
    facts["nsc_get_object"] = {"type": detector["type"], "object_number": detector["object_number"]}

    # Source: analysis rays, power, cone half-angle. Detector: half-widths and pixel counts.
    for number, params in ((1, {2: 512, 3: 1.25, 6: 5.0}), (2, {1: 4.0, 2: 4.0, 3: 8, 4: 8})):
        for parameter, value in params.items():
            written = await call(
                "nsc_set_object_parameter", objectNumber=number, parameter=parameter, value=value
            )
            read = await call("nsc_get_object_parameter", objectNumber=number, parameter=parameter)
            assert written["value"] == read["value"] == value, (number, parameter, read["value"])
    facts["nsc_set_object_parameter"] = {"verified_parameters": 7, "source_power": 1.25}

    trace = await call(
        "nsc_ray_trace",
        rays=256,
        split=False,
        scatter=False,
        usePolarization=False,
        clearDetectors=True,
        ignoreErrors=False,
    )
    assert trace["completed"] is True and trace["bounded_sources"] == 1
    assert trace["ray_count_limit"] == 256 and trace["detectors_cleared"] is True
    restored = await call("nsc_get_object_parameter", objectNumber=1, parameter=2)
    assert restored["value"] == 512
    facts["nsc_get_object_parameter"] = {"restored_analysis_rays": restored["value"]}
    facts["nsc_ray_trace"] = {
        "ray_limit": trace["ray_count_limit"],
        "sources": trace["bounded_sources"],
    }

    data = await call("nsc_detector_data", objectNumber=2, quantity="incoherentFlux", maxValues=64)
    assert data["shape"] == [8, 8] and not data["truncated"]
    assert len(data["values"]) == data["statistics"]["count"] == data["total_values"] == 64
    assert all(math.isfinite(value) and value >= 0 for value in data["values"])
    power = math.fsum(data["values"])
    assert math.isclose(power, 1.25, rel_tol=1e-6), power
    assert math.isclose(power, data["statistics"]["sum"], rel_tol=1e-9)
    facts["nsc_detector_data"] = {"shape": data["shape"], "power": power}
    total = await call("nsc_detector_pixel", objectNumber=2, pixel=0, quantity="incoherentFlux")
    assert math.isclose(total["value"], power, rel_tol=1e-6), (total["value"], power)
    facts["nsc_detector_pixel"] = {"pixel": 0, "power": total["value"]}

    cleared = await call("nsc_clear_detectors", objectNumber=2)
    assert cleared["cleared"] is True
    empty = await call("nsc_detector_data", objectNumber=2, maxValues=0)
    assert empty["total_values"] == 64 and empty["values"] == []
    assert empty["statistics"]["min"] == empty["statistics"]["max"] == 0.0
    assert (await call("nsc_detector_pixel", objectNumber=2, pixel=0))["value"] == 0.0
    facts["nsc_clear_detectors"] = {"object_number": 2, "power_after": empty["statistics"]["sum"]}

    converted = await call("nsc_convert_to_sequential", firstObject=1, lastObject=2)
    assert converted["converted"] is True and converted["mode"] == "Sequential"
    assert await mode() == "Sequential"
    facts["nsc_convert_to_sequential"] = {"mode": converted["mode"]}
    return facts
