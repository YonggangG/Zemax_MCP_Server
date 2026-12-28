"""Local stdio smoke test; never connect to a running MCP instance."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def smoke(tmp: Path) -> None:
    command = (
        "import pathlib,zemax_mcp,runpy; "
        "assert pathlib.Path(zemax_mcp.__file__).resolve().parent=="
        "pathlib.Path('src/zemax_mcp').resolve(); "
        "runpy.run_module('zemax_mcp',run_name='__main__')"
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-c", command, "serve"],
        env={**os.environ, "ZEMAX_MCP_CONNECTION_MODE": "standalone"},
    )
    async with Client(params, read_timeout_seconds=150) as client:

        async def call(name: str, **kwargs: Any) -> Any:
            reply = await client.call_tool("zemax_" + name, kwargs)
            assert not reply.is_error, name
            return json.loads(reply.content[0].text)  # type: ignore[union-attr]

        assert "zemax_review" in {v.name for v in (await client.list_prompts()).prompts}
        assert "zemax_design_audit" in {v.name for v in (await client.list_tools()).tools}
        await call("connect", mode="standalone")
        assert (await call("status"))["ownership"] == "owned"
        try:
            info = await call("info")
            assert info["edition"] not in ("Unknown", "Invalid")
            p = tmp / "copy.zos"
            shutil.copyfile(
                Path(info["samples_dir"])
                / "Sequential/Objectives/Double Gauss 28 degree field.zos",
                p,
            )
            original = p.read_bytes()
            await call("open_file", filePath=str(p))
            await call("set_ray_aiming", rayAiming="Real")
            before = await call("get_system")
            config = await call("get_configuration")
            a = await call("performance_summary", request={"metrics": ["efl"]})
            assert 99 < a["metrics"][0]["samples"][0]["value"] < 100
            assert (await call("design_audit"))["checks"]
            result = await call(
                "verify_spec",
                spec={
                    "schemaVersion": "1.0",
                    "requirements": [
                        {
                            "id": "contrast",
                            "metric": "mtf",
                            "method": "fft",
                            "frequency": 60,
                            "frequencyUnit": "cycles/mm",
                            "directions": ["S", "T"],
                            "fields": [1, 2, 3],
                            "wavelength": "polychromatic",
                            "min": 0.30,
                        },
                        {
                            "id": "eff",
                            "metric": "operand",
                            "operand": {"operandType": "EFFL"},
                            "min": 99,
                        },
                        {"id": "unknown", "metric": "unknown", "min": 0},
                    ],
                },
            )
            assert result["verdict"] == "FAIL" and not result["complete"]
            assert [v["verdict"] for v in result["requirements"]] == ["FAIL", "PASS", "UNKNOWN"]
            assert (
                before == await call("get_system")
                and config == await call("get_configuration")
                and p.read_bytes() == original
            )
        finally:
            await call("disconnect", save=False)


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_stdio() -> None:
    with TemporaryDirectory(prefix="review-") as root:
        _exercise(Path(root))
    assert not Path(root).exists()


def _exercise(tmp_path: Path) -> None:
    asyncio.run(smoke(tmp_path))
