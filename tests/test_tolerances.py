"""Failure paths for the native tolerance editor, file publication and result reader."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import tolerances as tol
from zemax_mcp.zos.subsystems.optimization import OptimizationTolerancingOperations


@pytest.mark.parametrize(
    "name", ["missing/file.tol", "../x.tol", "x.ztd", "con.tol", "x:y.tol", "x. /y.tol"]
)
def test_bad_destination(tmp_path: Path, name: str) -> None:
    with pytest.raises(BackendError):
        tol.checked_path(str(tmp_path / name), ".tol", new=True)
    with pytest.raises(BackendError):
        tol.checked_path("relative.tol", ".tol", new=True)


def test_output_collision(tmp_path: Path) -> None:
    staged, dest = tol.fresh(tmp_path, ".ztd"), tol.fresh(tmp_path, ".ztd")
    staged.touch()
    with pytest.raises(BackendError, match="nonempty"):
        tol.publish(staged, dest)
    staged.write_bytes(b"new")
    dest.write_bytes(b"existing")
    with pytest.raises(BackendError, match="exists"):
        tol.publish(staged, dest)
    assert dest.read_bytes() == b"existing"
    other = tol.fresh(tmp_path, ".ztd")
    assert tol.publish(staged, other) == 3
    assert other.read_bytes() == b"new" and not staged.exists()


def test_link_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    link = tmp_path / "redirect.tol"
    try:
        link.symlink_to(tmp_path / "new.tol")
    except OSError:
        # Windows may require elevated privileges to create a link.
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == link)
    with pytest.raises(BackendError):
        tol.checked_path(str(link), ".tol", new=True)


@pytest.mark.parametrize(
    ("mode", "owner"), [("Sequential", "borrowed"), ("NonSequential", "owned")]
)
def test_ownership_and_mode(mode: str, owner: str) -> None:
    with pytest.raises(BackendError):
        tol.owned(NS(Mode=mode), lambda: owner)


class Row(NS):
    def __init__(self, i: int) -> None:
        super().__init__(
            OperandNumber=i,
            Type="TTHI",
            IsActive=True,
            Comment="",
            Param1=1,
            Param2=2,
            Min=-0.1,
            Max=0.1,
            IsParam3Used=False,
            IgnoreThisOperandDuringTolerancing=False,
            DoNotAdjustDuringInverseTolerancing=False,
        )
        for key in ["Param1", "Param2", "Min", "Max"]:
            setattr(self, "Is" + key + "Used", True)
            setattr(self, key + "Cell", NS(IsActive=True, IsReadOnly=False))

    def __setattr__(self, key: str, value: Any) -> None:
        if key == "Max" and value == 0.99:
            return  # Native setter quietly refuses one value, after earlier writes.
        super().__setattr__(key, value)

    def ChangeType(self, kind: str) -> bool:
        self.Type = kind
        return True


class Editor:
    def __init__(self) -> None:
        self.rows = [Row(1)]

    @property
    def NumberOfOperands(self) -> int:
        return len(self.rows)

    def GetOperandAt(self, index: int) -> Row:
        return self.rows[index - 1]

    def AddOperand(self) -> Row:
        self.rows.append(Row(len(self.rows) + 1))
        return self.rows[-1]

    def RemoveOperandAt(self, index: int) -> bool:
        self.rows.pop(index - 1)
        return True


def test_partial_edit_and_insertion_rollback() -> None:
    editor = Editor()
    system = NS(TDE=editor, Mode="Sequential", LDE=NS(NumberOfSurfaces=8))
    api = NS(Editors=NS(TDE=NS(ToleranceOperandType=NS(TTHI="TTHI"))))
    ops = tol.build_operation_map(lambda: system, lambda: api, lambda: "owned")
    assert set(ops) == set(tol.SPECS)
    before = tol._snapshot(editor)
    with pytest.raises(BackendError, match="last"):
        ops["remove_tolerance_operand"](row=1, expected_type="TTHI")
    cases: list[tuple[str, dict[str, Any]]] = [
        ("set", dict(row=1, expected_type="TTHI")),
        ("add", dict(operand_type="TTHI")),
    ]
    for name, kwargs in cases:
        with pytest.raises(BackendError, match="rejected"):
            ops[name + "_tolerance_operand"](
                param1=3, param2=4, minimum=-0.03, maximum=0.99, ignore=True, **kwargs
            )
        assert tol._snapshot(editor) == before
    row = editor.rows[0]
    for flag in ["IsReadOnly", "IsActive", "IsMaxUsed"]:
        cell = row if flag == "IsMaxUsed" else row.MaxCell
        setattr(cell, flag, flag == "IsReadOnly")
        with pytest.raises(BackendError, match="read-only"):
            ops["set_tolerance_operand"](row=1, expected_type="TTHI", minimum=-0.04, maximum=0.08)
        setattr(cell, flag, flag != "IsReadOnly")
        assert tol._snapshot(editor) == before
    added = ops["add_tolerance_operand"](
        operand_type="TTHI", param1=1, param2=2, minimum=-0.04, maximum=0.07
    )
    assert added["row"] == 2 and added["maximum"] == 0.07
    ops["remove_tolerance_operand"](row=2, expected_type="TTHI")
    assert tol._snapshot(editor) == before


def test_load_restores_backup_on_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "in.tol"
    source.write_bytes(b"trusted")
    editor = Editor()
    system = NS(Mode="Sequential", TDE=editor)
    ops = tol.Tolerances(lambda: system, lambda: None, lambda: "owned")
    backup = tmp_path / "backup.tol"
    original = tol._snapshot(editor)
    calls = []

    def load(path: str) -> bool:
        calls.append(Path(path))
        editor.rows[0].Max = 0.1 if Path(path) == backup else 0.35
        return True

    monkeypatch.setattr(editor, "LoadToleranceFile", load, raising=False)
    monkeypatch.setattr(tol, "_inspect", lambda *_: original)
    monkeypatch.setattr(tol, "_save", lambda *_: backup.write_bytes(b"copy"))
    with pytest.raises(BackendError, match="replacement"):
        ops.load(file_path=str(source), backup_path=str(backup), confirm_replace=True)
    assert calls == [source, backup] and tol._snapshot(editor) == original


def test_retention_never_accepts_previous_file(tmp_path: Path) -> None:
    lens = tmp_path / "lens.zos"
    lens.write_bytes(b"lens")
    old = tmp_path / "stale.ztd"
    old.write_bytes(b"old")
    tool = NS(
        IsRunning=False,
        Succeeded=True,
        SaveTolDataFile=True,
        TolDataFile=old.name,
        RunAndWaitWithTimeout=lambda timeout: "Completed",
    )
    closed = []
    tool.Close = lambda: closed.append(True)
    system = NS(
        Mode="Sequential",
        IsProjectDirectory=False,
        SystemFile=str(lens),
        Tools=NS(OpenTolerancing=lambda: tool),
    )
    api = NS(
        Tools=NS(
            Tolerancing=NS(
                SetupModes=NS(Sensitivity="Sensitivity"),
                SetupCaches=NS(RecomputeAll="RecomputeAll"),
                Criterions=NS(RMSSpotRadius="RMSSpotRadius"),
                CriterionFields=NS(UserDefined="UserDefined"),
                CriterionComps=NS(OptimizeAll_DLS="OptimizeAll_DLS"),
            )
        )
    )
    run = OptimizationTolerancingOperations(
        lambda: system, lambda: api, lambda: "owned"
    ).run_tolerancing
    with pytest.raises(BackendError, match="requires"):
        run(tol_data_file=str(old))
    with pytest.raises(BackendError, match="exists"):
        run(tol_data_file=str(old), save_tol_data_file=True)
    for options in (
        {"criterion": "UserScript"},
        {"criterion_sampling": 4},
        {"monte_carlo_runs": 0},
    ):
        with pytest.raises(BackendError):
            run(**options)
    assert not closed
    with pytest.raises(BackendError, match="nonempty"):
        run(save_tol_data_file=True)
    assert tool.TolDataFile != old.name and closed == [True]
    assert run()["succeeded"] and not tool.SaveTolDataFile
    assert old.read_bytes() == b"old"


def test_rank_before_limiting_and_viewer_cleanup() -> None:
    def operand(i: int) -> NS:
        return NS(
            NumberOfParameters=0,
            OperandType="TTHI",
            Minimum=-0.1,
            Maximum=0.1,
            GetEffectOnCriterion=lambda _: NS(
                EstimatedChangeMinimum=-i * 0.2, EstimatedChangeMaximum=0.1
            ),
        )

    data = NS(
        NumberOfResultOperands=3,
        NumberOfCriteria=1,
        NumberOfCompensators=1,
        GetCriterion=lambda _: NS(Name="RMSSpotRadius", NominalValue=0.005, NumberOfOperands=3),
        GetOperand=operand,
        GetCompensator=lambda _: NS(Minimum=45, Maximum=48, Mean=46),
    )
    result = tol._sensitivity(data, 1)
    assert result["operand_count"] == 3 and result["ranked"][0]["max_abs_change"] == 0.4
    assert len(result["ranked"]) == 1
    with pytest.raises(BackendError, match="trials"):
        tol._trials(NS(Values=NS(Rows=101)), "", result)
    events = []
    tool = NS(
        IsRunning=True,
        CanCancel=True,
        Cancel=lambda: events.append("cancel"),
        WaitWithTimeout=lambda _: events.append("wait"),
        Close=lambda: events.append("close"),
    )
    with pytest.raises(BackendError, match="finite"), tol._tool(tool):
        tol._finite(float("nan"))
    assert events == ["cancel", "wait", "close"]


def test_explicit_viewer_rejects_fallback_and_mismatched_metadata(tmp_path: Path) -> None:
    lens = tmp_path / "model.zos"
    lens.write_bytes(b"lens")
    selected = tmp_path / "selected.ztd"
    selected.write_bytes(b"data")
    closed = []
    viewer = NS(IsRunning=False, Succeeded=True, Close=lambda: closed.append(True))
    system = NS(
        Mode="Sequential",
        IsProjectDirectory=False,
        SystemFile=str(lens),
        Tools=NS(OpenToleranceDataViewer=lambda: viewer),
    )
    ops = tol.Tolerances(lambda: system, lambda: None, lambda: "owned")

    def fallback() -> bool:
        viewer.FileName = str(tmp_path / "previous.ztd")
        return True

    viewer.Run = fallback
    with pytest.raises(BackendError, match="selected ZTD"):
        ops.read(file_path=str(selected))
    assert closed == [True]
    viewer.Run = lambda: True
    viewer.Summary = (
        "Units are Millimeters.\nCriterion : RMS Spot Radius in Millimeters\nSampling : 3\n"
        "All compensators will be optimized using Damped Least Squares.\n"
        "Compensator: Thickness  11, Min = -2.0, Max = 2.0\nNumber of trials: 1\nEnd of Run."
    )
    viewer.SensitivityData = NS(
        NumberOfResultOperands=1,
        NumberOfCriteria=1,
        NumberOfCompensators=1,
        GetCriterion=lambda _: NS(Name="RMSSpotRadius", NominalValue=0.01, NumberOfOperands=1),
        GetCompensator=lambda _: NS(Minimum=45, Maximum=48, Mean=46),
        GetOperand=lambda _: NS(
            NumberOfParameters=0,
            OperandType="TTHI",
            Minimum=-0.1,
            Maximum=0.1,
            GetEffectOnCriterion=lambda _: NS(
                EstimatedChangeMinimum=0.001, EstimatedChangeMaximum=0.002
            ),
        ),
    )
    params = [
        NS(Name="SamplingSetting", IsInt=True, IntValue=2),
        NS(Name="NominalValue", IsInt=False, IsDouble=True, DoubleValue=0.01),
    ]
    columns = [
        NS(
            Name="RmsSpotRadius",
            NumberOfParameters=2,
            IsOperand=False,
            GetParameter=params.__getitem__,
        ),
        NS(
            IsOperand=False,
            NumberOfParameters=1,
            GetParameter=lambda _: NS(IsInt=True, Name="Surface", IntValue=11),
        ),
    ]
    viewer.MonteCarloData = NS(
        Values=NS(Rows=1, Cols=3, GetValueAt=lambda i, j: [0.032, 46.1][j]),
        GetMetadata=columns.__getitem__,
    )
    with pytest.raises(BackendError, match="metadata"):
        ops.read(file_path=str(selected))
    params[0].IntValue = 3
    result = ops.read(file_path=str(selected))
    assert result["trials"] == [dict(trial=1, criterion=0.032, compensator=46.1)]
    assert len(closed) == 3
