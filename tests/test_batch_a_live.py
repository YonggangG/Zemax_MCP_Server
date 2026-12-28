"""Serial opt-in only. Compare native text against the full-grid width path."""

from __future__ import annotations

import hashlib
import math
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import pytest

from zemax_mcp.zos.real_backend import RealZOSBackend
from zemax_mcp.zos.subsystems.review import identity
from zemax_mcp.zos.subsystems.snapshots import scratch

pytestmark = [
    pytest.mark.live_zemax,
    pytest.mark.skipif(os.getenv("ZEMAX_MCP_LIVE") != "1", reason="requires standalone license"),
]


def _reference(s: Any, api: Any, wave: int, size: int, path: Path) -> dict[str, float]:
    window = s.Analyses.New_HuygensPsf()
    try:
        k = window.GetSettings().__implementation__
        k.Reset()
        k.Field.SetFieldNumber(2)
        k.Wavelength.SetWavelengthNumber(wave)
        k.Configuration = s.MCE.CurrentConfiguration
        k.Type = type(k.Type).Linear
        k.Rotation = type(k.Rotation).Rotate_0
        k.Normalize = True
        k.UseCentroid = False
        k.UsePolarization = False
        k.ImageDelta = 0.25
        k.ImageSampleSize = k.PupilSampleSize = getattr(
            api.Analysis.SampleSizes, f"S_{size}x{size}"
        )
        assert k.Field.GetFieldNumber() == 2 and k.Wavelength.GetWavelengthNumber() == wave
        window.ApplyAndWaitForCompletion()
        results = window.GetResults()
        results.GetTextFile(str(path))
        text = path.read_text("utf16")
        assert any(unit in text.lower() for unit in ("micron", "micrometer", "µm", "μm"))
        rows = [line.split() for line in text.splitlines() if len(line.split()) == size]
        assert len(rows) == size, "unrecognized native Huygens report"
        image = np.asarray(rows, dtype=float)[::-1]
        grid = results.GetDataGrid(0)
        y, x = map(int, np.unravel_index(image.argmax(), image.shape))
        assert image[y, x] == pytest.approx(1.0, abs=1e-5)
        assert grid.Values[y, x] == pytest.approx(image[y, x], abs=1e-5)
        out = {"peakXUm": float(grid.X(x)), "peakYUm": float(grid.Y(y))}
        for axis, line, i, step in (("X", image[y, :], x, grid.Dx), ("Y", image[:, x], y, grid.Dy)):
            # Independent bracket search and interpolation on the printed matrix.
            mask = line > image[y, x] / 2
            left = int(np.flatnonzero(~mask[:i])[-1])
            right = i + int(np.flatnonzero(~mask[i:])[0])
            lo = np.interp(image[y, x] / 2, line[left : left + 2], [left, left + 1])
            hi = np.interp(image[y, x] / 2, line[right : right - 2 : -1], [right, right - 1])
            out[f"fwhm{axis}Um"] = float((hi - lo) * step)
        return out
    finally:
        window.Close()


def test_camera_batch_a() -> None:
    with TemporaryDirectory(prefix="camera-batch-a-") as folder:
        b = RealZOSBackend()
        b.connect("standalone")
        try:
            assert b._ownership.name == "OWNED"
            app = b._application
            assert app is not None and app.IsValidLicenseForAPI
            original = (
                Path(app.SamplesDir) / "Sequential/Objectives/Double Gauss 28 degree field.zos"
            )
            path = Path(folder) / "scratch.zos"
            fingerprint = hashlib.sha256(original.read_bytes()).hexdigest()
            shutil.copyfile(original, path)
            b.open_file(str(path))
            s = b._system
            assert s is not None and Path(s.SystemFile) == path
            before = identity(s)
            count = s.Analyses.NumberOfAnalyses
            waves = s.SystemData.Wavelengths
            wave = next(
                i
                for i in range(1, waves.NumberOfWavelengths + 1)
                if not waves.GetWavelength(i).IsPrimary
            )
            print(app.LicenseStatus, fingerprint, before, "field=2", wave)
            try:
                check = b.dispatch(
                    "verify_spec",
                    spec={
                        "camera": {"pixelPitchUm": 2},
                        "requirements": [{"metric": "efl", "id": "f", "min": 0}],
                    },
                )
                assert check["cameraChecklist"]["derived"]["nyquistCyclesPerMm"] == 250
                assert check["verdict"] == "PASS"
                audit = b.dispatch(
                    "design_audit",
                    policy={
                        "dfm": {
                            "maxDiameterToCenter": 50,
                            "maxSemiDiameterToRadius": 0.95,
                            "minEdgeMarginMm": 0.1,
                            "maxAirGapMm": 100,
                        }
                    },
                )
                checks = audit["checks"]
                assert {
                    "hemisphere",
                    "sagDomain",
                    "diameterToCenter",
                    "edgeMargin",
                    "excessGap",
                } <= {row["id"] for row in checks if row["measured"] is not None}
                for row in checks:
                    if row["id"] != "sagDomain":
                        continue
                    i = row["surface"]
                    r = s.LDE.GetSurfaceAt(i)
                    h = r.SemiDiameter
                    radius = abs(r.Radius)
                    assert r.Conic == 0 and row["status"] == "PASS"
                    ok, z, _ = s.LDE.GetSag(i, h, 0.0)
                    expected = (
                        0.0
                        if math.isinf(radius)
                        else math.copysign(radius - math.sqrt(radius**2 - h**2), r.Radius)
                    )
                    assert ok and z == pytest.approx(expected, abs=1e-8, rel=1e-7)
                previous: dict[str, Any] | None = None
                for level, size in ((3, 128), (4, 256)):
                    result = b.dispatch(
                        "huygens_psf",
                        field=2,
                        wavelength=wave,
                        pupil_sampling=level,
                        image_sampling=level,
                        include_widths=True,
                        image_delta_um=0.25,
                    )
                    w = result["widths"]
                    print(w)
                    with scratch(s) as copy:
                        ref = _reference(
                            copy, b._api(), wave, size, Path(folder) / f"psf{size}.txt"
                        )
                    print(w, ref)
                    for key, value in ref.items():
                        assert w[key] == pytest.approx(value, rel=1e-4, abs=1e-4)
                    if previous is not None:
                        for key in ("fwhmXUm", "fwhmYUm"):
                            assert w[key] == pytest.approx(previous[key], rel=0.05)
                    previous = w
            finally:
                assert before == identity(s) and s.Analyses.NumberOfAnalyses == count
                assert Path(s.SystemFile) == path
                assert all(
                    hashlib.sha256(f.read_bytes()).hexdigest() == fingerprint
                    for f in (path, original)
                )
        finally:
            b.disconnect(save=False)
    assert not Path(folder).exists()
