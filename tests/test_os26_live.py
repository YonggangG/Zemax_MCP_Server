"""Reproduce the 26 R1.04 Enterprise evidence with one isolated stdio server."""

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

from zemax_mcp.version import __version__


async def exercise(root: Path) -> dict[str, Any]:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-m", "zemax_mcp", "serve"],
        env={
            **os.environ,
            "PYTHONUTF8": "1",
            "ZEMAX_MCP_WORKSPACE": str(root),
            "ZEMAX_MCP_CONNECTION_MODE": "standalone",
        },
    )
    tools: dict[str, Any] = {}
    errors: dict[str, str] = {}
    async with Client(params, read_timeout_seconds=120) as client:

        async def call(name: str, **kw: Any) -> dict[str, Any]:
            r = await client.call_tool("zemax_" + name, kw)
            text = r.content[0].text  # type: ignore[union-attr]
            assert not r.is_error, (name, text[:400])
            return dict(json.loads(text))

        async def rejected(name: str, expected_code: str, **kw: Any) -> None:
            r = await client.call_tool("zemax_" + name, kw)
            assert r.is_error and r.structured_content, (name, r.content[0])
            e = r.structured_content["error"]
            text = r.content[0].text  # type: ignore[union-attr]
            assert e["code"] == expected_code and e["hint"] and e["reference"] in text, (name, text)
            assert "secret-" not in text and str(root) not in text and "Traceback" not in text
            errors[name] = e["code"]

        advertised = {t.name for t in (await client.list_tools()).tools}
        assert "zemax_star_material" in advertised
        assert "zemax_eval" not in advertised and "zemax_evaluate_operand" in advertised
        assert len(advertised) == 235
        assert (await call("connect", mode="standalone"))["ownership"] == "owned"
        try:
            await call("new_system", sequential=True)
            await call("set_aperture", value=6.0)
            await call("set_fields", fieldType="Angle", fields=[dict(x=0, y=0), dict(x=0, y=3)])
            await call("set_wavelengths", preset="FdC_Visible")
            await call("set_surface", surfaceNumber=1, material="N-BK7", radius=38.0, thickness=4.0)
            for radius, thick, mat in [
                (-68.0, 3.0, ""),
                (-43.0, 2.0, "N-F2"),
                (43.0, 4.0, ""),
                (65.0, 4.0, "N-BK7"),
                (-36.0, 48.0, ""),
            ]:
                await call("add_surface", radius=radius, thickness=thick, material=mat)
            await call("set_surface", surfaceNumber=3, isStop=True)
            await call("quick_focus")
            p = root / "triplet.zos"
            await call("save_file", filePath=str(p))
            await call("open_file", filePath=str(p))
            source = p.read_bytes()
            before = await call("get_system")
            health = await call("runtime_health")
            assert (
                health["validApiLicense"]
                and health["starEnabled"]
                and health["hasDesignParameters"]
            )
            assert (
                health["serverVersion"] == __version__ and health["edition"] == "EnterpriseEdition"
            )
            assert (
                health["version"][0] == 26
                and not health["needsSave"]
                and health["openAnalyses"] == 0
            )
            assert not any(
                x in json.dumps(health).lower() for x in ("serial", "users", "program files")
            )
            tools["runtime_health"] = health
            q = await call(
                "design_metrics",
                metrics=[
                    {"id": "effective_focal_length"},
                    {"id": "F_number"},
                    {"id": "mtfx_at_spatial_frequency", "extraValue": 10},
                    {"id": "diffraction_encircled_energy_at_radius", "extraValue": 10},
                    {"id": "psf_fwhm_x"},
                ],
            )
            rows = q["metrics"]
            assert q["complete"] and rows[0]["units"] == "mm"
            efl = (await call("get_first_order_data"))["efl"]
            assert abs(efl - 65.303559) < 1e-4 and abs(rows[0]["value"] - efl) < 1e-6
            assert (
                abs(rows[1]["value"] - efl / 6) < 1e-6
                and 0 < rows[2]["value"] < 1
                and 0 < rows[3]["value"] < 1
                and rows[4]["value"] > 0
            )
            tools["design_metrics"] = rows
            # Exercise the complete published ID set in bounded batches. A native
            # unavailable result is not a zero and not evidence of a valid metric.
            from zemax_mcp.zos.subsystems.enterprise import _PARAMETERS

            ids = [
                dict(id=k, extraValue=10) if k.endswith(("_frequency", "_radius")) else dict(id=k)
                for k in _PARAMETERS
            ]
            status = {}
            for j in range(0, len(ids), 8):
                chunk = (await call("design_metrics", metrics=ids[j : j + 8]))["metrics"]
                for record in chunk:
                    assert record["status"] in ("ok", "unavailable")
                    status[record["id"]] = record["status"]
            assert set(status) == set(_PARAMETERS)
            star = await call("star_status")
            assert len(star["surfaces"]) == 6
            assert all(
                not r[k]["applied"] and not r[k]["imported"] and r[k]["points"] == 0
                for r in star["surfaces"]
                for k in ("temperature", "stress", "deformation", "directIndex")
            )
            assert (await call("star_status", surfaceNumber=3))["surfaces"] == [star["surfaces"][2]]
            tools["star_status"] = {
                "surfaces": 6,
                "updateMode": star["updateMode"],
                "loadedFEA": False,
            }
            thermal = await call("star_material", material="N-BK7", temperaturesC=[19, 20, 21, 50])
            cold, ref, hot, _ = thermal["samples"]
            assert abs(ref["indexRelativeToAir"] - 1.5168) < 1e-5
            diff = (hot["indexRelativeToAir"] - cold["indexRelativeToAir"]) / 2
            assert abs(diff - ref["dnDtPerC"]) < 1e-9
            tools["star_material"] = {**ref, "finiteDifferencePerC": diff}
            angles = await call("chief_ray_angles")
            a, b = angles["fields"]
            assert (
                a["valid"]
                and abs(a["incidenceDeg"]) < 1e-7
                and b["valid"]
                and 2 < b["incidenceDeg"] < 4
            )
            ray = await call("ray_trace", hy=1.0, wavelength=2)
            assert math.isclose(
                b["incidenceDeg"], math.degrees(math.acos(abs(ray["n"]))), abs_tol=1e-7
            )
            tools["chief_ray_angles"] = {
                "onAxisDeg": a["incidenceDeg"],
                "edgeDeg": b["incidenceDeg"],
            }
            fp = await call("surface_footprint", surfaceNumber=3, includePoints=True, rings=5)
            first = fp["fields"][0]
            assert first["accepted"] == len(first["pointsXYmm"]) == 81
            marginal = (
                await call(
                    "batch_ray_trace", rays=[[0.0, 0.0, 1.0, 0.0]], wavelength=2, toSurface=3
                )
            )["results"][0]
            assert abs(first["maxRadiusMm"] - abs(marginal["x"])) < 1e-6
            tools["surface_footprint"] = {
                "surface": 3,
                "accepted": first["accepted"],
                "maxRadiusMm": first["maxRadiusMm"],
            }
            sensor = await call("sensor_mtf", pixelPitchUm=5.0)
            t = sensor["fields"][0]["Tangential"]
            v = sensor["fields"][0]["Sagittal"]
            assert sensor["nyquist"] == 100 and 0 < t["atNyquist"] < t["atHalfNyquist"] < 1
            assert 0 < t["mtf50"] < t["mtf10"] and abs(t["atNyquist"] - v["atNyquist"]) < 1e-5
            check = await call(
                "verify_spec",
                spec={
                    "requirements": [
                        dict(
                            metric="mtf",
                            method="fft",
                            frequency=100.0,
                            frequencyUnit="cycles/mm",
                            fields=[1],
                            directions=["T"],
                            wavelength="polychromatic",
                            min=0,
                            id="nyq",
                        )
                    ]
                },
            )
            other = check["requirements"][0]["actual"]
            assert abs(other - t["atNyquist"]) < 0.003
            beyond = await call("sensor_mtf", pixelPitchUm=0.5, fields=[1])
            assert beyond["fields"][0]["Tangential"]["atNyquist"] is None
            tools["sensor_mtf"] = {
                "nyquist": 100,
                "onAxisT": t,
                "specValue": other,
                "outOfBandIsNull": True,
            }
            rms = await call("rms_spectrum", field=2)
            x = rms["wavelengthUm"]
            assert (
                len(x) == len(rms["rmsRadiusUm"]) > 5 and 0.48 < x[0] < 0.49 and 0.65 < x[-1] < 0.66
            )
            assert 0 < rms["minRadiusUm"] < rms["maxRadiusUm"] < 20
            tools["rms_spectrum"] = {k: rms[k] for k in ("field", "minRadiusUm", "maxRadiusUm")}
            tools["rms_spectrum"]["samples"] = len(x)
            spec = await call("focus_spectrum", zones=[0.0, 0.7])
            z0, z1 = spec["curves"]
            assert (
                0 < z0["peakToValleyMm"] < 1
                and z0["shiftMm"] != z1["shiftMm"]
                and len(z0["shiftMm"]) > 10
            )
            tools["focus_spectrum"] = {
                "samples": len(z0["shiftMm"]),
                "peakToValleyMm": [z0["peakToValleyMm"], z1["peakToValleyMm"]],
            }
            grid = await call("geometric_mtf_map", frequency=20, width=4, height=3)
            g = grid["values"]
            assert len(g) == 5 and all(len(r) == 7 for r in g)
            assert all(0 <= x <= 1 for r in g for x in r) and abs(g[0][0] - g[-1][-1]) < 1e-6
            assert abs(g[2][3] - g[0][0]) > 1e-4
            tools["geometric_mtf_map"] = {
                "shape": [5, 7],
                "center": g[2][3],
                "corner": g[0][0],
                "frequency": 20,
            }
            await rejected("get_surface", "INDEX", surfaceNumber=999)
            await rejected("nsc_get_object", "SYSTEM_MODE", objectNumber=1)
            await rejected(
                "set_environment",
                "PRECONDITION",
                temperatureC=21,
                pressureAtm=1,
                adjustIndexToEnvironment=False,
            )
            await rejected(
                "set_surface",
                "INVALID_ARGUMENT",
                surfaceNumber=1,
                radius=100,
                unexpected="secret-lens",
            )
            await rejected("fft_mtf", "INVALID_ARGUMENT")
            await rejected("get_extra_data", "PRECONDITION", surfaceNumber=1)
            await rejected("star_material", "MATERIAL", material="secret-missing")
            await rejected("star_status", "INDEX", surfaceNumber=99)
            await rejected(
                "design_metrics", "INVALID_ARGUMENT", metrics=[dict(id="mtfy_at_spatial_frequency")]
            )
            await rejected("sensor_mtf", "INDEX", pixelPitchUm=5, fields=[3])
            await rejected(
                "create_zprj", "PROJECT_REQUIRED", filePath=str(root / "secret-name.zprj")
            )
            await rejected(
                "generate_critical_rayset", "PRECONDITION", filePath=str(root / "secret-rays.crs")
            )
            await rejected("eval", "UNKNOWN_TOOL", code="secret-no-execution")
            (root / "existing.png").write_bytes(b"keep")
            await rejected("export_layout", "OUTPUT_EXISTS", filePath=str(root / "existing.png"))
            assert (root / "existing.png").read_bytes() == b"keep"
            request = dict(
                spec={"requirements": [dict(metric="efl", id="efl", min=60.0)]},
                temperaturesC=[20, 40],
                housingPpmPerK=23.0,
                travelLimitMm=0.5,
            )
            study = await call("thermal_study", request=request)
            assert study["complete"], study["warnings"]
            eff = [row["fixed"]["requirements"][0]["actual"] for row in study["rows"]]
            assert abs(eff[0] - efl) < 1e-6 and abs(eff[1] - eff[0]) > 1e-6
            assert (
                await call("runtime_health") == health
                and before == await call("get_system")
                and p.read_bytes() == source
            )
            await call(
                "set_surface_aperture",
                surfaceNumber=2,
                apertureType="CircularAperture",
                maximumRadius=1.0,
            )
            clip = (await call("surface_footprint", surfaceNumber=3, fields=[1]))["fields"][0]
            assert (
                0 < clip["accepted"] < 81 and clip["vignettesByCode"]["2"] == 81 - clip["accepted"]
            )
            tools["surface_footprint"]["vignettedAtS2"] = 81 - clip["accepted"]
            await call("open_file", filePath=str(p))
            await call("set_surface", surfaceNumber=2, material="N-F2")
            await rejected("thermal_study", "PRECONDITION", request=request)
            await call("new_system", sequential=False)
            await rejected("chief_ray_angles", "SYSTEM_MODE")
            assert (await call("runtime_health"))["systemMode"] == "NonSequential"
            await call("close_file", save=False)
            await rejected("get_system", "NO_SYSTEM")
        finally:
            released = await call("disconnect", save=False)
            assert released["released"] and not (await call("status"))["connected"]
    return dict(
        version=health["build"],
        designParameterStatus=status,
        tools={"zemax_" + k: v for k, v in tools.items()},
        negative=errors,
        thermalEflMm=eff,
        unchanged=True,
        disconnected=True,
        catalogSize=len(advertised),
    )


@pytest.mark.live_zemax
@pytest.mark.skipif(
    os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone 26 Enterprise + STAR"
)
def test_enterprise_stdio() -> None:
    with TemporaryDirectory(prefix="os26-") as folder:
        root = Path(folder)
        result = asyncio.run(exercise(root))
    assert not root.exists()
    result["temporary_files_removed"] = True
    out = json.dumps(result, allow_nan=False, sort_keys=True, indent=2)
    assert str(root) not in out and "secret-" not in out
    if target := os.getenv("ZEMAX_26_EVIDENCE"):
        with Path(target).open("x", encoding="utf-8", newline="\n") as f:
            f.write(out + "\n")
