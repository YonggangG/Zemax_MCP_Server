"""Offline regression cases for the 26 R1 release and diagnostic boundary."""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
from mcp.types import CallToolResult

from zemax_mcp.diagnostic_errors import explain
from zemax_mcp.errors import BackendError, ConnectionError, DiscoveryError, SessionError
from zemax_mcp.server import create_server
from zemax_mcp.zos.discovery import discover_installation
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems import camera26 as cam
from zemax_mcp.zos.subsystems import enterprise as ent


def test_versioned_discovery(tmp_path: Path) -> None:
    for label in ["2025 R2.1", "2026 R1.04", "2026 R1.9", "2026 R1.10", "2027 R1.1 dev"]:
        p = tmp_path / ("Ansys Zemax OpticStudio " + label)
        p.mkdir()
        for f in ("ZOSAPI.dll", "ZOSAPI_Interfaces.dll"):
            (p / f).touch()
    found = discover_installation(env={"PROGRAMFILES": str(tmp_path)}, registry_reader=lambda: ())
    assert found.install_dir.name.endswith("2026 R1.10")


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (BackendError("a", "install the images extra for PNG output"), "DEPENDENCY"),
        (
            BackendError("a", "native operation did not stop; verify session before retrying"),
            "TIMEOUT",
        ),
        (BackendError("a", "set ZEMAX_MCP_ALLOW_DESTRUCTIVE=1 to enable lockdown"), "POLICY"),
        (BackendError("a", "owned standalone system required"), "OWNERSHIP"),
        (ConnectionError("OpticStudio license is not valid for ZOS-API"), "LICENSE"),
        (DiscoveryError("install at secret-location"), "INSTALLATION"),
        (SessionError("multistart is running; stop it before other optical operations"), "BUSY"),
        (BackendError("a", "rollback failed: secret-token"), "RECOVERY"),
        (BackendError("a", "surface 32 is out of range 0..7"), "INDEX"),
        (BackendError("a", "secret-token"), "BACKEND"),
        (RuntimeError("secret-location"), "INTERNAL"),
        (BackendError("a", "destination already exists"), "OUTPUT_EXISTS"),
        (BackendError("a", "requires a saved, unmodified project"), "PROJECT_REQUIRED"),
    ],
)
def test_diagnostics(exc: Exception, code: str) -> None:
    result = explain(exc)
    assert result[0] == code and "secret-" not in repr(result) and result[2]


class Fake:
    calls = 0

    def dispatch(self, operation: str, **kwargs: Any) -> dict[str, Any]:
        self.calls += 1
        if operation == "get_system":
            return {"test": True}
        if operation == "get_surface":
            raise BackendError(operation, "secret-data")
        raise RuntimeError("secret-failure")


def test_error_boundary_and_recovery(caplog: pytest.LogCaptureFixture) -> None:
    fake = Fake()
    server = create_server(fake)

    async def run() -> None:
        for name, kw in [
            ("set_surface", {"surfaceNumber": 1, "secret-key": True}),
            ("set_surface", {"surfaceNumber": True}),
            ("set_surface", {"radius": 2}),
            ("set_aperture", {"value": math.nan}),
            ("surface_footprint", {"surfaceNumber": 1, "fields": [1, 1]}),
            ("design_metrics", {"metrics": [{"id": "secret-id"}]}),
        ]:
            r = await server.call_tool("zemax_" + name, kw)
            assert isinstance(r, CallToolResult) and r.is_error
            assert r.structured_content["error"]["code"] == "INVALID_ARGUMENT"
            assert "secret-" not in repr(r)
        advertised = {tool.name for tool in await server.list_tools()}
        assert "zemax_eval" not in advertised and "zemax_evaluate_operand" in advertised
        removed = await server.call_tool("zemax_eval", {"code": "secret-code"})
        assert isinstance(removed, CallToolResult) and removed.is_error
        assert removed.structured_content["error"]["code"] == "UNKNOWN_TOOL"
        assert removed.structured_content["error"]["stage"] == "lookup"
        assert "secret-" not in repr(removed)
        assert not fake.calls
        for name, kw, code in [
            ("get_surface", {"surfaceNumber": 2}, "BACKEND"),
            ("get_pupil", {}, "INTERNAL"),
        ]:
            r = await server.call_tool("zemax_" + name, kw)
            assert isinstance(r, CallToolResult) and r.is_error and "secret-" not in repr(r)
            error = r.structured_content["error"]
            assert error["code"] == code and error["stage"] == "execution"
            assert error["reference"] in r.content[0].text  # type: ignore[union-attr]
        result = await server.call_tool("zemax_get_system", {})
        assert isinstance(result, CallToolResult) and not result.is_error
        assert json.loads(result.content[0].text) == {"test": True}  # type: ignore[union-attr]

    asyncio.run(run())
    assert "secret-" not in caplog.text


def test_mtf_does_not_extrapolate() -> None:
    points = [(0.0, 1.0), (20.0, 0.4), (40.0, 0.52), (60.0, 0.1)]
    r = cam._mtf(points, 80.0)
    assert r["atNyquist"] is None and r["atHalfNyquist"] == 0.52
    assert r["mtf50"] == pytest.approx(50 / 3) and r["mtf10"] == 60.0
    with pytest.raises(BackendError):
        cam._mtf(points[::-1], 10.0)


def test_rays_and_vignetting() -> None:
    assert len(cam._pupil(5)) == 81
    r = dict(l=0, m=0.5, n=math.sqrt(0.75), x=3.0, y=-4.0, error_code=0, vignette_code=0)
    assert cam._angle(r)["incidenceDeg"] == pytest.approx(30.0)
    bad = [{**r, "error_code": -1}, {**r, "vignette_code": 2}]
    assert cam._footprint([r, *bad], True)["maxRadiusMm"] == 5.0
    assert cam._footprint(bad, False)["maxRadiusMm"] is None
    assert not cam._angle(bad[0])["valid"]
    with pytest.raises(BackendError):
        cam._pupil(13)


def test_unavailable_api_and_material() -> None:
    system = NS(Mode="Sequential", TheApplication=NS(IsSTARModuleEnabled=False))
    ops = ent.build_operation_map(lambda: system, lambda: None, lambda: ApplicationOwnership.OWNED)
    with pytest.raises(BackendError, match="not enabled"):
        ops["star_status"]()
    with pytest.raises(BackendError, match="unavailable"):
        ops["design_metrics"](metrics=[{"id": "F_number"}])
    dp = NS(
        GetDesignParameterData=lambda _: NS(Name="Test", UnitsShort=None),
        DesignParameterRequiresExtraValue=lambda _: False,
        GetDesignParameterValueWithExtraValue=lambda *_: math.nan,
    )
    assert ent._metric(dp, NS(F_number=1), {"id": "F_number"})["value"] is None
    with pytest.raises(BackendError, match="valid index"):
        ent._material_row(NS(GetRefractiveIndex=lambda *_: 0.0), "SCHOTT", "invalid", 0.55, 20.0)
