import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from zemax_mcp.report_html import chart, details, heatmap, render, table
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.design_report import Report
from zemax_mcp.zos.subsystems.report_optics import average_half, crossing, display_curves
from zemax_mcp.zos.subsystems.review import identity


def test_report_safety() -> None:
    bad = "<script>alert(1)</script>"
    graph = chart(bad, {bad: [(0.0, 1.0)]}, scatter=True)
    wave = heatmap({"values": [[None, 0], [1, -1]]}, bad)
    out = render({bad: graph + wave + table([{"a": bad}], "a") + details([bad])}, "UNKNOWN", [])
    assert "<script" not in out and "&lt;script&gt;" in out and "default-src" in out
    assert out.count("<rect ") == 6 and "UNKNOWN" in out
    with pytest.raises(ValidationError):
        Report(filePath="a.html", baselineId="a" * 64)
    with pytest.raises(ValueError):
        chart("x", {"y": [(0, float("nan"))]})


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_generated_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZEMAX_MCP_WORKSPACE", str(tmp_path))
    b = RealZOSBackend()
    b.connect("standalone")
    try:
        assert b._application is not None and b._application.IsValidLicenseForAPI
        c = b.dispatch
        c("set_surface", surface_number=1, radius=52.0, thickness=5.0, material="N-BK7")
        c("add_surface", radius=-52.0, thickness=49.0)
        c("set_aperture", value=6.0)
        c("set_fields", points=[[0, 0], [0, 3], [0, 5]])
        c("set_wavelengths", preset="FdC_Visible")
        c("set_ray_aiming", ray_aiming="Real")
        source = tmp_path / "singlet.zos"
        b.save_file(str(source))
        content = source.read_bytes()
        baseline = c("snapshot")["snapshotId"]
        c("set_surface", surface_number=1, radius=53.0)
        s = b._require_system()
        before = identity(s)
        spec = {"requirements": [{"metric": "efl", "id": "Focal length", "min": 49, "max": 52}]}
        dest = tmp_path / "review.html"
        result = c(
            "design_report",
            request={
                "filePath": str(dest),
                "label": "Illustrative singlet · optical review",
                "spec": spec,
                "baselineId": baseline,
                "tolerance": {
                    "spec": spec,
                    "temperatureC": 20,
                    "table": [{"surface": 1, "halfWidthMm": 0.02}],
                    "runs": 3,
                    "seed": 42,
                    "minimumYield": 0.9,
                },
                "thermal": {
                    "spec": spec,
                    "referenceC": 20,
                    "temperaturesC": [20, 40],
                    "housingPpmPerK": 23,
                    "travelLimitMm": 1,
                },
            },
        )
        print(result["unavailable"], result["nominalVerdict"], result["bytes"])
        html = dest.read_text("utf8")
        assert before == identity(s) and source.read_bytes() == content
        assert len(result["sections"]) == 16 and not result["unavailable"]
        assert html.count("<svg") >= 17 and "data:image/png;base64," not in html
        assert "Z extent" in html and html.count('class="airy"') == 6
        assert html.count('class="viewer"') == html.count("<svg") // 2
        assert "Mean MTF50" in html and result["evaluationFrequency"] > 0
        assert "marginChange" in html and "wilson95" in html and "travelMm" in html
        assert result["nominalVerdict"] == c("verify_spec", spec=spec)["verdict"]
        assert str(tmp_path) not in html and "<script" not in html
    finally:
        b.disconnect(save=False)


def test_thresholds() -> None:
    fast = [(0.0, 1.0), (50.0, 0.5), (100.0, 0.0), (200.0, 0.3)]
    slow = [(0.0, 1.0), (200.0, 0.0)]
    assert crossing(fast, 0.2) == pytest.approx(80)
    assert average_half([fast, slow]) == pytest.approx(200 / 3)
    shown, _ = display_curves({"Sagittal": fast, "Tangential": slow})
    assert shown["Tangential"][-1] == pytest.approx((160, 0.2))
    assert shown["Sagittal"][-1] == pytest.approx((160, 0.18))
    assert average_half([slow, [(0.0, 1.0), (10.0, 0.6)]]) is None
    assert "not reached" in display_curves({"Sagittal": fast[:2]})[1]
