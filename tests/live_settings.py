"""Live settings, sequential editor and XDAT checks on a fresh standalone system."""

from __future__ import annotations

from math import isclose
from pathlib import Path
from typing import Any


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    facts: dict[str, Any] = {}

    async def round_trip(setting: str, expected: dict[str, Any], **kwargs: Any) -> None:
        setter, getter = f"set_{setting}", f"get_{setting}"
        written = await call(setter, **kwargs)
        read = await call(getter)
        for name, result in ((setter, written), (getter, read)):
            observed = {key: result[key] for key in expected}
            assert observed == expected, (name, observed)
            facts[name] = observed

    # In a blank system the stop is the entrance pupil. Check its size before
    # adding any clear-aperture margin or changing the prescription.
    aperture = await call("set_aperture", apertureType="EPD", value=12.0)
    assert aperture["type"] == "EntrancePupilDiameter" and aperture["value"] == 12.0
    initial = await call("lde_summary")
    count = initial["number_of_surfaces"]
    stop = initial["surfaces"][initial["stop_surface"]]
    assert len(initial["surfaces"]) == count and stop["is_stop"]
    assert isclose(stop["semi_diameter"], 6.0)
    facts["set_aperture"] = {"epd": aperture["value"], "stop_radius": stop["semi_diameter"]}
    facts["lde_summary"] = {"surfaces": count, "stop": initial["stop_surface"]}

    await round_trip("afocal_mode", {"afocal_mode": True}, afocalMode=True)
    await round_trip("mtf_units", {"mtf_units": "CyclesPerMilliradian"}, mtfUnits="cycles/mrad")
    await call("set_afocal_mode", afocalMode=False)
    assert (await call("get_afocal_mode"))["afocal_mode"] is False
    await round_trip(
        "apodization", {"type": "Gaussian", "factor": 0.5}, apodizationType="Gaussian", factor=0.5
    )
    await round_trip("clear_semi_diameter_margin", {"margin": 0.25}, margin=0.25)
    await round_trip("ray_aiming", {"ray_aiming": "Real"}, rayAiming="Real")

    sized_fields = await call("set_number_of_fields", numberOfFields=2)
    sized_waves = await call("set_number_of_wavelengths", numberOfWavelengths=3)
    sized = await call(
        "get_system", includeSurfaces=False, includeFields=True, includeWavelengths=True
    )
    assert len(sized_fields["fields"]) == len(sized["fields"]) == 2
    assert len(sized_waves["wavelengths"]) == len(sized["wavelengths"]) == 3
    facts["set_number_of_fields"] = {"count": len(sized["fields"])}
    facts["set_number_of_wavelengths"] = {"count": len(sized["wavelengths"])}

    fields = [{"x": 0.0, "y": 0.0, "weight": 1.0}, {"x": 0.0, "y": 3.0, "weight": 0.5}]
    waves = [
        {"wavelength": 0.486, "weight": 1.0},
        {"wavelength": 0.588, "weight": 2.0},
        {"wavelength": 0.656, "weight": 1.0},
    ]
    angles = await call("set_fields", fieldType="Angle", fields=fields)
    spectrum = await call("set_wavelengths", wavelengths=waves, primaryWavelength=2)
    system = await call(
        "get_system", includeSurfaces=False, includeFields=True, includeWavelengths=True
    )
    assert angles["field_type"] == "Angle" and angles["fields"] == system["fields"]
    zero_vignetting = dict.fromkeys(("vdx", "vdy", "vcx", "vcy", "van"), 0.0)
    assert system["fields"] == [dict(row, **zero_vignetting) for row in fields]
    assert spectrum["primary_wavelength"] == 2
    assert spectrum["wavelengths"] == system["wavelengths"] == waves
    facts["set_fields"] = {"type": angles["field_type"], "edge_y": system["fields"][1]["y"]}
    facts["set_wavelengths"] = {
        "primary": spectrum["primary_wavelength"],
        "primary_um": system["wavelengths"][1]["wavelength"],
    }

    index = count - 1  # Insert before the image, leaving the original stop in place.
    inserted = await call("lde_insert_surface", position=index)
    expanded = await call("lde_summary")
    assert inserted["surface_number"] == index and expanded["number_of_surfaces"] == count + 1
    assert expanded["surfaces"][index]["type"] == "Standard"
    facts["lde_insert_surface"] = {"surface": index, "surfaces": expanded["number_of_surfaces"]}
    edited = await call(
        "lde_set_surface", surface=index, radius=50.0, thickness=4.0, comment="Live LDE"
    )
    row = await call("get_surface", surfaceNumber=index)
    assert edited["radius"] == row["radius"] == 50.0
    assert edited["thickness"] == row["thickness"] == 4.0
    assert edited["comment"] == row["comment"] == "Live LDE"
    facts["lde_set_surface"] = {"radius": row["radius"], "thickness": row["thickness"]}

    variable = await call("set_variable", surface=index, cell="thickness")
    solves = (await call("get_surface_solves", surfaceNumber=index))["solves"]
    assert variable["solve"] == solves["thickness"]["solve"] == "Variable"
    facts["set_variable"] = {"thickness": solves["thickness"]["solve"]}
    fixed = await call(
        "set_surface_solve", surfaceNumber=index, property="thickness", solveType="Fixed"
    )
    solves = (await call("get_surface_solves", surfaceNumber=index))["solves"]
    assert fixed["solve"] == solves["thickness"]["solve"] == "Fixed"
    facts["set_surface_solve"] = {"thickness": fixed["solve"]}
    facts["get_surface_solves"] = {"thickness": solves["thickness"]["solve"], "count": len(solves)}

    types = (await call("list_surface_types"))["surface_types"]
    assert {"Standard", "EvenAspheric", "Data"} <= set(types)
    facts["list_surface_types"] = {"count": len(types)}
    changed = await call("set_surface_type", surfaceNumber=index, surfaceType="Data")
    data_row = (await call("lde_summary"))["surfaces"][index]
    assert changed["type"] == data_row["type"] == "Data"
    facts["set_surface_type"] = {"surface": index, "type": data_row["type"]}
    written = await call(
        "set_extra_data",
        surfaceNumber=index,
        values=[{"parameter": 1, "value": 2.5}, {"parameter": 2, "value": -1.25}],
    )
    read = await call("get_extra_data", surfaceNumber=index, startParameter=1, endParameter=2)
    assert written["values"] == read["values"] == {"1": 2.5, "2": -1.25}
    facts["set_extra_data"] = {"surface": index, "count": len(written["values"])}
    facts["get_extra_data"] = {"values": read["values"]}

    asphere = await call(
        "set_aspheric_surface", surfaceNumber=index, conic=-0.5, alpha1=1e-4, alpha2=2e-6
    )
    check = await call("get_aspheric_surface", surfaceNumber=index)
    for result in (asphere, check):
        assert result["type"] == "EvenAspheric" and result["conic"] == -0.5
        assert isclose(result["coefficients"]["alpha1"], 1e-4)
        assert isclose(result["coefficients"]["alpha2"], 2e-6)
    facts["set_aspheric_surface"] = {"type": asphere["type"], "conic": asphere["conic"]}
    facts["get_aspheric_surface"] = {"alpha1": check["coefficients"]["alpha1"]}
    # Par2 on an even asphere is the fourth-order coefficient (alpha2).
    parameter = await call("set_surface_parameter", surfaceNumber=index, parameter=2, value=-3e-6)
    updated = await call("get_aspheric_surface", surfaceNumber=index)
    assert isclose(parameter["value"], -3e-6)
    assert isclose(updated["coefficients"]["alpha2"], -3e-6)
    facts["set_surface_parameter"] = {"parameter": 2, "alpha2": updated["coefficients"]["alpha2"]}

    removed = await call("remove_surface", surfaceNumber=index)
    final = await call("lde_summary")
    assert removed["removed"] and removed["surface_number"] == index
    assert final["number_of_surfaces"] == count and final["stop_surface"] == initial["stop_surface"]
    facts["remove_surface"] = {"surface": index, "surfaces": final["number_of_surfaces"]}
    return facts
