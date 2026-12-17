"""Opt-in end-to-end checks for the frozen 97-tool inventory, one owned server per group."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

CHECKLIST: dict[str, list[str]] = json.loads(
    Path(__file__).with_name("live_checklist.json").read_text(encoding="utf-8")
)


async def run_group(group: str, root: Path) -> dict[str, Any]:
    exercise = importlib.import_module(f"tests.live_{group}").exercise
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "zemax_mcp", "serve"],
        env={
            **os.environ,
            "ZEMAX_MCP_CONNECTION_MODE": "standalone",
            "TMPDIR": str(root),
            "PYTHONUTF8": "1",
        },
    )
    called: set[str] = set()
    async with Client(server, read_timeout_seconds=120) as client:

        async def call(name: str, **args: Any) -> dict[str, Any]:
            reply = await client.call_tool("zemax_" + name, args)
            text = reply.content[0].text  # type: ignore[union-attr]
            if reply.is_error:
                raise RuntimeError(f"{name}: {text[:450]}")
            data = json.loads(text)
            assert isinstance(data, dict), name
            called.add(name)
            return data

        advertised = {t.name for t in (await client.list_tools()).tools}
        assert {"zemax_" + name for name in CHECKLIST[group]} <= advertised
        await call("connect", mode="standalone")
        try:
            info = await call("info")
            assert info["mode"] == "standalone" and info["ownership"] == "owned"
            facts = await exercise(call, root)
            assert set(facts) == set(CHECKLIST[group]) <= called
            assert all(isinstance(v, dict) and v for v in facts.values())
            assert (await call("status"))["connected"]
        finally:
            await call("disconnect", save=False)
            assert not (await call("status"))["connected"]
    return {
        "version": info["opticstudio_version"],
        "disconnected": True,
        "tools": {"zemax_" + key: value for key, value in facts.items()},
    }


@pytest.mark.live_zemax
@pytest.mark.parametrize("group", sorted(CHECKLIST))
def test_inventory(group: str) -> None:
    if os.environ.get("ZEMAX_MCP_LIVE") != "1":
        pytest.skip("requires a standalone OpticStudio license")
    with TemporaryDirectory(prefix="zemax-cert-") as temporary:
        root = Path(temporary).resolve()
        result = asyncio.run(run_group(group, root))
    assert not root.exists()
    result["temporary_files_removed"] = True
    payload = json.dumps(result, sort_keys=True, indent=2, allow_nan=False)
    assert str(root).replace("\\", "\\\\") not in payload and ":\\\\" not in payload
    print(group, len(result["tools"]), "passed; disconnected and cleaned up")
    if folder := os.environ.get("ZEMAX_INVENTORY_EVIDENCE"):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        with (out / f"{group}.json").open("x", encoding="utf-8") as f:
            f.write(payload + "\n")
