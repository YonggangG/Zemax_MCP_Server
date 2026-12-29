"""Owned backend only. Native text exports exist only inside this test fixture."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest

import zemax_mcp
from zemax_mcp.errors import BackendError
from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.review import identity


def reference(s: Any, api: Any, method: str, i: int, w: int, path: Path) -> tuple[float, float]:
    window = s.Analyses.New_FftMtf() if method == "fft" else s.Analyses.New_HuygensMtf()
    try:
        k = window.GetSettings().__implementation__
        k.Reset()
        k.Field.SetFieldNumber(i)
        if w:
            k.Wavelength.SetWavelengthNumber(w)
        else:
            k.Wavelength.UseAllWavelengths()
        k.MaximumFrequency = 100.0
        k.UsePolarization = False
        size = api.Analysis.SampleSizes.S_128x128
        if method == "fft":
            k.SampleSize = size
            k.ShowDiffractionLimit = False
        else:
            k.PupilSampleSize = size
            k.ImageSampleSize = size
            k.ImageDelta = 0.0
            k.Configuration = 1
        assert k.Field.GetFieldNumber() == i and k.Wavelength.GetWavelengthNumber() == w
        window.ApplyAndWaitForCompletion()
        window.GetResults().GetTextFile(str(path))
        lines = path.read_text("utf16").splitlines()
        assert any(
            "Tangential" in line
            and "Sagittal" in line
            and line.index("Tangential") < line.index("Sagittal")
            for line in lines
        )
        rows = [line.split() for line in lines if line.strip().startswith("60.000000")]
        assert len(rows) == 1
        return float(rows[0][1]), float(rows[0][2])
    finally:
        window.Close()


@pytest.mark.live_zemax
@pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license")
def test_review_copy() -> None:
    with TemporaryDirectory(prefix="review-") as root:
        _exercise(Path(root))
    assert not Path(root).exists()


def _exercise(tmp_path: Path) -> None:
    assert (
        Path(zemax_mcp.__file__).resolve().parent
        == Path(__file__).resolve().parents[1] / "src/zemax_mcp"
    )
    b = RealZOSBackend()
    b.connect("standalone")
    assert b._ownership.name == "OWNED"
    try:
        app = b._application
        assert app is not None
        assert app.IsValidLicenseForAPI
        from tests.live_analysis import double_gauss

        original = double_gauss(Path(app.SamplesDir))
        p = tmp_path / ("copy" + original.suffix)
        shutil.copyfile(original, p)
        data = p.read_bytes()
        b.open_file(str(p))
        s = b._system
        assert s is not None
        assert Path(s.SystemFile) == p
        aim = s.SystemData.RayAiming
        aim.RayAiming = aim.RayAiming.Real
        s.MCE.AddConfiguration(False)
        s.MCE.SetCurrentConfiguration(2)
        assert s.MCE.CurrentConfiguration == 2
        before = identity(s)
        n = s.Analyses.NumberOfAnalyses

        def unchanged() -> None:
            assert (
                identity(s) == before
                and n == s.Analyses.NumberOfAnalyses
                and s.MCE.CurrentConfiguration == 2
                and Path(s.SystemFile) == p
                and data == p.read_bytes() == original.read_bytes()
            )

        report = b.dispatch(
            "performance_summary", request={"profile": "detailed", "configurations": [1, 2]}
        )
        unchanged()
        print(
            [
                (v["settings"]["metric"], v["samples"][-1]["value"], v["samples"][-1]["reason"])
                for v in report["metrics"]
            ]
        )
        assert all(
            row["value"] is not None
            for v in report["metrics"]
            if v["settings"]["metric"] != "strehl"
            for row in v["samples"]
        )
        with pytest.raises(BackendError):
            b.dispatch("performance_summary", request={"configurations": [1, 99]})
        unchanged()
        audit = b.dispatch("design_audit", policy={"configuration": 1, "minCenterMm": 100.0})
        unchanged()
        assert audit["context"]["configuration"] == 1
        found = {r["id"] for r in audit["checks"] if r["measured"] is not None}
        print("evaluated checks", sorted(found))
        assert {
            "center",
            "edge",
            "overlap",
            "slope",
            "incidence",
            "clearAperture",
            "focus",
            "afocal",
            "rayFailure",
            "vignetting",
            "airGap",
        } <= found
        assert any(r["id"] == "center" and r["status"] == "FINDING" for r in audit["checks"])
        ref = s.CopySystem()
        assert ref.SystemID != s.SystemID
        try:
            ref.MCE.SetCurrentConfiguration(1)
            errors = []
            for method in ("fft", "huygens"):
                for w in (1, 2, 0):
                    r = {
                        "id": "contrast",
                        "metric": "mtf",
                        "fields": [1, 2, 3],
                        "wavelength": w or "polychromatic",
                        "directions": ["S", "T"],
                        "method": method,
                        "frequency": 60,
                        "frequencyUnit": "cycles/mm",
                        "min": 1.0,
                    }
                    out = b.dispatch(
                        "verify_spec", spec={"configurations": [1], "requirements": [r]}
                    )
                    assert out["verdict"] == "FAIL" and out["complete"]
                    unchanged()
                    rows = out["metrics"][0]["samples"]
                    assert len(rows) == 6
                    for i in (1, 2, 3):
                        t, sag = reference(
                            ref, b._api(), method, i, w, tmp_path / f"{method}{i}{w}.txt"
                        )
                        for direction, value in [("T", t), ("S", sag)]:
                            hits = [
                                v["value"]
                                for v in rows
                                if v["sample"]["field"] == i
                                and v["sample"]["direction"] == direction
                                and v["sample"]["wavelength"] == (w or "polychromatic")
                            ]
                            assert len(hits) == 1
                            errors.append(abs(hits[0] - value))
                            print(method, i, w, direction, hits[0], value)
                            assert errors[-1] < 0.001
            print("comparisons", len(errors), "max delta", max(errors))
        finally:
            ref.Close(False)
        unchanged()
    finally:
        b.disconnect(save=False)
