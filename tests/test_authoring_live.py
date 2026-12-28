"""Opt-in serial native comparison with a cell-by-cell standalone model."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

import zemax_mcp
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.authoring_models import Template
from zemax_mcp.zos.subsystems.candidates import loaded
from zemax_mcp.zos.subsystems.review import coordinates, measure
from zemax_mcp.zos.subsystems.review_models import Measurement
from zemax_mcp.zos.subsystems.snapshots import compare


@pytest.mark.live_zemax
@pytest.mark.skipif(
    os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires authorized standalone license"
)
def test_native_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Path(zemax_mcp.__file__).resolve().parent == Path("src/zemax_mcp").resolve()
    with TemporaryDirectory(prefix="authoring-") as folder:
        monkeypatch.setenv("ZEMAX_MCP_WORKSPACE", folder)
        b = RealZOSBackend()
        b.connect("standalone")
        try:
            assert b.ownership == ApplicationOwnership.OWNED
            assert b._application is not None and b._application.IsValidLicenseForAPI
            v = b._snapshots
            call = b.dispatch
            source = v.source()
            call("set_system_units", lens_units="Millimeters")
            call("set_aperture", value=6.0)
            call(
                "set_wavelengths",
                wavelengths=[
                    {"wavelength": w, "weight": k}
                    for w, k in [(0.48613, 1), (0.58756, 2), (0.65627, 1)]
                ],
                primary_wavelength=2,
            )
            call(
                "set_fields",
                fields=[{"x": 0, "y": 0}, {"x": 0, "y": 3}],
                field_type="Angle",
                normalization="Radial",
                vignetting="clear",
            )
            call("add_material_catalog", catalog_name="SCHOTT")
            call("set_surface", surface_number=1, radius=52.0, thickness=5.0, material="N-BK7")
            call("add_surface", radius=-52.0, thickness=49.0)
            call("set_ray_aiming", ray_aiming="Real")
            original = Path(folder) / "source.zos"
            b.save_file(str(original))
            original_bytes = original.read_bytes()
            c = coordinates(source)
            efl = call("get_first_order_data")["efl"]
            bfl = measure(source, b._api, c, Measurement(metric="bfl"), 1, 2)["value"]
            chief = call("batch_ray_trace", rays=[[0, 0, 0, 0], [0, 1, 0, 0]], wavelength=2)[
                "results"
            ]
            binding = v.binding(source)
            p = Template(name="singlet", rayAiming="Real").prescription().model_dump()
            preview = call("apply_prescription", prescription=p)
            assert v.store.ids() == [] and v.binding(source) == binding
            result = call(
                "apply_prescription",
                prescription=p,
                apply=True,
                confirmation=preview["confirmation"],
            )
            with loaded(v, result["candidateId"]) as candidate:
                assert compare(v.capture(source), v.capture(candidate))["count"] == 0
            evidence = result["performance"]
            assert evidence["eflMm"] == pytest.approx(efl, abs=1e-8)
            assert evidence["bflMm"] == pytest.approx(bfl, abs=1e-8)
            for field, ray in zip(evidence["fields"], chief, strict=True):
                assert field["chiefYMm"] == pytest.approx(ray["y"], abs=1e-8)
            for name in ("singlet", "achromat", "triplet"):
                t = {"name": name, "scale": 1.25, "rayAiming": "Off"}
                token = call("load_template", template=t)["confirmation"]
                key = call("load_template", template=t, apply=True, confirmation=token)[
                    "candidateId"
                ]
                with loaded(v, key) as candidate:
                    assert coordinates(candidate)["aiming"] == "Off"
            p["surfaces"][1]["radius"] = 1e20
            assert (
                call("apply_prescription", prescription=p)["prescription"]["surfaces"][1]["radius"]
                == 1e20
            )
            assert v.binding(source) == binding
            call("set_surface", surface_number=1, thickness=5.25)
            binding = v.binding(source)
            rows = [
                {"operandType": "EFFL", "int2": 2, "target": 50.0, "weight": 1.0},
                {"operandType": "CTVA", "int1": 1, "target": 0.0, "weight": 0.0},
                {
                    "operandType": "REAY",
                    "int1": 3,
                    "int2": 1,
                    "data1": 0,
                    "data2": 1,
                    "data3": 0,
                    "data4": 0,
                    "target": 2.0,
                    "weight": 1.0,
                },
            ]
            token = call("add_operands", operands=rows)["confirmation"]
            batch = call("add_operands", operands=rows, apply=True, confirmation=token)
            assert source.NeedsSave and v.binding(source) == binding
            for row in rows:
                call(
                    "add_operand",
                    operand_type=row["operandType"],
                    **{k: x for k, x in row.items() if k != "operandType"},
                )
            merit = call("merit_value")["merit_value"]
            assert batch["merit"] == pytest.approx(merit, abs=1e-9)
            with loaded(v, batch["candidateId"]) as candidate:
                assert compare(v.capture(source), v.capture(candidate))["count"] == 0
                assert candidate.MFE.CalculateMeritFunction() == pytest.approx(merit, abs=1e-9)
            assert original.read_bytes() == original_bytes
        finally:
            b.disconnect(save=False)
