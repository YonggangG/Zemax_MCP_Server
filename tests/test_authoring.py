"""Batch contract, real vault and disposable native boundary doubles."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
from pydantic import ValidationError

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems import authoring as a
from zemax_mcp.zos.subsystems.authoring_models import Block, Prescription, Template
from zemax_mcp.zos.subsystems.snapshots import Data, Snapshots, Vault

ROWS = [
    {"operandType": "EFFL", "int2": 2, "target": 50.0, "weight": 1.0},
    {"operandType": "CTVA", "int1": 1, "target": 0, "weight": 0},
    {
        "operandType": "REAY",
        "int1": 3,
        "int2": 1,
        "data1": 0,
        "data2": 1,
        "data3": 0,
        "data4": 0,
        "target": 0,
        "weight": 1,
    },
]


@pytest.mark.parametrize("name,count", [("singlet", 2), ("achromat", 3), ("triplet", 6)])
def test_templates(name: str, count: int) -> None:
    t = Template.model_validate({"name": name, "scale": 2, "rayAiming": "Off"})
    p = t.prescription()
    assert len(p.surfaces) == count and p.apertureValue == 12 and p.imageRadius == 1e20
    assert Prescription.model_validate(p.model_dump()) == p
    assert p.wavelengths[p.primaryWavelength - 1].weight == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"int2": 0},
        {"int2": True},
        {"weight": -1},
        {"target": float("nan")},
        {"data2": 0},
        {"operandType": "CONF"},
    ],
)
def test_invalid_middle(bad: Data) -> None:
    with pytest.raises(ValidationError):
        Block.model_validate({"operands": [ROWS[0], {**ROWS[1], **bad}, ROWS[2]]})


@pytest.mark.parametrize(
    "bad",
    [
        [],
        ROWS * 22,
        [{**ROWS[2], "data3": 1, "data4": 1}],
        [{"operandType": "EFFL", "weight": 1, "target": 1}],
        [{"operandType": "CTVA", "int1": 1}],
    ],
)
def test_strict_block(bad: Any) -> None:
    with pytest.raises(ValidationError):
        Block.model_validate({"operands": bad})


def test_prescription_guards() -> None:
    p = Template(name="singlet", rayAiming="Real").prescription().model_dump()
    p["surfaces"][1]["radius"] = 1e20
    assert Prescription.model_validate(p).surfaces[1].radius == 1e20
    for key, val in [
        ("stopSurface", 3),
        ("primaryWavelength", 0),
        ("catalog", "../bad"),
        ("fieldType", "ObjectHeight"),
        ("imageRadius", 0),
        ("apertureValue", False),
    ]:
        with pytest.raises(ValidationError):
            Prescription.model_validate({**p, key: val})
    del p["rayAiming"]
    with pytest.raises(ValidationError):
        Prescription.model_validate(p)


class Lens:
    Mode = "Sequential"
    SystemID = 1
    SystemFile = ""
    NeedsSave = True
    fail = ""
    calls = 0
    closed = False

    def __init__(self) -> None:
        self.MCE = NS(NumberOfConfigurations=1, SetCurrentConfiguration=lambda n: None)
        self.LDE = NS(NumberOfSurfaces=4)
        self.SystemData = NS(
            Wavelengths=NS(NumberOfWavelengths=2), Fields=NS(Normalization="Radial")
        )
        self.MFE = NS(CalculateMeritFunction=self.calculate)
        self.rows: list[Data] = [{"row": 1, "operand_type": "BLNK"}]

    def CopySystem(self) -> Lens:
        self.copy = Lens()
        self.copy.SystemID = 2
        self.copy.fail = self.fail
        return self.copy

    def calculate(self) -> float:
        self.calls += 1
        return 2.5

    def Close(self, save: bool) -> bool:
        assert not save
        self.closed = True
        return self.fail != "close"

    def SaveAs(self, path: str) -> bool:
        self.SystemFile = path
        Path(path).write_bytes(b"verified")
        return self.fail != "save"

    def LoadFile(self, path: str, save: bool) -> bool:
        assert not save and Path(path).read_bytes() == b"verified"
        self.SystemFile = path
        if self.fail == "reload":
            self.rows.pop()
        return True

    def add(self, **cells: Any) -> None:
        if len(self.rows) == 2 and self.fail == "native":
            raise RuntimeError("native insertion failed")
        self.rows.append({**cells, "row": len(self.rows) + 1, "value": 3.0})
        if self.fail == "cell":
            self.rows[-1]["weight"] = 99

    def get(self, include_values: bool, start_row: int = 1) -> Data:
        return {"operands": deepcopy(self.rows[start_row - 1 :])}


class Session(Snapshots):
    def capture(self, s: Any) -> Data:
        return {"configuration": 1, "materials": [], "rows": deepcopy(s.rows)}


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    lens = Lens()
    backend = NS(
        ownership=ApplicationOwnership.OWNED,
        _require_system=lambda: lens,
        _api=lambda: None,
        _application=NS(OpticStudioVersion="test"),
    )
    v = Session(backend)
    v.store = Vault(tmp_path)
    monkeypatch.setattr(
        "zemax_mcp.zos.subsystems.mce_mfe.build_operation_map",
        lambda system, api: {"get_merit_function": system().get, "add_operand": system().add},
    )
    return v


def test_template_round_trip(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    template = {"name": "singlet", "rayAiming": "Real"}
    p = Template.model_validate(template).prescription()
    cats = NS(GetCatalogsInUse=lambda: ["SCHOTT"], GetMaterialsInCatalog=lambda _: ["N-BK7"])
    rows = [
        NS(
            Radius=float("inf"),
            Thickness=float("inf") if i == 0 else 0.0,
            Material="",
            IsStop=False,
            Comment="",
            SemiDiameter=5,
            Conic=0,
        )
        for i in range(4)
    ]

    def build(s: Any, api: Any, requested: Prescription) -> None:
        assert s.SystemID != session.source().SystemID and requested == p
        s.SystemData.MaterialCatalogs = cats
        s.SystemData.Aperture = NS(ApertureType="EntrancePupilDiameter", ApertureValue=6)
        s.LDE.GetSurfaceAt = rows.__getitem__
        s.LDE.GetGlass = lambda _: (True, "N-BK7", 1.517, 64.17, 0)
        for i, row in enumerate(requested.surfaces, 1):
            rows[i].Radius = row.radius
            rows[i].Thickness = row.thickness
            rows[i].Material = row.material
            rows[i].IsStop = i == 1

    c = {
        "lensUnits": "Millimeters",
        "afocal": False,
        "aiming": "Real",
        "fieldType": "Angle",
        "normalization": "Radial",
        "fields": [dict(x=0, y=y, weight=1, ignore=False, vignette=[0] * 5) for y in (0, 3)],
        "waves": [
            dict(um=w.wavelength, weight=w.weight, primary=i == 2)
            for i, w in enumerate(p.wavelengths, 1)
        ],
    }
    ray = dict(success=True, error_code=0, vignette_code=0, x=0, y=0)
    monkeypatch.setattr(a, "_build", build)
    monkeypatch.setattr(a, "coordinates", lambda s: c)
    monkeypatch.setattr(a, "measure", lambda *args: {"value": 50})
    monkeypatch.setattr(
        a,
        "AnalysisSubsystem",
        lambda *args: NS(batch_ray_trace=lambda **kw: {"results": [ray, ray]}),
    )
    ops = a.build_operation_map(session)
    preview = ops["load_template"](template=template)
    assert preview["prescription"] == p.model_dump()
    apply = ops["apply_prescription"]
    token = apply(prescription=preview["prescription"])["confirmation"]
    c["aiming"] = "Off"
    with pytest.raises(BackendError, match="coordinates"):
        apply(prescription=p.model_dump(), apply=True, confirmation=token)
    assert session.store.ids() == []


def test_publish(session: Session) -> None:
    ops = a.build_operation_map(session)
    assert set(ops) == set(a.SPECS)
    add = ops["add_operands"]
    out = add(operands=ROWS)
    assert session.store.ids() == [] and "candidateId" not in out
    assert [r["row"] for r in out["rows"]] == [2, 3, 4] and out["rows"][1]["weight"] == 0
    lens = session.source()
    assert lens.copy.closed and lens.copy.calls == 1
    key = add(operands=ROWS, apply=True, confirmation=out["confirmation"])["candidateId"]
    assert session.store.ids() == [key] and session.store.get(key)[1] == b"verified"
    assert (
        lens.copy.calls == 1 and len(lens.rows) == 1 and not lens.closed and lens.SystemFile == ""
    )
    with pytest.raises(BackendError, match="stale"):
        add(operands=ROWS, apply=True, confirmation=out["confirmation"])


@pytest.mark.parametrize("failure", ["native", "reload", "close", "cell", "save"])
def test_no_partial_candidate(session: Session, failure: str) -> None:
    add = a.build_operation_map(session)["add_operands"]
    token = add(operands=ROWS)["confirmation"]
    source = session.source()
    source.fail = failure
    with pytest.raises((RuntimeError, BackendError)):
        add(operands=ROWS, apply=True, confirmation=token)
    assert session.store.ids() == [] and source.copy.closed and len(source.rows) == 1
    assert not list(session.store.folder().iterdir())


def test_bound_request(session: Session) -> None:
    add = a.build_operation_map(session)["add_operands"]
    with pytest.raises(BackendError):
        add(operands=ROWS, apply=True)
    token = add(operands=ROWS)["confirmation"]
    with pytest.raises(BackendError, match="stale"):
        add(operands=ROWS[:1], apply=True, confirmation=token)
    token = add(operands=ROWS)["confirmation"]
    session.source().NeedsSave = False
    with pytest.raises(BackendError, match="stale"):
        add(operands=ROWS, apply=True, confirmation=token)
    assert session.store.ids() == []


def test_native_range_before_write(session: Session) -> None:
    add = a.build_operation_map(session)["add_operands"]
    with pytest.raises(BackendError, match="physical surface"):
        add(operands=[ROWS[0], {**ROWS[1], "int1": 3}, ROWS[2]])
    assert len(session.source().copy.rows) == 1
