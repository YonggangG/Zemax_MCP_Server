"""End-to-end certification against generated, unsaved standalone systems only."""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def _exercise() -> dict[str, Any]:
    result: dict[str, Any] = {}
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "zemax_mcp", "serve"],
        env={**os.environ, "ZEMAX_MCP_CONNECTION_MODE": "standalone"},
    )
    async with Client(server, read_timeout_seconds=120) as client:

        async def call(name: str, **args: Any) -> dict[str, Any]:
            reply = await client.call_tool("zemax_" + name, args)
            assert not reply.is_error, (name, reply.content)
            data = json.loads(reply.content[0].text)  # type: ignore[union-attr]
            assert isinstance(data, dict)
            return data

        async def rows() -> list[dict[str, Any]]:
            data = await call("get_merit_function")
            return list(data["operands"])

        async def poll(*, progress: bool = False) -> dict[str, Any]:
            async with asyncio.timeout(30):
                while True:
                    status = await call("multistart_status")
                    if not status["running"] or (progress and status["trials_completed"] > 0):
                        return status
                    await asyncio.sleep(0.015)

        await call("connect", mode="standalone")
        try:
            info = await call("info")
            assert info["mode"] == "standalone" and info["mode_is_sequential"]
            assert info["ownership"] == "owned" and info["opticstudio_version"]
            assert not any("serial" in key.lower() for key in info)
            result["zemax_info"] = {
                k: info[k] for k in ("mode", "ownership", "opticstudio_version")
            }
            help_data = await call("operand_help", operandType="effl")
            assert (
                help_data["operand_type"] == "EFFL"
                and "focal length" in help_data["description"].lower()
            )
            assert "int2" in help_data["parameters"]
            result["zemax_operand_help"] = {"mnemonic": "EFFL", "wave_parameter": "int2"}
            search = await call(
                "search_operands", query="focal length", category="first_order", maxResults=2
            )
            names = [row["operand_type"] for row in search["results"]]
            assert "EFFL" in names and 1 <= len(names) <= 2
            result["zemax_search_operands"] = {"matches": names}
            await call("set_aperture", apertureType="EPD", value=10.0)
            await call("set_surface", surfaceNumber=1, thickness=4.0, radius=50, material="N-BK7")
            await call("add_surface", radius=-50, thickness=44)
            await call("set_fields", fields=[{"x": 0, "y": 0}, {"x": 0, "y": 3}])
            legacy = await call("merit_wizard", optimizationGoal="RMS_Spot")
            initial_rows = await rows()
            assert len(initial_rows) == legacy["number_of_operands"] > 1
            assert {"TRCX", "TRCY"} <= {r["operand_type"] for r in initial_rows}
            result["zemax_merit_wizard"] = {"spot_rows": len(initial_rows)}
            wizard = await call(
                "optimization_wizard",
                criterion="RMSWavefront",
                clearExisting=False,
                addBoundaryConstraints=False,
                rings=2,
                arms=6,
            )
            appended = await rows()
            assert len(appended) == wizard["number_of_operands"] > len(initial_rows)
            assert [r["operand_type"] for r in appended[: len(initial_rows)]] == [
                r["operand_type"] for r in initial_rows
            ]
            assert any(r["operand_type"].startswith("OPD") for r in appended[len(initial_rows) :])
            result["zemax_optimization_wizard"] = {
                "wavefront_rows_added": len(appended) - len(initial_rows)
            }
            await call("set_number_of_configurations", numberOfConfigurations=2)
            forbes = await call("forbes_merit_function", operandType="OPDC", rings=3, arms=6)
            built = await rows()
            assert sum(r["operand_type"] == "CONF" for r in built) == 2
            samples = [r for r in built if r["operand_type"] == "OPDC"]
            assert len(samples) == forbes["opd_count"] > 3
            assert all(r["int2"] == 1 for r in samples)
            assert any(r["data2"] == 1 for r in samples)
            assert sum(r["weight"] for r in samples) == pytest.approx(1)
            assert sum(
                r["weight"] * (r["data3"] ** 2 + r["data4"] ** 2) for r in samples
            ) == pytest.approx(0.5)
            merit = (await call("merit_value"))["merit_value"]
            assert math.isfinite(merit) and merit > 0, merit
            result["zemax_forbes_merit_function"] = {
                "opdc_rows": len(samples),
                "configurations": 2,
                "weight_sum": forbes["weight_sum"],
                "merit": merit,
            }
            await call("new_system", sequential=True)
            await call("set_surface", surfaceNumber=1, thickness=4.0, radius=50, material="N-BK7")
            await call("add_surface", radius=-50, thickness=44)
            await call(
                "set_surface_solve",
                surfaceNumber=1,
                property="material",
                solveType="MaterialSubstitute",
                catalog="SCHOTT",
            )
            await call(
                "set_surface_solve", surfaceNumber=1, property="thickness", solveType="Variable"
            )
            await call("add_operand", operandType="CTVA", int1=1, target=10.0, weight=1.0)
            assert (await call("merit_value"))["merit_value"] == pytest.approx(6)
            await call(
                "set_variable_constraints",
                constraints=[{"variableNumber": 1, "constraint": "MinAndMax", "min": 2, "max": 7}],
            )
            v = (await call("get_variables"))["variables"][0]
            assert (v["column"], v["minimum"], v["maximum"]) == ("Thickness", 2, 7)
            result["zemax_set_variable_constraints"] = {"column": v["column"], "bounds": [2, 7]}
            lm = await call("constrained_optimize", maxIterations=12)
            at_bound = (await call("get_surface", surfaceNumber=1))["thickness"]
            assert at_bound == pytest.approx(7) and lm["final_merit"] == pytest.approx(3)
            assert (await call("merit_value"))["merit_value"] == pytest.approx(3)
            result["zemax_constrained_optimize"] = {
                "initial_merit": lm["initial_merit"],
                "final_merit": lm["final_merit"],
                "thickness": at_bound,
            }
            settings = dict(
                initialLmIterations=1,
                lmIterationsPerTrial=3,
                randomizationPercent=20,
                constrainedOnly=True,
                glassSubstitutionProbability=0,
            )
            started = await call("multistart_optimize", maxTrials=10000, **settings)
            assert started["running"]
            running = await poll(progress=True)
            assert running["running"] and running["trials_completed"] > 0, running
            stop = await call("multistart_stop")
            assert stop["state"] == "stopping", stop
            stopped = await poll()
            assert stopped["state"] == "stopped" and stopped["best_merit"] == pytest.approx(3), (
                stopped
            )
            result["zemax_multistart_status"] = {"in_progress": running["trials_completed"]}
            result["zemax_multistart_stop"] = {
                "state": stopped["state"],
                "trials": stopped["total_trials"],
            }
            settings["glassSubstitutionProbability"] = 1
            await call("multistart_optimize", resume=True, maxTrials=2, **settings)
            done = await poll()
            assert done["state"] == "completed" and done["resumed"], done
            assert (
                done["total_trials"] == stopped["total_trials"] + 2 and done["glass_trials"] == 2
            ), done
            surface = await call("get_surface", surfaceNumber=1)
            assert surface["thickness"] == pytest.approx(7) and surface["material"] == "N-BK7"
            result["zemax_multistart_optimize"] = {
                "resumed": True,
                "glass_trials": 2,
                "material_restored": True,
                "best_merit": done["best_merit"],
            }
            await call("add_operand", operandType="CTVA", int1=1, target=4.0, weight=1.0)
            await call("multistart_optimize", resume=True, maxTrials=1, **settings)
            stale = await poll()
            assert stale["state"] == "failed" and "checkpoint" in stale["error"]
            result["zemax_multistart_optimize"]["stale_resume_rejected"] = True
        finally:
            await call("disconnect", save=False)
            assert not (await call("status"))["connected"]
    return result


@pytest.mark.live_zemax
def test_optimization_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    if os.environ.get("ZEMAX_MCP_LIVE") != "1":
        pytest.skip("requires standalone OpticStudio")
    with TemporaryDirectory(prefix="mcp-optimization-") as temporary:
        # Python merit backups use TMPDIR; leave native licensing TEMP/TMP alone.
        monkeypatch.setenv("TMPDIR", temporary)
        results = asyncio.run(_exercise())
        assert len(results) == 11
    assert not Path(temporary).exists()
    evidence = {"tools": results, "disconnected": True, "temporary_files_removed": True}
    print(json.dumps(evidence, sort_keys=True))
    if output := os.environ.get("ZEMAX_TEST_EVIDENCE"):
        with Path(output).open("x", encoding="utf-8") as stream:
            json.dump(evidence, stream, indent=2, sort_keys=True)
            stream.write("\n")
