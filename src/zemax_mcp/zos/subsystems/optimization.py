"""Native sequential optimization and tolerancing operation handlers.

The implementation follows the installed ZOS-API Python examples 01, 03, 14,
and 15.  Every opened system tool is cancelled when still running and closed in
``finally``; long-running global, Hammer, and tolerancing calls support hard
timeouts.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_member, enum_name

from . import tolerances
from .bounded import BoundedOptimization

Accessor = Callable[[], Any]
Operation = Callable[..., Any]

_OPTIMIZATION_ALIASES = {
    "dls": "DampedLeastSquares",
    "damped least squares": "DampedLeastSquares",
    "orthogonal": "OrthogonalDescent",
    "od": "OrthogonalDescent",
}
_CYCLE_NAMES = {
    0: "Automatic",
    1: "Fixed_1_Cycle",
    5: "Fixed_5_Cycles",
    10: "Fixed_10_Cycles",
    50: "Fixed_50_Cycles",
}
_SAVE_COUNTS = {10, 20, 30, 40, 50, 60, 70, 80, 90, 100}
_MAX_TIMEOUT_SECONDS = 300.0
_MAX_TOLERANCE_RUNS = 100


def _member(obj: Any, *names: str, default: Any = ...) -> Any:
    for name in names:
        if isinstance(obj, Mapping) and name in obj:
            return obj[name]
        try:
            return getattr(obj, name)
        except (AttributeError, TypeError):
            pass
    if default is not ...:
        return default
    raise AttributeError(f"none of {names!r} exist on {type(obj).__name__}")


def _call(obj: Any, names: tuple[str, ...], *args: Any) -> Any:
    method = _member(obj, *names)
    if not callable(method):
        raise TypeError(f"{names[0]} on {type(obj).__name__} is not callable")
    return method(*args)


def _bounded_timeout(value: float, operation: str, *, allow_zero: bool = True) -> float:
    timeout = float(value)
    minimum = 0.0 if allow_zero else 0.001
    if not math.isfinite(timeout) or not minimum <= timeout <= _MAX_TIMEOUT_SECONDS:
        detail = f"timeout_seconds must be between {minimum:g} and {_MAX_TIMEOUT_SECONDS:g}"
        raise BackendError(operation, detail)
    return timeout


def _set_cores(tool: Any, cores: int, operation: str) -> int:
    requested = int(cores)
    if requested < 0:
        raise BackendError(operation, "cores cannot be negative")
    maximum = int(_member(tool, "MaxCores", default=0))
    selected = maximum if requested == 0 and maximum > 0 else requested
    if maximum > 0:
        selected = min(selected, maximum)
    if selected > 0 and hasattr(tool, "NumberOfCores"):
        tool.NumberOfCores = selected
    return selected


def _tool_result(tool: Any, **extra: Any) -> dict[str, Any]:
    result = {
        "succeeded": bool(_member(tool, "Succeeded", default=False)),
        "status": str(_member(tool, "Status", default="")),
        "error_message": str(_member(tool, "ErrorMessage", default="")),
    }
    result.update(extra)
    return result


def _finish_tool(tool: Any, *, cancel: bool) -> None:
    if tool is None:
        return
    if cancel and bool(_member(tool, "IsRunning", default=False)):
        method = _member(tool, "Cancel", default=None)
        if callable(method):
            with suppress(Exception):
                method()
        wait = _member(tool, "WaitWithTimeout", default=None)
        if callable(wait) and tool.IsRunning:
            wait(5.0)
    close = _member(tool, "Close", default=None)
    if callable(close):
        with suppress(Exception):
            close()


def _run_tool(tool: Any, operation: str, timeout_seconds: float = 0.0) -> Any:
    timeout = _bounded_timeout(timeout_seconds, operation)
    if timeout > 0:
        return _call(tool, ("RunAndWaitWithTimeout",), timeout)
    return _call(tool, ("RunAndWaitForCompletion",))


class OptimizationTolerancingOperations:
    """Bound native tool operations for one sequential optical system."""

    def __init__(
        self, require_system: Accessor, api: Accessor, ownership: Accessor | None = None
    ) -> None:
        self._require_system = require_system
        self._get_api = api
        self._ownership = ownership

    def _system(self) -> Any:
        return self._require_system()

    def _api(self) -> Any:
        return self._get_api()

    def _tools(self) -> Any:
        return self._system().Tools

    def quick_focus(
        self, criterion: str = "SpotSizeRadial", use_centroid: bool = True
    ) -> dict[str, Any]:
        operation = "quick_focus"
        tool = self._tools().OpenQuickFocus()
        if tool is None:
            raise BackendError(operation, "OpenQuickFocus returned no tool")
        try:
            general = self._api().Tools.General
            criterion_enum = _member(general, "QuickFocusCriterion", "QuickAdjustCriterion")
            tool.Criterion = enum_member(criterion_enum, criterion)
            tool.UseCentroid = bool(use_centroid)
            _run_tool(tool, operation)
            return _tool_result(
                tool,
                criterion=enum_name(tool.Criterion),
                use_centroid=bool(tool.UseCentroid),
            )
        finally:
            _finish_tool(tool, cancel=True)

    def optimize(
        self,
        algorithm: str = "DLS",
        cycles: int = 0,
        method: str | None = None,
        cores: int = 0,
    ) -> dict[str, Any]:
        if method and method.strip().casefold() not in {"local", "dls", "orthogonal"}:
            raise BackendError(
                "optimize", "zemax_optimize runs local optimization; use global_search or hammer"
            )
        requested_cycles = int(cycles)
        if requested_cycles not in _CYCLE_NAMES:
            raise BackendError("optimize", "cycles must be one of 0, 1, 5, 10, or 50")
        tool = self._tools().OpenLocalOptimization()
        if tool is None:
            raise BackendError("optimize", "OpenLocalOptimization returned no tool")
        try:
            namespace = self._api().Tools.Optimization
            tool.Algorithm = enum_member(
                namespace.OptimizationAlgorithm, algorithm, aliases=_OPTIMIZATION_ALIASES
            )
            tool.Cycles = enum_member(namespace.OptimizationCycles, _CYCLE_NAMES[requested_cycles])
            selected_cores = _set_cores(tool, int(cores), "optimize")
            initial = float(_member(tool, "InitialMeritFunction", default=0.0))
            _run_tool(tool, "optimize")
            return _tool_result(
                tool,
                algorithm=enum_name(tool.Algorithm),
                cycles=enum_name(tool.Cycles),
                cores=selected_cores,
                variables=int(_member(tool, "Variables", default=0)),
                targets=int(_member(tool, "Targets", default=0)),
                initial_merit_function=initial,
                final_merit_function=float(_member(tool, "CurrentMeritFunction", default=initial)),
            )
        finally:
            _finish_tool(tool, cancel=True)

    def global_search(
        self,
        algorithm: str = "DLS",
        cores: int = 0,
        solutions_to_save: int = 20,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        operation = "global_search"
        save_count = int(solutions_to_save)
        if save_count not in _SAVE_COUNTS:
            raise BackendError(operation, "solutions_to_save must be 10, 20, ..., or 100")
        tool = self._tools().OpenGlobalOptimization()
        if tool is None:
            raise BackendError(operation, "OpenGlobalOptimization returned no tool")
        try:
            namespace = self._api().Tools.Optimization
            tool.Algorithm = enum_member(
                namespace.OptimizationAlgorithm, algorithm, aliases=_OPTIMIZATION_ALIASES
            )
            tool.NumberToSave = enum_member(namespace.OptimizationSaveCount, f"Save_{save_count}")
            selected_cores = _set_cores(tool, int(cores), operation)
            initial = float(_member(tool, "InitialMeritFunction", default=0.0))
            run_status = _run_tool(tool, operation, float(timeout_seconds))
            # Global is open-ended. Capture counters before cancellation, then wait for
            # the native worker to commit its best result before reading the merits.
            systems = int(_member(tool, "Systems", default=0))
            cycles = int(_member(tool, "Cycles", default=0))
            stopped = False
            if enum_name(run_status) == "TimedOut" and tool.IsRunning:
                if tool.Cancel() is False and tool.IsRunning:
                    raise BackendError(operation, "native global search rejected cancellation")
                if tool.IsRunning:
                    tool.WaitWithTimeout(5.0)
                if tool.IsRunning:
                    raise BackendError(operation, "global search still running after cancellation")
                stopped = True
            merits = []
            current = _member(tool, "CurrentMeritFunction", default=None)
            if callable(current):
                for index in range(1, save_count + 1):
                    with suppress(Exception):
                        merits.append(float(current(index)))
            return _tool_result(
                tool,
                algorithm=enum_name(tool.Algorithm),
                cores=selected_cores,
                solutions_to_save=save_count,
                timeout_seconds=float(timeout_seconds),
                run_status=enum_name(run_status),
                initial_merit_function=initial,
                saved_merit_functions=merits,
                systems=systems,
                cycles=cycles,
                stopped_at_limit=stopped,
                running=bool(tool.IsRunning),
            )
        finally:
            _finish_tool(tool, cancel=True)

    def hammer(
        self,
        algorithm: str = "DLS",
        cores: int = 0,
        target_runtime_minutes: float = 1.0,
        timeout_seconds: float = 120.0,
        automatic: bool = True,
    ) -> dict[str, Any]:
        operation = "hammer"
        timeout = _bounded_timeout(float(timeout_seconds), operation, allow_zero=False)
        target = float(target_runtime_minutes)
        if target <= 0 or target > 60:
            raise BackendError(operation, "target_runtime_minutes must be between 0 and 60")
        tool = self._tools().OpenHammerOptimization()
        if tool is None:
            raise BackendError(operation, "OpenHammerOptimization returned no tool")
        try:
            namespace = self._api().Tools.Optimization
            tool.Algorithm = enum_member(
                namespace.OptimizationAlgorithm, algorithm, aliases=_OPTIMIZATION_ALIASES
            )
            selected_cores = _set_cores(tool, int(cores), operation)
            if hasattr(tool, "AutomaticOptimization"):
                tool.AutomaticOptimization = bool(automatic)
            if hasattr(tool, "TargetRunTimeM"):
                tool.TargetRunTimeM = target
            initial = float(_member(tool, "InitialMeritFunction", default=0.0))
            run_status = _run_tool(tool, operation, timeout)
            return _tool_result(
                tool,
                algorithm=enum_name(tool.Algorithm),
                cores=selected_cores,
                automatic=bool(_member(tool, "AutomaticOptimization", default=automatic)),
                target_runtime_minutes=target,
                timeout_seconds=timeout,
                run_status=enum_name(run_status),
                initial_merit_function=initial,
                final_merit_function=float(_member(tool, "CurrentMeritFunction", default=initial)),
                systems=int(_member(tool, "Systems", default=0)),
            )
        finally:
            _finish_tool(tool, cancel=True)

    def tde_summary(self) -> dict[str, Any]:
        tde = self._system().TDE
        operands = []
        for row in range(1, int(tde.NumberOfOperands) + 1):
            operand = tde.GetOperandAt(row)
            operands.append(
                {
                    "row": row,
                    "operand_type": enum_name(_member(operand, "Type", default="")),
                    "type_name": str(_member(operand, "TypeName", default="")),
                    "minimum": float(_member(operand, "Min", default=0.0)),
                    "maximum": float(_member(operand, "Max", default=0.0)),
                    "minimum_used": bool(_member(operand, "IsMinUsed", default=False)),
                    "maximum_used": bool(_member(operand, "IsMaxUsed", default=False)),
                    "nominal": float(_member(operand, "Nominal", default=0.0)),
                    "nominal_used": bool(_member(operand, "IsNominalUsed", default=False)),
                    "param1": int(_member(operand, "Param1", default=0)),
                    "param2": int(_member(operand, "Param2", default=0)),
                    "param3": int(_member(operand, "Param3", default=0)),
                    "comment": str(_member(operand, "Comment", default="")),
                    "ignore": bool(
                        _member(operand, "IgnoreThisOperandDuringTolerancing", default=False)
                    ),
                }
            )
        return {"number_of_operands": int(tde.NumberOfOperands), "operands": operands}

    def tolerance_wizard(self) -> dict[str, Any]:
        wizard = self._system().TDE.SEQToleranceWizard
        settings = {
            "SurfaceRadius": 0.1,
            "SurfaceThickness": 0.1,
            "SurfaceDecenterX": 0.1,
            "SurfaceDecenterY": 0.1,
            "SurfaceTiltXDegrees": 0.2,
            "SurfaceTiltYDegrees": 0.2,
            "ElementDecenterX": 0.1,
            "ElementDecenterY": 0.1,
            "ElementTiltXDegrees": 0.2,
            "ElementTiltYDegrees": 0.2,
            "IsSurfaceSandAIrregularityUsed": False,
            "IsIndexUsed": False,
            "IsIndexAbbePercentageUsed": False,
        }
        for name, value in settings.items():
            if hasattr(wizard, name):
                setattr(wizard, name, value)
        common = _member(wizard, "CommonSettings", default=wizard)
        _call(common, ("OK", "Apply"))
        result = self.tde_summary()
        result["wizard_applied"] = True
        result["defaults"] = {
            name: value for name, value in settings.items() if hasattr(wizard, name)
        }
        return result

    def run_tolerancing(
        self,
        monte_carlo_runs: int = 20,
        timeout_seconds: float = 30.0,
        save_report: bool = False,
        save_tol_data_file: bool = False,
        tol_data_file: str | None = None,
        criterion: str = "RMSSpotRadius",
        criterion_sampling: int = 3,
        compensation: str = "OptimizeAll_DLS",
    ) -> dict[str, Any]:
        operation = "run_tolerancing"
        runs = monte_carlo_runs
        if type(runs) is not int or not 1 <= runs <= _MAX_TOLERANCE_RUNS:
            raise BackendError(
                operation, f"monte_carlo_runs must be between 1 and {_MAX_TOLERANCE_RUNS}"
            )
        timeout = _bounded_timeout(float(timeout_seconds), operation, allow_zero=False)
        if compensation not in ("OptimizeAll_DLS", "ParaxialFocus", "None"):
            raise BackendError(operation, "invalid compensation")
        expanded = criterion in ("RMSSpotX", "RMSSpotY") or compensation != "OptimizeAll_DLS"
        if expanded:
            if not save_report or save_tol_data_file:
                raise BackendError(operation, "new options require report without ZTD")
            tolerances.owned(self._system(), self._ownership)
        if criterion not in (
            "RMSSpotRadius",
            "RMSWavefront",
            "RMSSpotX",
            "RMSSpotY",
        ) or criterion_sampling not in (2, 3):
            raise BackendError(operation, "invalid criterion or sampling")
        if tol_data_file is not None and not save_tol_data_file:
            raise BackendError(operation, "tolDataFile requires saveTolDataFile")
        system = self._system()
        staged = destination = report = None
        if save_tol_data_file:
            tolerances.owned(system, self._ownership)
            folder = tolerances.lens_folder(system)
            staged = tolerances.fresh(folder, ".ztd")
            destination = (
                tolerances.checked_path(tol_data_file, ".ztd", new=True)
                if tol_data_file is not None
                else tolerances.fresh(folder, ".ztd")
            )
            if destination.parent != folder:
                raise BackendError(operation, "new ZTD must be beside the saved lens")
        if save_report:
            report = tolerances.fresh(tolerances.lens_folder(system), ".txt")
        tool = self._tools().OpenTolerancing()
        if tool is None:
            raise BackendError(operation, "OpenTolerancing returned no tool")
        try:
            namespace = self._api().Tools.Tolerancing
            tool.SetupMode = enum_member(namespace.SetupModes, "Sensitivity")
            tool.Criterion = enum_member(namespace.Criterions, criterion)
            tool.CriterionSampling = criterion_sampling
            tool.CriterionComp = enum_member(namespace.CriterionComps, compensation)
            tool.CriterionCycle = 1
            tool.CriterionField = enum_member(namespace.CriterionFields, "UserDefined")
            tool.NumberOfRuns = runs
            tool.NumberToSave = 0
            tool.IsSaveBestWorstUsed = False
            tool.IsOverlayGraphicsUsed = False
            tool.OpenDataViewer = False
            tool.OutputFile = report.name if report else ""
            tool.SaveTolDataFile = save_tol_data_file
            if staged:
                tool.SetupCache = namespace.SetupCaches.RecomputeAll
                tool.IsShowCompensatorsUsed = True
                tool.TolDataFile = staged.name
            if (
                tool.SaveTolDataFile != save_tol_data_file
                or (staged and tool.TolDataFile != staged.name)
                or tool.OutputFile != (report.name if report else "")
                or tool.Criterion != enum_member(namespace.Criterions, criterion)
                or (
                    expanded
                    and tool.CriterionComp != enum_member(namespace.CriterionComps, compensation)
                )
                or tool.CriterionSampling != criterion_sampling
                or tool.NumberOfRuns != runs
                or tool.NumberToSave != 0
                or tool.IsSaveBestWorstUsed
                or tool.OpenDataViewer
            ):
                raise BackendError(operation, "native tolerance settings rejected")
            status = enum_name(_run_tool(tool, operation, timeout))
            complete = status == "Completed" and tool.Succeeded and not tool.IsRunning
            if staged and not complete:
                raise BackendError(operation, f"{status}: no verified tolerance data")
            if report and complete:
                if Path(str(tool.ResultFilename)) != report:
                    raise BackendError(operation, "native report path mismatch")
                tolerances.checked_path(str(report), ".txt", new=False)
            result = _tool_result(
                tool,
                run_status=status,
                monte_carlo_runs=runs,
                timeout_seconds=timeout,
                setup_mode=enum_name(tool.SetupMode),
                criterion=enum_name(tool.Criterion),
                criterion_sampling=int(tool.CriterionSampling),
                result_filename=str(report) if report and complete else "",
            )
            if expanded:
                # .NET aliases sequential enums to unrelated NONSEQ names.
                result["criterion"] = criterion
                result["compensation"] = compensation
            result["succeeded"] = bool(complete)
        finally:
            _finish_tool(tool, cancel=True)
        if staged and destination:
            result["tol_data_bytes"] = tolerances.publish(staged, destination)
            result["tol_data_file"] = str(destination)
        return result


def build_operation_map(
    require_system: Accessor,
    api: Accessor,
    bounded: BoundedOptimization | None = None,
    ownership: Accessor | None = None,
) -> dict[str, Operation]:
    bounded = bounded or BoundedOptimization(require_system, api)
    ops = OptimizationTolerancingOperations(require_system, api, ownership)
    return {
        "get_variables": bounded.get_variables,
        "set_variable_constraints": bounded.set_variable_constraints,
        "constrained_optimize": bounded.constrained_optimize,
        "multistart_optimize": bounded.multistart_optimize,
        "quick_focus": ops.quick_focus,
        "optimize": ops.optimize,
        "global_search": ops.global_search,
        "hammer": ops.hammer,
        "tde_summary": ops.tde_summary,
        "tolerance_wizard": ops.tolerance_wizard,
        "run_tolerancing": ops.run_tolerancing,
    }


__all__ = ["OptimizationTolerancingOperations", "build_operation_map"]
