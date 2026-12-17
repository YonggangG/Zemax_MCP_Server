from __future__ import annotations

import math
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.merit_builders import _radial_rule, build_operation_map


class Row:
    def __init__(self, kind: str = "BLNK") -> None:
        self.Type = kind
        self.cells: dict[int, Any] = {}
        self.Target = self.Weight = -1.0

    def ChangeType(self, kind: str) -> bool:
        self.Type = kind
        return True

    def GetCellAt(self, col: int) -> Any:
        if self.Type == "BLNK":
            assert col == 1
        elif self.Type == "CONF":
            assert col == 2
        else:
            assert self.Type in {"OPDX", "OPDC", "OPDM"} and 3 <= col <= 7
        return self.cells.setdefault(col, NS())


class Wizard:
    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.StartAt = -1
        self.GridSizeNxN = 0
        self.fail = False
        self.applied = 0

    def Apply(self) -> None:
        self.applied += 1
        self.GridSizeNxN -= self.GridSizeNxN % 2
        if self.StartAt == 1:
            self.editor.rows.clear()
        else:
            assert self.StartAt == 0
        self.editor.rows.extend([Row("DMFS"), Row("TRAC")])
        if self.fail:
            raise RuntimeError("Apply failed")


class Editor:
    def __init__(self) -> None:
        self.rows = [Row("EFFL")]
        self.SEQOptimizationWizard2: Any = Wizard(self)
        self.saved: Path | None = None
        self.loaded = False
        self.fail_add = False
        self.fail_backup = False
        self.keep_blank = True

    @property
    def NumberOfOperands(self) -> int:
        return len(self.rows)

    def GetOperandAt(self, row: int) -> Row:
        return self.rows[row - 1]

    def AddOperand(self) -> Row:
        if self.fail_add:
            raise RuntimeError("insertion failed")
        self.rows.append(Row())
        return self.rows[-1]

    def RemoveOperandsAt(self, start: int, count: int) -> int:
        assert start == 1 and count == len(self.rows)
        self.rows = [Row()] if self.keep_blank else []
        return count

    def SaveMeritFunction(self, path: str) -> None:
        self.saved = Path(path)
        assert self.saved.suffix == ".MF"
        self.backup = deepcopy(self.rows)
        if not self.fail_backup:
            self.saved.write_bytes(b"MF")

    def LoadMeritFunction(self, path: str) -> None:
        assert Path(path) == self.saved and Path(path).is_file()
        self.rows = self.backup
        self.loaded = True


def _setup() -> tuple[Any, Editor, dict[str, Callable[..., Any]]]:
    def enums(*items: str) -> NS:
        return NS(**{item: item for item in items})

    api = NS(
        Wizards=NS(
            CriterionTypes=enums("Spot", "Wavefront", "Angular"),
            OptimizationTypes=enums("RMS", "PTV"),
            ReferenceTypes=enums("Centroid", "ChiefRay"),
            PupilArmsCount=enums("Arms_6", "Arms_8", "Arms_10", "Arms_12"),
        ),
        Editors=NS(MFE=NS(MeritOperandType=enums("OPDX", "OPDM", "OPDC", "CONF", "BLNK"))),
    )
    fields = [NS(X=0, Y=0, Weight=1, Ignore=False), NS(X=0, Y=-4, Weight=3, Ignore=False)]
    waves = [NS(Weight=2, IsPrimary=False), NS(Weight=1, IsPrimary=True)]
    data = NS(
        Fields=NS(NumberOfFields=2, GetField=lambda i: fields[i - 1], Normalization="Radial"),
        Wavelengths=NS(NumberOfWavelengths=2, GetWavelength=lambda i: waves[i - 1]),
    )
    editor = Editor()
    mce = NS(NumberOfConfigurations=1, CurrentConfiguration=1)
    mce.SetCurrentConfiguration = lambda n: setattr(mce, "CurrentConfiguration", n)
    system = NS(MFE=editor, MCE=mce, SystemData=data, Mode="Sequential")
    return system, editor, build_operation_map(lambda: system, lambda: api)


def test_native_wizard_configures_exact_enums_and_appends() -> None:
    _, editor, ops = _setup()
    result = ops["optimization_wizard"](
        criterion="RMSWavefront",
        reference="ChiefRay",
        rings=4,
        arms=10,
        include_all_fields=False,
        min_center_thickness=0.2,
        max_center_thickness=8,
        min_edge_thickness=0.1,
        clear_existing=False,
    )
    wizard = editor.SEQOptimizationWizard2
    assert wizard.applied == 1 and wizard.StartAt == 0
    assert (wizard.Type, wizard.Criterion, wizard.Reference) == ("RMS", "Wavefront", "ChiefRay")
    assert wizard.UseGaussianQuadrature and wizard.Rings == 4 and wizard.Arms == "Arms_10"
    assert not wizard.UseAllFields and wizard.FieldNumber == 1
    assert wizard.UseGlassBoundaryValues and wizard.UseAirBoundaryValues
    assert (wizard.GlassMin, wizard.GlassMax, wizard.AirEdgeThickness) == (0.2, 8, 0.1)
    assert editor.rows[0].Type == "EFFL"
    assert result["operands_added"] == 2 and result["number_of_operands"] == 3
    assert editor.saved is not None and not editor.saved.exists()


def test_rectangular_grid_readback_and_legacy_wizard() -> None:
    _, editor, ops = _setup()
    result = ops["optimization_wizard"](
        criterion="PeakToValley",
        pupil_integration="RectangularArray",
        add_boundary_constraints=False,
    )
    wizard = editor.SEQOptimizationWizard2
    assert wizard.Type == "PTV" and wizard.Criterion == "Wavefront"
    assert wizard.UseRectangularArray and result["grid_size"] == 4
    assert not wizard.UseGlassBoundaryValues and not wizard.UseAirBoundaryValues
    assert wizard.StartAt == 1 and result["number_of_operands"] == 2
    legacy = ops["merit_wizard"]()
    assert legacy["optimization_goal"] == "RMS_Spot"
    assert wizard.applied == 2 and wizard.Type == "RMS" and wizard.Criterion == "Spot"
    ops["merit_wizard"](optimization_goal="RMS_Wavefront")
    assert wizard.applied == 3 and wizard.Type == "RMS" and wizard.Criterion == "Wavefront"


@pytest.mark.parametrize("radau", [True, False])
@pytest.mark.parametrize("rings", [1, 3, 8])
def test_quadrature_integrates_disk_moments(radau: bool, rings: int) -> None:
    points = _radial_rule(rings, radau)
    assert len(points) == rings and (points[0][0] == 0) == radau
    assert all(0 <= r < 1 and w > 0 for r, w in points)
    for k in range(2 * rings - int(radau)):
        assert sum(w * r ** (2 * k) for r, w in points) == pytest.approx(1 / (k + 1))


def test_forbes_configurations_typed_cells_weighting_and_symmetry() -> None:
    system, editor, ops = _setup()
    system.MCE.CurrentConfiguration = system.MCE.NumberOfConfigurations = 2
    visited: list[int] = []

    def select(n: int) -> bool:
        visited.append(n)
        system.MCE.CurrentConfiguration = n
        system.SystemData.Fields.GetField(2).Y = 4 if n == 1 else -4
        return True

    system.MCE.SetCurrentConfiguration = select
    result = ops["forbes_merit_function"]()
    assert visited == [1, 2] and system.MCE.CurrentConfiguration == 2
    assert result["opd_count"] == 2 * 2 * (3 + 3 * 3)
    assert result["number_of_operands"] == 58 and result["weight_sum"] == pytest.approx(1)
    assert [r.cells[2].IntegerValue for r in editor.rows if r.Type == "CONF"] == [1, 2]
    comments = [r.cells[1].Value for r in editor.rows if r.Type == "BLNK"]
    assert len(comments) == 8 and "field 2 wave 2" in comments[-1]
    rows = [r for r in editor.rows if r.Type == "OPDX"]
    assert all(set(r.cells) == set(range(3, 8)) and r.Target == 0 for r in rows)
    assert all(r.cells[4].DoubleValue == 0 and r.cells[6].DoubleValue >= 0 for r in rows)
    assert [r.cells[3].IntegerValue for r in rows[:6]] == [1] * 3 + [2] * 3
    assert sum(r.Weight for r in rows[:3]) == pytest.approx(0.5 * 0.25 * 2 / 3)
    assert sum(r.Weight for r in rows) == pytest.approx(1)
    assert rows[6].cells[5].DoubleValue == 1 and rows[-1].cells[5].DoubleValue == -1
    assert rows[0].cells[7].DoubleValue == 0


def test_forbes_full_disk_primary_only_and_append() -> None:
    system, editor, ops = _setup()
    system.MCE.CurrentConfiguration = system.MCE.NumberOfConfigurations = 2
    result = ops["forbes_merit_function"](
        operand_type="opdc",
        rings=2,
        include_all_configurations=False,
        include_all_wavelengths=False,
        assume_symmetry=False,
        use_radau_for_axial=False,
        clear_existing=False,
        add_comments=False,
    )
    assert result["operands_added"] == 25 and result["comment_count"] == 0
    assert editor.rows[0].Type == "EFFL" and editor.rows[1].cells[2].IntegerValue == 2
    rays = editor.rows[2:]
    assert all(r.Type == "OPDC" and r.cells[3].IntegerValue == 2 for r in rays)
    assert min(r.cells[6].DoubleValue for r in rays) < 0
    for column in (6, 7):
        assert sum(r.cells[column].DoubleValue ** 2 * r.Weight for r in rays) == pytest.approx(0.25)


@pytest.mark.parametrize(
    ("normalization", "hx", "hy"), [("Radial", 0.6, -0.8), ("Rectangular", 1, -1)]
)
def test_nonmeridional_coordinates_and_specific_wave(
    normalization: str, hx: float, hy: float
) -> None:
    system, editor, ops = _setup()
    editor.keep_blank = False
    fields = system.SystemData.Fields
    fields.Normalization = normalization
    fields.GetField(1).Ignore = True
    fields.GetField(2).X = 3
    result = ops["forbes_merit_function"](operand_type="OPDM", wavelength=1, add_comments=False)
    assert result["opd_count"] == 18 and result["conf_count"] == 0
    for row in editor.rows:
        assert row.Type == "OPDM" and row.cells[3].IntegerValue == 1
        assert (row.cells[4].DoubleValue, row.cells[5].DoubleValue) == (hx, hy)


@pytest.mark.parametrize(
    ("operation", "kwargs"),
    [
        ("merit_wizard", {"optimization_goal": "unknown"}),
        ("optimization_wizard", {"wavelength": 1}),
        ("optimization_wizard", {"arms": 4}),
        ("optimization_wizard", {"criterion": "invalid"}),
        ("optimization_wizard", {"min_center_thickness": 5, "max_center_thickness": 1}),
        ("optimization_wizard", {"min_edge_thickness": math.nan}),
        ("forbes_merit_function", {"operand_type": "EFFL"}),
        ("forbes_merit_function", {"wavelength": 3}),
        ("forbes_merit_function", {"arms": 7}),
        ("forbes_merit_function", {"rings": 0}),
        ("forbes_merit_function", {"rings": True}),
    ],
)
def test_invalid_inputs_before_mutation(operation: str, kwargs: dict[str, Any]) -> None:
    _, editor, ops = _setup()
    with pytest.raises(BackendError):
        ops[operation](**kwargs)
    assert editor.saved is None and editor.rows[0].Type == "EFFL"


def test_preflight_failure_restores_configuration_without_editing() -> None:
    system, editor, ops = _setup()
    system.MCE.CurrentConfiguration = system.MCE.NumberOfConfigurations = 2
    system.SystemData.Fields.GetField(1).Weight = math.nan
    with pytest.raises(BackendError, match="weight"):
        ops["forbes_merit_function"]()
    assert system.MCE.CurrentConfiguration == 2 and editor.saved is None


@pytest.mark.parametrize("operation", ["optimization_wizard", "forbes_merit_function"])
def test_build_failure_rolls_back_and_deletes_temporary_backup(operation: str) -> None:
    _, editor, ops = _setup()
    editor.fail_add = editor.SEQOptimizationWizard2.fail = True
    with pytest.raises(BackendError, match="restored"):
        ops[operation]()
    assert editor.loaded and [r.Type for r in editor.rows] == ["EFFL"]
    assert editor.saved is not None and not editor.saved.parent.exists()


def test_failed_snapshot_does_not_touch_existing_merit() -> None:
    _, editor, ops = _setup()
    editor.fail_backup = True
    with pytest.raises(BackendError, match="back up"):
        ops["optimization_wizard"]()
    assert editor.SEQOptimizationWizard2.applied == 0 and not editor.loaded
    assert editor.rows[0].Type == "EFFL"
