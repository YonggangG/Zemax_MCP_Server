"""Owned sequential tolerance editor, input files and native tolerance results."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name

from .zar import _safe_name

Result = dict[str, Any]
Accessor = Callable[[], Any]
_TYPE = {"type": "string", "enum": ["TTHI"], "description": "Thickness tolerance"}
_EDIT = {
    "param1": {"type": "integer", "description": "Physical surface number"},
    "param2": {"type": "integer", "description": "Adjust surface (0 for none)"},
    "minimum": {"type": "number", "description": "Lower thickness deviation in lens units"},
    "maximum": {"type": "number", "description": "Upper thickness deviation in lens units"},
    "ignore": {"type": "boolean", "description": "Ignore during tolerancing"},
    "doNotAdjust": {"type": "boolean", "description": "Do not adjust during inverse tolerancing"},
}
_ROW = {"row": {"type": "integer", "description": "One-based TDE row"}, "expectedType": _TYPE}
_LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 50,
    "default": 10,
    "description": "Maximum ranked sensitivity rows",
}
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    "add_tolerance_operand": (
        "Add a TTHI row on an owned sequential system.",
        "tolerancing",
        {
            "operandType": _TYPE,
            "insertAt": {
                "type": "integer",
                "default": 0,
                "description": "One-based row; 0 appends",
            },
            **_EDIT,
        },
        ("operandType", "param1", "param2", "minimum", "maximum"),
    ),
    "set_tolerance_operand": (
        "Edit active TTHI cells or flags on an owned sequential system.",
        "tolerancing",
        {**_ROW, **_EDIT},
        ("row", "expectedType"),
    ),
    "remove_tolerance_operand": (
        "Remove a checked TTHI row, never the last TDE row.",
        "tolerancing",
        _ROW,
        ("row", "expectedType"),
    ),
    "save_tolerance_file": (
        "Save tolerance inputs and check a scratch reload, without overwriting.",
        "tolerancing",
        {"filePath": {"type": "string", "description": "New absolute .tol path"}},
        ("filePath",),
    ),
    "load_tolerance_file": (
        "Replace owned TDE inputs from trusted native TOL with a verified backup.",
        "tolerancing",
        {
            "filePath": {"type": "string", "description": "Existing absolute trusted .tol path"},
            "backupPath": {
                "type": "string",
                "description": "New absolute .tol path for previous inputs",
            },
            "confirmReplace": {"type": "boolean", "description": "Explicitly confirm replacement"},
        },
        ("filePath", "backupPath", "confirmReplace"),
    ),
    "quick_sensitivity": (
        "Rank RMS spot sensitivity with paraxial focus, sampling 3. No Monte Carlo.",
        "tolerancing",
        {
            "maxOperands": _LIMIT,
            "timeoutSeconds": {
                "type": "number",
                "default": 30,
                "description": "Positive wait up to 300 seconds",
            },
        },
        (),
    ),
    "read_tolerance_data": (
        "Read a specific native RMS ZTD with one thickness compensator, up to 100 trials.",
        "tolerancing",
        {
            "filePath": {
                "type": "string",
                "description": "Absolute trusted .ztd beside the saved lens",
            },
            "maxOperands": _LIMIT,
        },
        ("filePath",),
    ),
}


def _check(ok: bool, detail: str) -> None:
    if not ok:
        raise BackendError("tolerancing", detail)


def owned(system: Any, ownership: Accessor | None) -> Any:
    _check(
        ownership is not None and enum_name(ownership()).lower() == "owned",
        "owned standalone connection required",
    )
    _check(str(system.Mode) == "Sequential", "sequential system required")
    return system


def checked_path(raw: str, suffix: str, *, new: bool) -> Path:
    path = Path(raw)
    _check(
        path.is_absolute()
        and not path.drive.startswith("\\\\")
        and all(_safe_name(p) for p in path.parts[1:])
        and path.suffix.lower() == suffix,
        f"use an absolute local {suffix} path without traversal or device names",
    )
    _check(
        path.parent.is_dir() and not path.is_symlink() and path.resolve() == path,
        "use an existing folder without links or junctions",
    )
    if new:
        _check(not os.path.lexists(path), "output already exists; choose a new filename")
    else:
        _check(path.is_file() and path.stat().st_size > 0, "expected a nonempty file")
    return path


def lens_folder(system: Any) -> Path:
    _check(not system.IsProjectDirectory, "lens projects are not supported")
    path = Path(str(system.SystemFile))
    _check(path.suffix.lower() in (".zos", ".zmx"), "save a local lens first")
    return checked_path(str(path), path.suffix.lower(), new=False).parent


def fresh(folder: Path, suffix: str) -> Path:
    return checked_path(str(folder / f"tol-{uuid4().hex}{suffix}"), suffix, new=True)


def publish(staged: Path, destination: Path) -> int:
    """Publish a verified native output without letting the writer overwrite a supplied path."""
    checked_path(str(staged), destination.suffix.lower(), new=False)
    checked_path(str(destination), destination.suffix.lower(), new=True)
    size = staged.stat().st_size
    if os.name == "nt":
        staged.rename(destination)  # Windows rename fails if the destination already exists.
    else:
        os.link(staged, destination)
        staged.unlink()
    return size


def _finite(value: float) -> float:
    _check(math.isfinite(value), "expected a finite number")
    return float(value)


_CELLS = {
    "param1": "Param1",
    "param2": "Param2",
    "param3": "Param3",
    "minimum": "Min",
    "maximum": "Max",
}
_FLAGS = {
    "ignore": "IgnoreThisOperandDuringTolerancing",
    "do_not_adjust": "DoNotAdjustDuringInverseTolerancing",
}


def _row(row: Any) -> Result:
    values: Result = {"operand_type": enum_name(row.Type), "comment": str(row.Comment or "")}
    for key, name in _CELLS.items():
        if getattr(row, f"Is{name}Used"):
            value = getattr(row, name)
            values[key] = int(value) if key.startswith("param") else _finite(value)
    for key, name in _FLAGS.items():
        values[key] = bool(getattr(row, name))
    return values


def _snapshot(tde: Any) -> list[Result]:
    _check(1 <= tde.NumberOfOperands <= 1000, "expected 1 to 1000 tolerance rows")
    return [_row(tde.GetOperandAt(i)) for i in range(1, tde.NumberOfOperands + 1)]


def _validate(system: Any, values: Result) -> None:
    end = system.LDE.NumberOfSurfaces - 1
    p, q = values["param1"], values["param2"]
    _check(
        type(p) is int and type(q) is int and 1 <= p < end and 0 <= q < end and p != q,
        "invalid TTHI surface or adjust surface",
    )
    low, high = _finite(values["minimum"]), _finite(values["maximum"])
    _check(low <= 0 <= high and low < high, "bounds must span zero with minimum < maximum")
    for key in _FLAGS:
        _check(type(values[key]) is bool, "expected boolean flags")


def _write(row: Any, values: Result) -> None:
    _check(row.IsActive and enum_name(row.Type) == "TTHI", "inactive or wrong operand type")
    for key, name in _CELLS.items():
        if key in values:
            cell = getattr(row, name + "Cell")
            _check(
                getattr(row, f"Is{name}Used") and cell.IsActive and not cell.IsReadOnly,
                f"{name} is inactive or read-only",
            )
    for key, name in (_CELLS | _FLAGS).items():
        if key in values and getattr(row, name) != values[key]:
            setattr(row, name, values[key])
    actual = _row(row)
    _check(all(actual[k] == v for k, v in values.items()), "TTHI settings rejected")


def _insert(tde: Any, index: int, kind: Any, settings: Result) -> None:
    row = tde.AddOperand() if index > tde.NumberOfOperands else tde.InsertNewOperandAt(index)
    _check(
        row is not None and row.OperandNumber == index and row.ChangeType(kind),
        "TDE insertion failed",
    )
    _write(row, settings)


def _existing(tde: Any, row: int, expected_type: str) -> Any:
    _check(
        expected_type == "TTHI" and 1 <= row <= tde.NumberOfOperands,
        "expected TTHI and an existing one-based row",
    )
    entry = tde.GetOperandAt(row)
    _check(
        entry.IsActive and enum_name(entry.Type) == expected_type,
        "inactive or unexpected operand type",
    )
    return entry


def _inspect(system: Any, path: Path) -> list[Result]:
    checked_path(str(path), ".tol", new=False)
    _check(path.stat().st_size <= 2_000_000, "TOL file too large")
    raw = path.read_bytes()
    _check(raw.startswith(b"\xff\xfe") and len(raw) % 2 == 0, "expected a native Unicode TOL file")
    lines = raw.decode("utf-16").splitlines()
    _check(
        2 <= len(lines) <= 2001
        and re.fullmatch(r"VERS \d+", lines[0]) is not None
        and all(line.startswith(("TOL ", "TCMM ")) for line in lines[1:]),
        "unrecognized TOL format",
    )
    records = [line.split() for line in lines[1:] if line.startswith("TOL ")]
    _check(
        1 <= len(records) <= 1000 and all(len(r) >= 6 and r[1] != "SAVE" for r in records),
        "invalid or unsupported TOL rows",
    )
    scratch = system.TheApplication.CreateNewSystem(system.Mode)
    _check(
        scratch is not None and scratch.SystemID != system.SystemID, "no isolated scratch system"
    )
    try:
        _check(scratch.TDE.LoadToleranceFile(str(path)), "native TOL validation failed")
        rows = _snapshot(scratch.TDE)
        _check(
            len(rows) == len(records)
            and all(
                record[1] == row["operand_type"] for record, row in zip(records, rows, strict=True)
            ),
            "incomplete or unsupported TOL contents",
        )
        return rows
    finally:
        _check(scratch.Close(False), "scratch system close failed")


def _save(system: Any, path: Path, rows: list[Result]) -> Result:
    staged = fresh(path.parent, ".tol")
    try:
        system.TDE.SaveToleranceFile(str(staged))
        _check(_inspect(system, staged) == rows, "TOL round trip changed inputs")
        size = publish(staged, path)
        return {"file_path": str(path), "size_bytes": size, "number_of_operands": len(rows)}
    finally:
        staged.unlink(missing_ok=True)


class Tolerances:
    def __init__(self, system: Accessor, api: Accessor, ownership: Accessor) -> None:
        self.system: Accessor = lambda: owned(system(), ownership)
        self.api = api

    def add(
        self,
        *,
        operand_type: str,
        param1: int,
        param2: int,
        minimum: float,
        maximum: float,
        insert_at: int = 0,
        ignore: bool = False,
        do_not_adjust: bool = False,
    ) -> Result:
        s = self.system()
        tde = s.TDE
        before = _snapshot(tde)
        _check(
            operand_type == "TTHI" and 0 <= insert_at <= len(before) < 1000,
            "use TTHI and an existing insertion row, or 0 to append",
        )
        index = insert_at or len(before) + 1
        settings = dict(
            param1=param1,
            param2=param2,
            minimum=minimum,
            maximum=maximum,
            ignore=ignore,
            do_not_adjust=do_not_adjust,
        )
        _validate(s, settings)
        kind = self.api().Editors.TDE.ToleranceOperandType.TTHI
        try:
            _insert(tde, index, kind, settings)
            actual = _row(tde.GetOperandAt(index))
            _check(
                _snapshot(tde) == [*before[: index - 1], actual, *before[index - 1 :]],
                "unexpected TDE insertion",
            )
        except Exception:
            if tde.NumberOfOperands == len(before) + 1:
                tde.RemoveOperandAt(index)
            _check(_snapshot(tde) == before, "TDE insertion rollback failed")
            raise
        return {"row": index, **actual}

    def set(
        self,
        *,
        row: int,
        expected_type: str,
        param1: int | None = None,
        param2: int | None = None,
        minimum: float | None = None,
        maximum: float | None = None,
        ignore: bool | None = None,
        do_not_adjust: bool | None = None,
    ) -> Result:
        s = self.system()
        entry = _existing(s.TDE, row, expected_type)
        before = _row(entry)
        options = dict(
            param1=param1,
            param2=param2,
            minimum=minimum,
            maximum=maximum,
            ignore=ignore,
            do_not_adjust=do_not_adjust,
        )
        changes = {k: v for k, v in options.items() if v is not None}
        _check(bool(changes), "provide a cell or flag to update")
        _validate(s, before | changes)
        try:
            _write(entry, changes)
            actual = _row(entry)
            _check(actual == before | changes, "unexpected TDE changes")
        except Exception:
            changed = {k: v for k, v in before.items() if _row(entry).get(k) != v}
            if changed:
                _write(entry, changed)
            _check(_row(entry) == before, "TDE update rollback failed")
            raise
        return {"row": row, **actual}

    def remove(self, *, row: int, expected_type: str) -> Result:
        tde = self.system().TDE
        _existing(tde, row, expected_type)
        before = _snapshot(tde)
        _check(len(before) > 1, "cannot remove last tolerance row")
        try:
            _check(
                tde.RemoveOperandAt(row) and _snapshot(tde) == before[: row - 1] + before[row:],
                "TDE removal rejected or adjacent rows changed",
            )
        except Exception:
            if tde.NumberOfOperands == len(before) - 1:
                old = before[row - 1]
                _insert(
                    tde,
                    row,
                    self.api().Editors.TDE.ToleranceOperandType.TTHI,
                    {k: v for k, v in old.items() if k in _CELLS or k in _FLAGS},
                )
                tde.GetOperandAt(row).Comment = old["comment"]
            _check(_snapshot(tde) == before, "TDE removal rollback failed")
            raise
        return {
            "removed_row": row,
            "operand_type": expected_type,
            "number_of_operands": len(before) - 1,
        }

    def save(self, *, file_path: str) -> Result:
        s = self.system()
        return _save(s, checked_path(file_path, ".tol", new=True), _snapshot(s.TDE))

    def load(self, *, file_path: str, backup_path: str, confirm_replace: bool) -> Result:
        _check(confirm_replace is True, "confirmReplace must be true")
        s = self.system()
        source = checked_path(file_path, ".tol", new=False)
        backup = checked_path(backup_path, ".tol", new=True)
        before = _snapshot(s.TDE)
        expected = _inspect(s, source)
        _save(s, backup, before)
        try:
            _check(
                s.TDE.LoadToleranceFile(str(source)) and _snapshot(s.TDE) == expected,
                "native TOL replacement or readback failed",
            )
        except Exception:
            _check(
                s.TDE.LoadToleranceFile(str(backup)) and _snapshot(s.TDE) == before,
                "rollback failed; recover from backupPath",
            )
            raise
        return {
            "backup_path": str(backup),
            "number_of_operands": len(expected),
            "previous_count": len(before),
        }

    def quick(self, *, max_operands: int = 10, timeout_seconds: float = 30) -> Result:
        _check(
            0 < timeout_seconds <= 300 and 1 <= max_operands <= 50,
            "invalid timeout or operand limit",
        )
        s = self.system()
        _check(
            1 <= s.TDE.NumberOfOperands <= 1000 and s.MCE.NumberOfConfigurations == 1,
            "requires one configuration and up to 1000 TDE rows",
        )
        path = fresh(lens_folder(s), ".ztd")
        n = self.api().Tools.Tolerancing
        try:
            with _tool(s.Tools.OpenQuickSensitivity()) as tool:
                tool.Criterion = n.QSCriterions.RMSSpotRadius
                tool.Field = n.CriterionFields.UserDefined
                tool.Sampling = 3
                tool.ZTDFile = str(path)
                _check(
                    tool.ValidateCompensators()
                    and tool.Criterion == n.QSCriterions.RMSSpotRadius
                    and tool.Field == n.CriterionFields.UserDefined
                    and tool.Sampling == 3
                    and Path(tool.ZTDFile) == path,
                    "invalid compensators or quick sensitivity settings",
                )
                config = int(tool.Configuration)
                status = enum_name(tool.RunAndWaitWithTimeout(float(timeout_seconds)))
                _check(
                    status == "Completed" and tool.Succeeded and not tool.IsRunning,
                    f"quick sensitivity failed ({status})",
                )
            result = _view(s, path, max_operands, quick=True)
            result["configuration"] = config
            return result
        finally:
            path.unlink(missing_ok=True)

    def read(self, *, file_path: str, max_operands: int = 10) -> Result:
        _check(1 <= max_operands <= 50, "maxOperands must be 1 to 50")
        s = self.system()
        path = checked_path(file_path, ".ztd", new=False)
        _check(path.parent == lens_folder(s), "use a ZTD beside the saved lens")
        return _view(s, path, max_operands, quick=False)


@contextmanager
def _tool(tool: Any) -> Iterator[Any]:
    _check(tool is not None, "native tool unavailable")
    try:
        yield tool
    finally:
        try:
            if tool.IsRunning and tool.CanCancel:
                tool.Cancel()
                if tool.IsRunning:
                    tool.WaitWithTimeout(5.0)
        finally:
            _check(tool.Close() is not False, "native tool close failed")


def _parameters(column: Any) -> Result:
    _check(0 <= column.NumberOfParameters <= 32, "invalid metadata count")
    result: Result = {}
    for i in range(column.NumberOfParameters):
        p = column.GetParameter(i)
        if p.IsInt:
            result[enum_name(p.Name)] = int(p.IntValue)
        elif p.IsDouble:
            result[enum_name(p.Name)] = _finite(p.DoubleValue)
    return result


def _sensitivity(data: Any, limit: int) -> Result:
    count = int(data.NumberOfResultOperands)
    _check(
        1 <= count <= 1000 and data.NumberOfCriteria == 1 and data.NumberOfCompensators == 1,
        "expected one criterion, one compensator and 1 to 1000 results",
    )
    criterion = data.GetCriterion(0)
    _check(criterion.NumberOfOperands == count, "inconsistent sensitivity row count")
    ranked: list[Result] = []
    for i in range(count):
        operand = data.GetOperand(i)
        effect = operand.GetEffectOnCriterion(0)
        low = _finite(effect.EstimatedChangeMinimum)
        high = _finite(effect.EstimatedChangeMaximum)
        ranked.append(
            {
                "result_index": i,
                "operand_type": enum_name(operand.OperandType),
                "parameters": _parameters(operand),
                "minimum": _finite(operand.Minimum),
                "maximum": _finite(operand.Maximum),
                "change_at_minimum": low,
                "change_at_maximum": high,
                "max_abs_change": max(abs(low), abs(high)),
            }
        )
    ranked.sort(key=lambda r: r["max_abs_change"], reverse=True)
    comp = data.GetCompensator(0)
    return {
        "criterion": enum_name(criterion.Name),
        "nominal": _finite(criterion.NominalValue),
        "operand_count": count,
        "ranked": ranked[:limit],
        "sensitivity_compensator": {
            "minimum": _finite(comp.Minimum),
            "maximum": _finite(comp.Maximum),
            "mean": _finite(comp.Mean),
        },
    }


def _view(system: Any, path: Path, limit: int, *, quick: bool) -> Result:
    checked_path(str(path), ".ztd", new=False)
    _check(path.stat().st_size <= 16_000_000, "ZTD exceeds 16 MB")
    with _tool(system.Tools.OpenToleranceDataViewer()) as viewer:
        # R1.01: synchronous Run; a basename is not a valid file selection.
        viewer.FileName = str(path)
        _check(
            Path(viewer.FileName) == path
            and viewer.Run()
            and viewer.Succeeded
            and not viewer.IsRunning
            and Path(viewer.FileName) == path,
            "native viewer did not load the selected ZTD",
        )
        summary = str(viewer.Summary)
        result = _sensitivity(viewer.SensitivityData, limit)
        sampling = re.search(r"(?m)^Sampling\s*:\s*([23])\s*$", summary)
        spot = result["criterion"] == "RMSSpotRadius"
        label = "RMS Spot Radius in Millimeters" if spot else "RMS Wavefront Error in waves"
        _check(
            (spot or result["criterion"] == "RMSWavefront")
            and label in summary
            and "Units are Millimeters." in summary
            and "End of Run." in summary
            and sampling is not None,
            "unsupported native summary or criterion",
        )
        assert sampling is not None
        result.update(
            criterion_units="Millimeters" if spot else "waves",
            lens_units="Millimeters",
            criterion_sampling=int(sampling[1]),
        )
        if quick:
            _check(
                spot
                and result["criterion_sampling"] == 3
                and "Paraxial Focus compensation only." in summary
                and "Monte Carlo Analysis:" not in summary,
                "unverified paraxial focus compensation",
            )
            result.update(compensation="ParaxialFocus", field="UserDefined", monte_carlo_runs=0)
        else:
            result.update(_trials(viewer.MonteCarloData, summary, result))
        return result


def _trials(mc: Any, summary: str, result: Result) -> Result:
    matrix = mc.Values
    count = int(matrix.Rows)
    surface = re.search(r"Compensator: Thickness\s+(\d+),", summary)
    trials = re.search(r"Number of trials:\s*(\d+)\b", summary)
    _check(
        1 <= count <= 100
        and matrix.Cols == 2 + result["operand_count"]
        and trials is not None
        and int(trials[1]) == count
        and surface is not None
        and "All compensators will be optimized using Damped Least Squares." in summary,
        "expected 1 to 100 trials and one optimized thickness compensator",
    )
    assert surface is not None
    criterion = mc.GetMetadata(0)
    comp = mc.GetMetadata(1)
    params = _parameters(criterion)
    compensation = _parameters(comp)
    label = "RmsSpotRadius" if result["criterion"] == "RMSSpotRadius" else "RmsWavefrontError"
    _check(
        not criterion.IsOperand
        and enum_name(criterion.Name) == label
        and params.get("NominalValue") == result["nominal"]
        and params.get("SamplingSetting") == result["criterion_sampling"]
        and not comp.IsOperand
        and compensation.get("Surface") == int(surface[1]),
        "ZTD column metadata mismatch",
    )
    return {
        "monte_carlo_runs": count,
        "criterion_metadata": params,
        "compensation": "OptimizeAll_DLS",
        "thickness_compensator": compensation,
        "trials": [
            {
                "trial": i + 1,
                "criterion": _finite(matrix.GetValueAt(i, 0)),
                "compensator": _finite(matrix.GetValueAt(i, 1)),
            }
            for i in range(count)
        ],
    }


def build_operation_map(
    system: Accessor, api: Accessor, ownership: Accessor
) -> dict[str, Callable[..., Any]]:
    ops = Tolerances(system, api, ownership)
    return {
        "add_tolerance_operand": ops.add,
        "remove_tolerance_operand": ops.remove,
        "set_tolerance_operand": ops.set,
        "save_tolerance_file": ops.save,
        "load_tolerance_file": ops.load,
        "quick_sensitivity": ops.quick,
        "read_tolerance_data": ops.read,
    }
