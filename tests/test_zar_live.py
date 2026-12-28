"""Opt-in archive round trip through a dedicated standalone MCP process."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def _round_trip(root: Path, suffix: str) -> dict[str, Any]:
    source = root / ("original" + suffix)
    archive = root / "backup.zar"
    output = root / "restored"
    title = "ZAR round trip"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "zemax_mcp", "serve"],
        env={**os.environ, "ZEMAX_MCP_CONNECTION_MODE": "standalone"},
    )
    async with Client(params, read_timeout_seconds=150) as client:

        async def call(name: str, **kwargs: Any) -> dict[str, Any]:
            result = await client.call_tool("zemax_" + name, kwargs)
            assert not result.is_error, (name, result.content)
            data = json.loads(result.content[0].text)  # type: ignore[union-attr]
            assert isinstance(data, dict)
            return data

        names = {spec.name for spec in (await client.list_tools()).tools}
        assert {"zemax_create_zar", "zemax_restore_zar"} <= names
        await call("connect", mode="standalone")
        try:
            await call("set_surface", surfaceNumber=1, radius=42.5, thickness=6.25)
            await call("set_title_notes", title=title)
            await call("save_file", filePath=str(source))
            original = source.read_bytes()
            created = await call(
                "create_zar", filePath=str(archive), useDataCompression=suffix == ".zos"
            )
            assert archive.stat().st_size == created["size_bytes"] > 0
            assert Path(created["archive_path"]) == archive
            from zemax_mcp.zos.subsystems.redaction import _archive, _redact

            snapshot = archive.read_bytes()
            clean = root / "clean.zar"
            report = await call(
                "redact_license", source=str(archive), destination=str(clean), trusted=True
            )
            assert report["native_restore_verified"] and archive.read_bytes() == snapshot
            name, raw, end = _archive(snapshot)
            rewritten = clean.read_bytes()
            new_name, masked, new_end = _archive(rewritten)
            assert name == new_name and snapshot[end:] == rewritten[new_end:]
            assert masked == _redact(raw) and masked != raw
            if suffix == ".zmx":
                copy = root / "clean.zmx"
                report = await call("redact_license", source=str(source), destination=str(copy))
                assert report["changed"] and copy.read_bytes() == _redact(original)
                await call("open_file", filePath=str(copy))
                assert (await call("get_surface", surfaceNumber=1))["radius"] == 42.5
                await call("open_file", filePath=str(source))
            restored = await call("restore_zar", filePath=str(clean), outputFolder=str(output))
            assert source.read_bytes() == original
            assert Path((await call("get_system"))["file"]) == source
            assert (await call("get_title_notes"))["title"] == title
            assert restored["archive_file_count"] > 0 and restored["project_directory"]
            lens = Path(restored["lens_paths"][0])
            assert lens.resolve().parent == output and lens.is_file()
            files = [p for p in output.rglob("*") if p.is_file()]
            assert all(p.resolve().is_relative_to(output) for p in files)
            assert len(files) >= restored["archive_file_count"]
            await call("open_file", filePath=str(lens))
            assert Path((await call("get_system"))["file"]) == lens
            assert (await call("get_title_notes"))["title"] == title
            surface = await call("get_surface", surfaceNumber=1)
            assert surface["radius"] == pytest.approx(42.5)
            assert surface["thickness"] == pytest.approx(6.25)
        finally:
            await call("disconnect", save=False)
            assert not (await call("status"))["connected"]
    return {
        "source": suffix,
        "zemax_create_zar": {
            "size_bytes": created["size_bytes"],
            "source_unchanged": True,
            "compression": created["use_data_compression"],
        },
        "project_files": len(files),
        "zemax_restore_zar": {
            "file_count": restored["archive_file_count"],
            "original_still_active": True,
            "restored_title": title,
            "radius": surface["radius"],
            "thickness": surface["thickness"],
        },
        "disconnected": True,
    }


@pytest.mark.live_zemax
@pytest.mark.parametrize("suffix", [".zos", ".zmx"])
def test_archive_round_trip(suffix: str) -> None:
    if os.environ.get("ZEMAX_MCP_LIVE") != "1":
        pytest.skip("set ZEMAX_MCP_LIVE=1 for the standalone archive test")
    with TemporaryDirectory(prefix="zemax-zar-") as temporary:
        root = Path(temporary).resolve()
        result = asyncio.run(_round_trip(root, suffix))
    assert not root.exists()
    result["temporary_files_removed"] = True
    print(json.dumps(result, sort_keys=True))
