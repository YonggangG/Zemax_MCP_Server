"""Live editor and catalog checks for a fresh, caller-owned standalone system."""

from __future__ import annotations

from math import isclose
from pathlib import Path
from typing import Any


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    root = root.resolve()
    assert root.is_dir() and not any(root.iterdir())

    initial = await call("get_configuration")
    assert initial["number_of_configurations"] == initial["current_configuration"] == 1
    facts["get_configuration"] = {"initial_count": initial["number_of_configurations"]}

    resized = await call("set_number_of_configurations", numberOfConfigurations=2)
    pair = await call("get_configuration")
    assert pair["number_of_configurations"] == resized["number_of_configurations"] == 2
    facts["set_number_of_configurations"] = {"count": pair["number_of_configurations"]}

    appended = await call("mce_add_config", withPickups=False)
    state = await call("get_configuration")
    assert state["number_of_configurations"] == appended["number_of_configurations"] == 3
    facts["mce_add_config"] = {"count": state["number_of_configurations"]}

    before = (await call("mce_summary"))["number_of_operands"]
    added = await call("add_configuration_operand", operandType="THIC", param1=1)
    row = added["row"]
    assert row == before + 1
    thicknesses = [4.0, 5.5, 7.0]
    for config, thickness in enumerate(thicknesses, 1):
        cell = await call(
            "set_configuration_operand_value",
            operandRow=row,
            configurationNumber=config,
            value=thickness,
        )
        assert cell["value"] == thickness
    readback = await call("get_configuration_operands", startRow=row, endRow=row)
    (thic,) = readback["operands"]
    assert readback["number_of_operands"] == thic["row"] == row
    assert thic["operand_type"] == "THIC" and thic["param1"] == 1
    assert [c["value"] for c in thic["cells"]] == thicknesses
    facts["add_configuration_operand"] = {"row": row, "type": thic["operand_type"]}
    facts["set_configuration_operand_value"] = {"verified_cells": len(thic["cells"])}
    facts["get_configuration_operands"] = {"row": row, "surface": thic["param1"]}

    curvatures = [0.01, 0.02, 0.03]
    legacy = await call("mce_add_operand", operandType="CRVT", param1=1, values=curvatures)
    summary = await call("mce_summary")
    curv = summary["operands"][-1]
    assert summary["number_of_operands"] == curv["row"] == legacy["row"] == row + 1
    assert curv["operand_type"] == "CRVT" and curv["param1"] == 1
    assert [c["value"] for c in curv["cells"]] == curvatures
    assert summary["operands"][-2] == thic
    facts["mce_add_operand"] = {"row": curv["row"], "type": curv["operand_type"]}
    facts["mce_summary"] = {"rows": len(summary["operands"]), "configs": len(curv["cells"])}

    deleted = await call("delete_configuration_operand", row=curv["row"])
    remaining = await call("get_configuration_operands")
    assert deleted["deleted"] and remaining["number_of_operands"] == row
    assert remaining["operands"] == summary["operands"][:-1]
    facts["delete_configuration_operand"] = {"remaining": remaining["number_of_operands"]}

    for config in (2, 1):
        selected = await call("set_current_configuration", configurationNumber=config)
        active = await call("get_configuration")
        assert active["current_configuration"] == selected["current_configuration"] == config
    facts["set_current_configuration"] = {"switched_to": 2, "restored": 1}

    # Collapse to the selected configuration so CalculateMeritFunction won't insert
    # automatic CONF rows and renumber the operands under test.
    assert (await call("get_surface", surfaceNumber=1))["thickness"] == thicknesses[0]
    await call("set_number_of_configurations", numberOfConfigurations=1)
    assert (await call("get_configuration"))["number_of_configurations"] == 1
    # Keep the file round trip independent of native MCE-generated CONF rows.
    await call("new_system", sequential=True)
    await call("set_surface", surfaceNumber=1, thickness=thicknesses[0])
    baseline = await call("get_merit_function", includeValues=False)
    operand = await call("add_operand", operandType="CTVA", int1=1, target=10.0, weight=1.0)
    merit_row = operand["row"]
    assert merit_row == baseline["number_of_operands"] + 1
    merit = (await call("merit_value"))["merit_value"]
    assert isclose(merit, 10.0 - thicknesses[0])
    saved = await call(
        "get_merit_function", includeValues=True, startRow=merit_row, endRow=merit_row
    )
    (ctva,) = saved["operands"]
    assert ctva["operand_type"] == "CTVA" and ctva["int1"] == 1
    assert ctva["target"] == 10.0 and ctva["weight"] == 1.0
    assert isclose(ctva["value"], thicknesses[0])
    facts["add_operand"] = {"row": merit_row, "type": ctva["operand_type"]}
    facts["get_merit_function"] = {"target": ctva["target"], "value": ctva["value"]}
    facts["merit_value"] = {"value": merit}

    mf = root / "editors.MF"
    written = await call("save_merit_function_file", filePath=str(mf))
    assert written["saved"] and mf.is_file() and mf.stat().st_size > 0
    facts["save_merit_function_file"] = {"bytes": mf.stat().st_size}
    removed = await call("remove_operand", row=merit_row)
    changed = await call("get_merit_function", includeValues=False)
    assert removed["removed"] and changed["number_of_operands"] == baseline["number_of_operands"]
    assert [item["operand_type"] for item in changed["operands"]] == [
        item["operand_type"] for item in baseline["operands"]
    ]
    facts["remove_operand"] = {"remaining": changed["number_of_operands"]}
    loaded = await call("load_merit_function_file", filePath=str(mf))
    assert loaded["loaded"] and isclose((await call("merit_value"))["merit_value"], merit)
    restored = await call("get_merit_function", includeValues=True)
    assert restored["number_of_operands"] == merit_row and restored["operands"][-1] == ctva
    facts["load_merit_function_file"] = {"restored_row": merit_row, "merit": merit}

    listing = await call("get_glass_catalogs")
    assert listing["count"] == len(listing["catalogs"])
    assert any(name.upper() == "SCHOTT" for name in listing["catalogs"])
    facts["get_glass_catalogs"] = {"count": listing["count"], "schott": True}
    source = await call("get_glasses", catalogs="SCHOTT")
    assert source["count"] == len(source["glasses"]) > 0
    assert all(g["catalog"].upper() == "SCHOTT" for g in source["glasses"])
    facts["get_glasses"] = {"count": source["count"]}

    # Compare both the filtered response and the exported NM records to the source.
    bounds = {"ndMin": 1.516, "ndMax": 1.518}
    expected = sorted(
        g["name"]
        for g in source["glasses"]
        if g["nd"] is not None and bounds["ndMin"] <= g["nd"] <= bounds["ndMax"]
    )
    assert "N-BK7" in expected and len(expected) < source["count"]
    filtered = await call("filter_glasses", catalogs="SCHOTT", **bounds)
    assert filtered["count"] == len(expected)
    assert sorted(g["name"] for g in filtered["glasses"]) == expected
    facts["filter_glasses"] = {"matches": filtered["count"], **bounds}
    exported = await call(
        "export_glass_catalog",
        catalogName="EditorSubset",
        sourceCatalogs="SCHOTT",
        outputDirectory=str(root),
        overwrite=False,
        **bounds,
    )
    agf = root / "EditorSubset.AGF"
    assert Path(exported["path"]).resolve() == agf and agf.is_file()
    assert agf.stat().st_size == exported["bytes"] > 0
    lines = agf.read_text(encoding="latin-1").splitlines()
    assert sorted(line.split()[1] for line in lines if line.startswith("NM ")) == expected
    assert exported["count"] == len(expected)
    facts["export_glass_catalog"] = {"records": exported["count"], "bytes": exported["bytes"]}
    return facts
