from __future__ import annotations

import json
import math
from contextlib import nullcontext
from types import SimpleNamespace as NS
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.prompts.workflows import register_prompts
from zemax_mcp.resources.batch_a import register_batch_a_resources
from zemax_mcp.zos.subsystems import review
from zemax_mcp.zos.subsystems.analysis import AnalysisSubsystem
from zemax_mcp.zos.subsystems.audit import Audit, Dfm, Policy
from zemax_mcp.zos.subsystems.batch_a_psf import widths
from zemax_mcp.zos.subsystems.review_models import Camera, Identity, Spec, camera_checklist

RULE = dict(
    id="contrast",
    metric="mtf",
    directions=["T"],
    method="fft",
    frequency=251,
    frequencyUnit="cycles/mm",
    min=0.2,
)
BEFORE = Identity(fingerprint="original", configuration=1, systemId=2, dirty=False)


def test_preflight() -> None:
    legacy = Spec.model_validate({"requirements": [{"id": "e", "metric": "efl", "min": 1}]})
    assert "camera" not in legacy.model_dump() and "dfm" not in Policy().model_dump()
    assert set(camera_checklist(legacy)["missing"]) == {
        "sensorWidthMm",
        "sensorHeightMm",
        "imageCircleMm",
        "pixelPitchUm",
        "conjugates",
        "spectralWeights",
        "frequency",
        "directions.S",
        "directions.T",
        "distortionConvention",
        "focusPolicy",
    }
    spec = Spec.model_validate(
        {
            "requirements": [RULE],
            "camera": {
                "sensorWidthMm": 3,
                "sensorHeightMm": 4,
                "pixelPitchUm": 2,
                "imageCircleMm": 4,
                "spectralWeights": [1, 1],
            },
        }
    )
    check = camera_checklist(spec)
    assert check["derived"] == {
        "sensorDiagonalMm": 5,
        "nyquistCyclesPerMm": 250,
        "radialCoverageMarginMm": -0.5,
    }
    assert len(check["advisories"]) == 2 and "contrast.directions.S" in check["missing"]
    assert "verdict" not in check
    functions: dict[str, Any] = {}
    server = NS(
        prompt=lambda name, **kw: lambda fn: functions.setdefault(name, fn),
        resource=lambda uri, **kw: lambda fn: functions.setdefault(uri, fn),
    )
    register_batch_a_resources(server)
    register_prompts(server)
    text = functions["zemax_review"](spec.model_dump_json())
    assert "250.0" in text and "zemax://review/camera" in text
    assert "Stop before analysis" in functions["zemax_review"]("bad")
    assert "spec.camera" in json.loads(functions["zemax://review/camera"]())
    assert "REAY" in json.loads(functions["zemax://review/operands"]())["reviewOperands"]


@pytest.mark.parametrize(
    "bad",
    [{"pixelPitchUm": v} for v in [0, -1, True, math.inf, 1e-320]]
    + [{"spectralWeights": w} for w in [[], [0, 0], [-1], [1] * 33]],
)
def test_camera_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Camera.model_validate(bad)


@pytest.mark.parametrize(("value", "expected"), [(0.3, "PASS"), (0.1, "FAIL"), (None, "UNKNOWN")])
def test_verify(monkeypatch: pytest.MonkeyPatch, value: float | None, expected: str) -> None:
    s = NS(
        MCE=NS(
            CurrentConfiguration=1, NumberOfConfigurations=1, SetCurrentConfiguration=lambda n: None
        )
    )
    monkeypatch.setattr(review, "isolated", lambda *args: nullcontext((s, BEFORE)))
    monkeypatch.setattr(review, "identity", lambda s: BEFORE)
    monkeypatch.setattr(
        review,
        "coordinates",
        lambda s: {
            "configuration": 1,
            "fieldType": "Angle",
            "waves": [{"primary": True, "weight": 1}],
            "fields": [{}],
        },
    )
    monkeypatch.setattr(review, "measure", lambda *args: {"T": value})
    spec: dict[str, Any] = {"requirements": [RULE]}

    def run() -> dict[str, Any]:
        return review.run(s, lambda: None, None, Spec.model_validate(spec))

    assert "cameraChecklist" not in run()
    spec["camera"] = {"pixelPitchUm": 2, "spectralWeights": [2], "distortionConvention": "f_theta"}
    result = run()
    assert result["verdict"] == expected and len(result["cameraChecklist"]["advisories"]) == 3
    spec["requirements"].append({"id": "dist", "metric": "distortion", "max": 5})
    result = run()
    assert result["verdict"] == ("FAIL" if expected == "FAIL" else "UNKNOWN")
    assert "unsupported" in result["requirements"][1]["missingSamples"][0]["reason"]


def test_dfm() -> None:
    tilt = NS(
        **{
            a + b: 0
            for a in ("BeforeSurface", "AfterSurface")
            for b in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
        }
    )
    rows = [
        NS(
            Material=m,
            Thickness=5.0,
            SemiDiameter=2.0,
            MechanicalSemiDiameter=2.2,
            Radius=math.inf,
            Conic=0.0,
            IsStop=i == 1,
            TypeName="Standard",
            TiltDecenterData=tilt,
            ApertureData=NS(CurrentType="None"),
        )
        for i, m in enumerate(["", "", "BK7", "F2", "", "BK7", "", ""])
    ]
    rows[2].Radius = 2.01

    def sag(i: int, x: float, y: float) -> tuple[bool, float, float]:
        r = rows[i].Radius
        return True, 0.0 if math.isinf(r) else r - math.sqrt(r * r - x * x), 0.0

    system = NS(LDE=NS(GetSag=sag, NumberOfSurfaces=len(rows), GetSurfaceAt=rows.__getitem__))

    def report() -> dict[tuple[str, int], Any]:
        a = Audit(
            Policy(
                dfm=Dfm(
                    maxDiameterToCenter=0.85,
                    maxSemiDiameterToRadius=0.9,
                    minEdgeMarginMm=0.25,
                    maxAirGapMm=4,
                )
            )
        )
        a.geometry(system)
        return {(v["id"], v["surface"]): v for v in a.checks}

    checks = report()
    assert ("sagDomain", 1) not in checks
    assert checks["hemisphere", 2]["status"] == "FINDING"
    assert checks["sagDomain", 2]["measured"] == pytest.approx(1 - (2 / 2.01) ** 2)
    assert checks["sagDomain", 3]["measured"] == 1
    assert checks["edgeMargin", 3]["status"] == "FINDING"
    assert checks["diameterToCenter", 2]["measured"] == pytest.approx(0.88)
    assert checks["diameterToCenter", 3]["status"] == "FINDING"
    assert [i for key, i in checks if key == "excessGap"] == [4]
    rows[2].Radius = 1.9
    del rows[2].MechanicalSemiDiameter
    assert report()["diameterToCenter", 2]["status"] == "NOT_EVALUATED"
    assert report()["sagDomain", 2]["status"] == "FINDING"
    rows[3].Thickness = -1
    assert all(v["status"] == "NOT_EVALUATED" for v in report().values())
    with pytest.raises(ValueError):
        Dfm(maxSemiDiameterToRadius=1.01)


def gaussian(size: int, step: float, cx: int, cy: int) -> dict[str, Any]:
    return dict(
        source_shape=[size, size],
        decimated=False,
        first_x=-3.0,
        first_y=-2.0,
        dx=step,
        dy=step * 2,
        values=[
            [
                math.exp(-0.5 * (((x - cx) * step) ** 2 + ((y - cy) * step * 2 / 3) ** 2))
                for x in range(size)
            ]
            for y in range(size)
        ],
    )


def test_psf() -> None:
    exact = math.sqrt(8 * math.log(2))
    errors = []
    for step in (0.4, 0.2, 0.05):
        r = widths(gaussian(128, step, 59, 67))
        assert r["peakXUm"] == pytest.approx(-3 + 59 * step)
        assert r["peakYUm"] == pytest.approx(-2 + 134 * step)
        errors.append(max(abs(r["fwhmXUm"] - exact), abs(r["fwhmYUm"] - 3 * exact)))
    assert errors[-1] < errors[0] and errors[-1] < 0.001
    grid = gaussian(33, 0.25, 0, 15)
    r = widths(grid)
    assert r["peakOnBoundary"] and r["clippedX"] and r["fwhmXUm"] is None and not r["clippedY"]
    patch: dict[str, Any]
    for patch in ({"decimated": True}, {"dx": 0}, {"dy": math.nan}, {"values": []}):
        with pytest.raises(BackendError):
            widths({**grid, **patch})


def test_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    data = NS(
        Aperture=NS(AFocalImageSpace=False),
        Units=NS(LensUnits="Millimeters"),
        Fields=NS(NumberOfFields=2),
        Wavelengths=NS(NumberOfWavelengths=3),
    )
    system = NS(Mode="Sequential", SystemData=data)
    api = NS(Analysis=NS(SampleSizes=NS(S_256x256=256)))
    a = AnalysisSubsystem(lambda: system, lambda: api)
    monkeypatch.setattr(review, "identity", lambda s: BEFORE)
    from enum import Enum

    class Mode(Enum):
        Linear = 1
        Rotate_0 = 2

    settings = NS(
        Type=Mode.Linear,
        Rotation=Mode.Rotate_0,
        Reset=lambda: None,
        Field=NS(SetFieldNumber=lambda n: None, GetFieldNumber=lambda: 2),
        Wavelength=NS(SetWavelengthNumber=lambda n: None, GetWavelengthNumber=lambda: 1),
    )

    grid = NS(
        Nx=256,
        Ny=256,
        Dx=0.1,
        Dy=0.2,
        X=lambda i: i * 0.1 - 3,
        Y=lambda i: i * 0.2 - 2,
        Values=gaussian(256, 0.1, 111, 141)["values"],
    )
    results = NS(NumberOfDataGrids=1, GetDataGrid=lambda n: grid)
    window = NS(
        GetSettings=lambda: settings,
        GetResults=lambda: results,
        ApplyAndWaitForCompletion=lambda: None,
    )
    system.Analyses = NS(New_HuygensPsf=lambda: window)
    r = a.huygens_psf(
        field=2, wavelength=1, pupil_sampling=4, image_sampling=4, include_widths=True
    )
    assert r["widths"]["peakColumn"] == 111 and r["grids"][0]["decimated"]
    assert "widths" not in a.huygens_psf(pupil_sampling=4, image_sampling=4)
    with pytest.raises(BackendError):
        a.huygens_psf(
            field=1, wavelength=1, pupil_sampling=4, image_sampling=4, include_widths=True
        )
