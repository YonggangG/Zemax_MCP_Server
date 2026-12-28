from __future__ import annotations

import csv
import json
import math
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems import optomech as om
from zemax_mcp.zos.subsystems.diagnostics import Diagnostics


@pytest.fixture
def lens(monkeypatch: pytest.MonkeyPatch) -> Any:
    tilt = NS(
        **{
            side + k: 0
            for side in ("BeforeSurface", "AfterSurface")
            for k in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
        }
    )
    rows = [
        NS(
            TypeName="Standard",
            Material="",
            Coating="",
            Radius=0.0,
            Thickness=0.0,
            Conic=0.0,
            SemiDiameter=0.5,
            TiltDecenterData=tilt,
            IsStop=i == 1,
            ApertureData=NS(CurrentType="None"),
        )
        for i in range(4)
    ]
    rows[1].Radius, rows[2].Radius = 5.0, -5.0
    rows[1].Material, rows[1].Thickness = "glass", 0.4

    def matrix(i: int) -> tuple[Any, ...]:
        return (True, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, sum(r.Thickness for r in rows[:i]))

    wave = NS(IsPrimary=True, Wavelength=0.55, Weight=1.0)
    s = NS(
        SystemID=1,
        Mode="Sequential",
        NeedsSave=False,
        SystemFile="source.zos",
        Analyses=NS(NumberOfAnalyses=0),
        MCE=NS(CurrentConfiguration=2, NumberOfConfigurations=2),
        LDE=NS(
            NumberOfSurfaces=4,
            GetSurfaceAt=rows.__getitem__,
            GetGlobalMatrix=matrix,
            GetSag=lambda i, r, y: (
                True,
                math.copysign(5 - math.sqrt(25 - r * r), rows[i].Radius),
                0,
            ),
        ),
        SystemData=NS(
            Units=NS(LensUnits="Centimeters", MTFUnits="mm"),
            Fields=NS(
                NumberOfFields=1,
                Normalization="Radial",
                GetFieldType=lambda: "Angle",
                GetField=lambda i: NS(
                    X=0, Y=0, Ignore=False, Weight=1, VDX=0, VDY=0, VCX=0, VCY=0, VAN=0
                ),
            ),
            Aperture=NS(ApertureValue=1, ApertureType="EPD", AFocalImageSpace=False),
            Wavelengths=NS(NumberOfWavelengths=1, GetWavelength=lambda i: wave),
            RayAiming=NS(RayAiming="Real"),
            Environment=NS(Temperature=20),
        ),
    )
    closed = []

    def copy() -> Any:
        c = deepcopy(s)
        c.SystemID = 2
        c.MCE.SetCurrentConfiguration = lambda i: setattr(c.MCE, "CurrentConfiguration", i)
        c.Close = lambda save: closed.append(save)
        return c

    s.CopySystem = copy
    monkeypatch.setattr(Diagnostics, "indices", lambda *a, **kw: {"indices": [1.5]})
    ops = om.build_operation_map(lambda: s, lambda: None, lambda: ApplicationOwnership.OWNED)
    return NS(s=s, rows=rows, ops=ops, closed=closed)


def test_singlet(lens: Any) -> None:
    assert lens.ops.keys() == om.SPECS.keys()
    e = lens.ops["optical_envelope"](request={"configuration": 1})
    assert e["configuration"] == 1 and lens.s.MCE.CurrentConfiguration == 2
    assert e["geometricPathMm"] == e["axialExtentMm"] == 4
    assert e["opticalPathMm"] == 6
    assert e["boundsMm"] == {"min": [-5, -5, 0], "max": [5, 5, 4]}
    assert e["surfaces"][1]["rimSagMm"] == pytest.approx(math.sqrt(2475) - 50)
    element = lens.ops["optomech_spacing"]()["elements"][0]
    assert element["edgeMm"] == pytest.approx(4 - 2 * (50 - math.sqrt(2475)))
    assert element["clearanceStatus"] == "UNKNOWN"
    assert lens.closed == [False, False]


def test_mount(lens: Any) -> None:
    m = {"frontSurface": 1, "boreMm": 12.0, "housingPpmPerK": 5, "glassPpmPerK": 20}

    def check(t: float) -> Any:
        return lens.ops["optomech_spacing"](
            request={"mounts": [m], "referenceC": 20, "temperatureC": t}
        )["elements"][0]

    assert check(20)["clearanceStatus"] == "UNKNOWN"
    m["odMm"] = 12.0
    assert check(20)["thermalDiametralClearanceMm"] == 0
    assert check(40)["thermalDiametralClearanceMm"] == pytest.approx(-0.0036)
    assert check(0)["clearanceStatus"] == "POSITIVE"
    del m["glassPpmPerK"]
    assert check(0)["clearanceStatus"] == "UNKNOWN"
    m["odMm"] = 9
    with pytest.raises(BackendError):
        check(0)


def test_spacer(lens: Any) -> None:
    a, b = om._faces(lens.s, lambda: None, 1, 10)
    faces = [
        a,
        b,
        replace(a, number=4, origin=[0, 0, 6], semi=4),
        replace(b, number=5, origin=[0, 0, 10]),
    ]
    req = om.Spacing(mounts=[om.Mount(frontSurface=i, odMm=12) for i in [1, 4]])
    gap = om._spacing(faces, req)["airGaps"][0]
    assert gap["commonRadiusMm"] == 4 and gap["sampledMinMm"] == 2
    assert gap["availableSpacerLandMm"] == 1
    with pytest.raises(BackendError):
        om._prescription([a, replace(b, origin=[0, 0, 0.1])], [])


@pytest.mark.parametrize("ext", ["json", "csv"])
def test_export(lens: Any, tmp_path: Path, ext: str) -> None:
    p = tmp_path / f"singlet.{ext}"
    export = lens.ops["export_cad_prescription"]
    req = {"filePath": str(p)}
    assert export(request=req)["rowCount"] == 2
    with p.open(encoding="utf8", newline="") as stream:
        rows = json.load(stream)["rows"] if ext == "json" else list(csv.DictReader(stream))
    assert rows[1]["elementId"] == "E1" and float(rows[1]["radiusMm"]) == -50
    assert not rows[1]["mechanicalDiameterMm"] and "mechanicalDiameterMm" in rows[1]["unresolved"]
    data = p.read_bytes()
    with pytest.raises(BackendError):
        export(request=req)
    assert p.read_bytes() == data
    lens.rows[1].Material = "=formula"
    with pytest.raises(BackendError):
        export(request={"filePath": str(tmp_path / "unsafe.csv")})
    assert list(tmp_path.iterdir()) == [p]


def test_screen(lens: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = lens.ops["reflection_screen"]
    data = screen()
    assert data["complete"] and data["samples"][0]["S"] == pytest.approx(0.04)
    assert data["samples"][2]["S"] > data["samples"][2]["P"]
    assert data["samples"][-1]["unpolarized"] == 1
    assert data["rankings"][-1]["surfacesDescending"] == [2, 1]
    lens.rows[1].Coating = "AR"

    def unavailable(*a: Any, **kw: Any) -> Any:
        raise BackendError("test", "missing")

    monkeypatch.setattr(om, "_response", unavailable)
    data = screen()
    assert not data["complete"] and data["rankings"][0]["surfacesDescending"] == [2]
    assert data["samples"][0]["S"] is None
    monkeypatch.setattr(
        om,
        "_response",
        lambda *a, **kw: {"power_fraction": {"S-Reflect": [0.01] * 401, "P-Reflect": [0.02] * 401}},
    )
    assert screen()["samples"][0]["unpolarized"] == pytest.approx(0.015)
    monkeypatch.setattr(Diagnostics, "indices", unavailable)
    assert screen()["rankings"][0]["surfacesDescending"] == []
    assert lens.ops["optical_envelope"]()["opticalPathMm"] is None


@pytest.mark.parametrize(
    "req",
    [
        {"configuration": 3},
        {"anglesDeg": [0.1]},
        {"anglesDeg": [0] * 9},
        {"surfaces": [3]},
        {"wavelength": 2},
        {"surfaces": [True]},
        {"anglesDeg": [float("nan")]},
        {"foo": 0},
    ],
)
def test_bad_request(lens: Any, req: Any) -> None:
    with pytest.raises(BackendError):
        lens.ops["reflection_screen"](request=req)
    assert lens.s.MCE.CurrentConfiguration == 2 and not any(lens.closed)


@pytest.mark.parametrize(
    ("key", "v"),
    [
        ("Material", "MIRROR"),
        ("Thickness", -1),
        ("Radius", 0.1),
        ("TypeName", "Coordinate Break"),
        ("SemiDiameter", 0),
    ],
)
def test_bad_face(lens: Any, key: str, v: Any) -> None:
    setattr(lens.rows[1], key, v)
    with pytest.raises(BackendError):
        lens.ops["optical_envelope"]()
    assert lens.closed == [False]


def test_interior_minimum_and_crossing(lens: Any) -> None:
    a, b = om._faces(lens.s, lambda: None, 1, 10)
    # Front paraboloid and back sphere have equal slopes at r = 3 mm.
    a = replace(a, radius=4, conic=-1, semi=4)
    b = replace(b, radius=5, semi=4, origin=[0, 0, 0.1])
    profile = om._profile(a, b)
    assert profile["sampleCount"] == 34 and profile["nonpositiveThickness"]
    assert profile["sampledMinMm"] == pytest.approx(-0.025)
    lens.rows[1].Thickness = 0.01
    with pytest.raises(BackendError, match="nonpositive"):
        lens.ops["optical_envelope"]()
    assert lens.ops["optomech_spacing"]()["elements"][0]["nonpositiveThickness"]


def test_left_handed(lens: Any) -> None:
    lens.s.LDE.GetGlobalMatrix = lambda i: (True, 1, 0, 0, 0, 1, 0, 0, 0, -1, 0, 0, 0)
    with pytest.raises(BackendError, match="transform"):
        lens.ops["optical_envelope"]()
