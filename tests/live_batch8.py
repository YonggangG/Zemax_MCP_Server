"""Direct TDE round trips and independent native report checks on a copied lens."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tests.live_analysis import load_double_gauss


def _compare(data: dict[str, Any], path: Path, count: int) -> None:
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw.startswith(b"\xff\xfe") else "utf-8-sig")
    assert "End of Run." in text
    assert data["criterion_metadata"]["SamplingSetting"] == data["criterion_sampling"]
    assert data["thickness_compensator"]["Surface"] == 11
    mc = text.split("Monte Carlo Analysis:")[1]
    assert f"Number of trials: {count}" in mc
    rows = re.findall(
        r"^\s*(\d+)\s+([-+.\deE]+)\s+[-+.\deE]+\s+Thickness\s+11:\s+([-+.\deE]+)\s*$", mc, re.M
    )
    assert len(rows) == len(data["trials"]) == data["monte_carlo_runs"] == count
    for (i, value, comp), trial in zip(rows, data["trials"], strict=True):
        assert trial["trial"] == int(i)
        assert trial["criterion"] == pytest.approx(float(value), abs=5.1e-9)
        assert trial["compensator"] == pytest.approx(float(comp), abs=5.1e-5)


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    before = await call("tolerance_wizard")
    assert before["number_of_operands"] > 2
    old = await call("tde_summary")
    params = dict(operandType="TTHI", param1=1, param2=2, minimum=-0.02, maximum=0.07)
    for invalid in ({"operandType": "TRAD"}, {"param1": -1}, {"minimum": 0.09}):
        with pytest.raises(RuntimeError):
            await call("add_tolerance_operand", **(params | invalid))
    assert await call("tde_summary") == old
    last = await call("add_tolerance_operand", **params)
    assert last["row"] == old["number_of_operands"] + 1
    await call("remove_tolerance_operand", row=last["row"], expectedType="TTHI")
    added = await call("add_tolerance_operand", insertAt=2, **params)
    assert added["operand_type"] == "TTHI" and added["row"] == 2 and "param3" not in added
    key = dict(row=2, expectedType="TTHI")
    changed = await call(
        "set_tolerance_operand",
        **key,
        param1=2,
        param2=3,
        minimum=-0.04,
        maximum=0.09,
        ignore=True,
        doNotAdjust=True,
    )
    assert changed["ignore"] and changed["do_not_adjust"]
    assert (changed["minimum"], changed["maximum"]) == (-0.04, 0.09)
    modified = await call("tde_summary")
    assert modified["operands"][1]["param2"] == 3
    with pytest.raises(RuntimeError):
        await call("set_tolerance_operand", **key, maximum=-0.05)
    with pytest.raises(RuntimeError):
        await call("remove_tolerance_operand", row=1, expectedType="TTHI")
    assert await call("tde_summary") == modified
    file, backup = root / "inputs.tol", root / "backup.tol"
    saved = await call("save_tolerance_file", filePath=str(file))
    assert file.stat().st_size == saved["size_bytes"] > 0
    with pytest.raises(RuntimeError):
        await call("save_tolerance_file", filePath=str(file))
    removed = await call("remove_tolerance_operand", **key)
    assert await call("tde_summary") == old
    load = dict(filePath=str(file), backupPath=str(backup))
    with pytest.raises(RuntimeError):
        await call("load_tolerance_file", **load, confirmReplace=False)
    assert not backup.exists()
    loaded = await call("load_tolerance_file", **load, confirmReplace=True)
    assert backup.stat().st_size > 0 and await call("tde_summary") == modified
    restored = await call("set_tolerance_operand", **key, ignore=True)
    assert restored == changed
    await call("remove_tolerance_operand", **key)
    assert await call("tde_summary") == old
    with pytest.raises(RuntimeError):
        await call("quick_sensitivity", maxOperands=51)
    quick = await call("quick_sensitivity", maxOperands=4, timeoutSeconds=60)
    scores = [x["max_abs_change"] for x in quick["ranked"]]
    assert (
        len(scores) == 4 < quick["operand_count"]
        and scores == sorted(scores, reverse=True)
        and min(scores) > 0
    )
    assert (
        quick["compensation"] == "ParaxialFocus"
        and quick["monte_carlo_runs"] == 0
        and quick["nominal"] > 0
    )
    assert not list(root.glob("*.ztd"))
    first = root / "spot.ztd"
    with pytest.raises(RuntimeError):
        await call("run_tolerancing", tolDataFile=str(first))
    captures = []
    for criterion, sampling, count in [("RMSSpotRadius", 3, 2), ("RMSWavefront", 2, 3)]:
        options = {"tolDataFile": str(first)} if count == 2 else {}
        run = await call(
            "run_tolerancing",
            criterion=criterion,
            criterionSampling=sampling,
            monteCarloRuns=count,
            saveTolDataFile=True,
            saveReport=True,
            timeoutSeconds=60,
            **options,
        )
        path = Path(run["tol_data_file"])
        report = Path(run["result_filename"])
        assert (
            path.parent == report.parent == root
            and path.stat().st_size == run["tol_data_bytes"] > 0
        )
        assert (
            run["succeeded"]
            and run["criterion"] == criterion
            and run["criterion_sampling"] == sampling
        )
        assert (path == first) == (count == 2)
        captures.append((path, report, criterion, sampling, count))
    with pytest.raises(RuntimeError):
        await call("run_tolerancing", saveTolDataFile=True, tolDataFile=str(first))
    with pytest.raises(RuntimeError):
        await call("read_tolerance_data", filePath=str(root / "missing.ztd"))
    measured = []
    for path, report, criterion, sampling, count in captures:
        data = await call("read_tolerance_data", filePath=str(path), maxOperands=2)
        _compare(data, report, count)
        assert data["criterion"] == criterion and data["criterion_sampling"] == sampling
        assert len(data["ranked"]) == 2 and data["operand_count"] == quick["operand_count"]
        measured.append(
            {
                k: data[k]
                for k in (
                    "criterion",
                    "criterion_units",
                    "criterion_sampling",
                    "monte_carlo_runs",
                    "nominal",
                    "trials",
                    "compensation",
                    "thickness_compensator",
                )
            }
        )
    assert await call("tde_summary") == old
    return {
        "add_tolerance_operand": {
            "type": added["operand_type"],
            "inserted_row": added["row"],
            "appended_row": last["row"],
            "invalid_unchanged": True,
        },
        "set_tolerance_operand": {
            k: changed[k]
            for k in ("minimum", "maximum", "param1", "param2", "ignore", "do_not_adjust")
        },
        "remove_tolerance_operand": {**removed, "adjacent_unchanged": True},
        "save_tolerance_file": {"size_bytes": saved["size_bytes"], "scratch_verified": True},
        "load_tolerance_file": {
            "restored_count": loaded["number_of_operands"],
            "backup_bytes": backup.stat().st_size,
            "rows_match": True,
        },
        "quick_sensitivity": {
            "criterion": quick["criterion"],
            "nominal": quick["nominal"],
            "compensation": quick["compensation"],
            "ranked_changes": scores,
            "operand_count": quick["operand_count"],
        },
        "read_tolerance_data": {
            "runs": measured,
            "native_report_match": True,
            "explicit_selection": True,
        },
    }
