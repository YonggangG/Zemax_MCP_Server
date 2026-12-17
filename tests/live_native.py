"""Native runs on a fresh disposable lens for each search, including output validation."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pytest

from tests.live_analysis import load_double_gauss


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    await load_double_gauss(call, root)
    gap = (await call("get_surface", surfaceNumber=11))["thickness"]
    await call("set_surface", surfaceNumber=11, thickness=gap + 1)
    before = (await call("spot_diagram", field=1, wavelength=2))["spots"][0]["rms_radius"]
    focus = await call("quick_focus", criterion="SpotSizeRadial", useCentroid=True)
    after = (await call("spot_diagram", field=1, wavelength=2))["spots"][0]["rms_radius"]
    assert focus["succeeded"] and 0 < after < before, (focus, before, after)
    assert (await call("get_surface", surfaceNumber=11))["thickness"] != gap + 1
    facts["quick_focus"] = {"rms_before": before, "rms_after": after}
    runs: list[tuple[str, dict[str, Any]]] = [
        ("optimize", {"cycles": 1}),
        ("hammer", {"timeoutSeconds": 15, "targetRuntimeMinutes": 0.05}),
        ("global_search", {"timeoutSeconds": 5, "solutionsToSave": 10}),
    ]
    for name, options in runs:
        await load_double_gauss(call, root)
        await call("optimization_wizard", addBoundaryConstraints=False, rings=2)
        variables = await call("get_variables")
        n = variables["number_of_variables"]
        assert n == len(variables["variables"]) > 0
        v = variables["variables"][0]
        assert v["column"] == "Radius" and v["value"] == pytest.approx(
            (await call("get_surface", surfaceNumber=v["surface_number"]))["radius"]
        )
        facts["get_variables"] = {"count": n, "first_column": v["column"]}
        initial = (await call("merit_value"))["merit_value"]
        run = await call(name, cores=1, **options)
        final = (await call("merit_value"))["merit_value"]
        assert 0 < final <= initial and math.isfinite(initial), (name, initial, final)
        assert run["initial_merit_function"] == pytest.approx(initial)
        observed = {"before": initial, "after": final}
        if name == "global_search":
            # The global engine normally runs indefinitely. Require the bounded
            # stop to leave actual usable solutions, not just a timeout status.
            assert run["systems"] > 0 and not run["running"], run
            assert (run["run_status"] == "Completed" and run["succeeded"]) or (
                run["run_status"] == "TimedOut" and run["stopped_at_limit"]
            ), run
            merits = run["saved_merit_functions"]
            assert merits and all(math.isfinite(x) for x in merits) and min(merits) <= initial
            saved = sorted(root.glob("GLOPT_*.zos"))
            assert len(saved) == 10 and all(p.stat().st_size > 0 for p in saved)
            await call("open_file", filePath=str(saved[0]))
            reopened = (await call("merit_value"))["merit_value"]
            assert math.isfinite(reopened) and 0 < reopened <= initial * 1.0001
            observed.update(
                systems=run["systems"],
                native_status=run["run_status"],
                stopped_at_limit=run["stopped_at_limit"],
                solutions=len(saved),
                reopened_merit=reopened,
            )
        else:
            assert (
                run["succeeded"]
                and final < initial
                and run["final_merit_function"] == pytest.approx(final)
            ), run
            if name == "hammer":
                assert run["run_status"] == "Completed" and run["systems"] > 0, run
                observed["systems"] = run["systems"]
            else:
                assert run["variables"] == n and run["targets"] > 0
                observed["targets"] = run["targets"]
        facts[name] = observed
    await load_double_gauss(call, root)
    wizard = await call("tolerance_wizard")
    tde = await call("tde_summary")
    count = tde["number_of_operands"]
    assert (
        wizard["wizard_applied"]
        and count == wizard["number_of_operands"] == len(tde["operands"]) > 2
    )
    kinds = {r["operand_type"] for r in tde["operands"]}
    assert "COMP" in kinds and any(
        r["minimum"] < r["maximum"]
        for r in tde["operands"]
        if r["minimum_used"] and r["maximum_used"]
    )
    facts["tolerance_wizard"] = {"operands": count}
    facts["tde_summary"] = {"types": sorted(kinds), "operands": count}
    run = await call("run_tolerancing", monteCarloRuns=2, timeoutSeconds=60, saveReport=True)
    assert run["run_status"] == "Completed" and run["succeeded"], run
    report = Path(run["result_filename"]).resolve()
    assert report.parent == root and report.is_file()
    raw = report.read_bytes()
    text = raw.decode(
        "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", errors="replace"
    )
    mc = text.split("Monte Carlo Analysis:")[-1]
    assert re.search(r"Number of trials:\s*2\b", mc) and "End of Run." in mc
    trials = re.findall(r"^\s*[12]\s+([-+.eE0-9]+)\s+[-+.eE0-9]+\s*$", mc, re.M)
    assert len(trials) == 2 and all(0 < float(x) < math.inf for x in trials), trials
    facts["run_tolerancing"] = {
        "completed_trials": len(trials),
        "criterion_values": list(map(float, trials)),
    }
    return facts
