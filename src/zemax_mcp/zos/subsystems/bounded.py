"""Worker-confined continuous LDE optimization against the current native MFE."""

from __future__ import annotations

import logging
import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from zemax_mcp.zos.adapters.enums import enum_member, enum_name
from zemax_mcp.zos.jobs import Job

Key = tuple[int, str]
Bounds = tuple[float, float]
FREE = (-math.inf, math.inf)


@dataclass
class Variable:
    key: Key
    cell: Any
    bounds: Bounds

    @property
    def value(self) -> float:
        return float(self.cell.DoubleValue)

    def describe(self, number: int) -> dict[str, Any]:
        lo, hi = self.bounds
        kind = {
            (True, True): "MinAndMax",
            (True, False): "MinOnly",
            (False, True): "MaxOnly",
            (False, False): "Unconstrained",
        }
        return {
            "variable_number": number,
            "surface_number": self.key[0],
            "column": self.key[1],
            "value": self.value,
            "header": str(self.cell.Header),
            "constraint": kind[math.isfinite(lo), math.isfinite(hi)],
            "minimum": lo if math.isfinite(lo) else None,
            "maximum": hi if math.isfinite(hi) else None,
        }


def _parse(spec: dict[str, Any]) -> Bounds:
    required = {
        "MinOnly": {"min"},
        "MaxOnly": {"max"},
        "MinAndMax": {"min", "max"},
        "Unconstrained": set(),
    }.get(spec.get("constraint", ""))
    if required is None or set(spec) != required | {"variableNumber", "constraint"}:
        raise ValueError("provide exactly the min/max fields required by the constraint")
    for field in required:
        if type(spec[field]) not in (float, int) or not math.isfinite(spec[field]):
            raise ValueError("bounds must be finite numbers")
    lo, hi = float(spec.get("min", -math.inf)), float(spec.get("max", math.inf))
    if lo > hi:
        raise ValueError("minimum exceeds maximum")
    return lo, hi


class _Stopped(Exception):
    pass


class Problem:
    def __init__(self, system: Any, variables: list[Variable]) -> None:
        self.variables = variables
        self.original = [v.value for v in variables]
        if not variables or not all(map(math.isfinite, self.original)):
            raise ValueError("expected finite continuous LDE variable solves")
        self.lower = [v.bounds[0] for v in variables]
        self.upper = [v.bounds[1] for v in variables]
        self.editor = system.MFE
        self.rows: list[tuple[Any, float, float]] = []
        for i in range(1, self.editor.NumberOfOperands + 1):
            row = self.editor.GetOperandAt(i)
            # OpticStudio returns NaN for inactive weight cells, including BLNK and CONF.
            if hasattr(row, "GetCellAt") and not row.GetCellAt(11).IsActive:
                continue
            weight = float(row.Weight)
            if not math.isfinite(weight) or weight < 0:
                raise ValueError("negative/Lagrange or nonfinite weights are unsupported")
            if weight > 0:
                self.rows.append((row, weight, float(row.Target)))
        if not self.rows:
            raise ValueError("at least one positive-weight merit operand is required")
        if len(variables) > 256 or len(variables) * len(self.rows) > 2_000_000:
            raise ValueError("too many variables or Jacobian entries for the Python solver")
        self.total = sum(w for _, w, _ in self.rows)
        self.merit = math.inf
        self.calls = 0

    def write(self, x: list[float]) -> None:
        for v, value in zip(self.variables, x, strict=True):
            if value != v.value:
                v.cell.DoubleValue = value
            if not math.isclose(v.value, value, rel_tol=1e-12, abs_tol=1e-14):
                raise ValueError(f"variable {v.key} did not accept {value}")

    def evaluate(self, x: list[float]) -> list[float]:
        for v, value in zip(self.variables, x, strict=True):
            if not math.isfinite(value) or not v.bounds[0] <= value <= v.bounds[1]:
                raise ValueError(f"trial outside bounds for {v.key}")
        self.write(x)
        self.merit = float(self.editor.CalculateMeritFunction())
        self.calls += 1
        residuals = [
            math.sqrt(w / self.total) * (float(r.Value) - target) for r, w, target in self.rows
        ]
        if (
            not math.isfinite(self.merit)
            or self.merit < 0
            or not all(map(math.isfinite, residuals))
        ):
            raise ValueError("invalid native merit or operand value")
        for v in self.variables:
            if not v.bounds[0] <= v.value <= v.bounds[1]:
                raise ValueError(f"native readback outside bounds for {v.key}")
        return residuals

    def rollback(self) -> None:
        self.write(self.original)
        self.editor.CalculateMeritFunction()

    def project(self, x: list[float]) -> list[float]:
        return [
            min(hi, max(lo, val)) for lo, hi, val in zip(self.lower, self.upper, x, strict=True)
        ]


def _glass_choices(system: Any) -> list[tuple[Any, list[str]]]:
    choices = []
    catalogs = system.SystemData.MaterialCatalogs
    active = {str(name) for name in catalogs.GetCatalogsInUse() if name}
    for i in range(1, system.LDE.NumberOfSurfaces - 1):
        row = system.LDE.GetSurfaceAt(i)
        cell = row.MaterialCell
        if enum_name(cell.Solve) != "MaterialSubstitute":
            continue
        catalog = str(cell.GetSolveData()._S_MaterialSubstitute.Catalog)
        if catalog not in active:
            continue
        names = [str(name) for name in catalogs.GetMaterialsInCatalog(catalog) if name]
        if row.Material in names and len(names) > 1:
            choices.append((row, names))
    return choices


def _set_glasses(choices: list[tuple[Any, list[str]]], names: list[str]) -> None:
    for (row, _), name in zip(choices, names, strict=True):
        if row.Material != name:
            row.Material = name
        if row.Material != name or enum_name(row.MaterialCell.Solve) != "MaterialSubstitute":
            raise ValueError("glass or substitute solve did not survive assignment")


class BoundedOptimization:
    def __init__(self, system: Callable[[], Any], api: Callable[[], Any]) -> None:
        self.system = system
        self.api = api
        self.reset()

    def reset(self) -> None:
        self.bounds: dict[Key, Bounds] = {}
        self.layout: tuple[Any, ...] = ()
        self.checkpoint: tuple[Any, ...] | None = None
        self.trials = 0

    def scan(self) -> list[Variable]:
        system = self.system()
        if enum_name(getattr(system, "Mode", "Sequential")) != "Sequential":
            raise ValueError("custom optimization requires a sequential system")
        lde = system.LDE
        columns = self.api().Editors.LDE.SurfaceColumn
        first = int(getattr(lde, "MinColumn", getattr(lde, "FirstColumn", 1)))
        last = int(getattr(lde, "MaxColumn", getattr(lde, "LastColumn", 10)))
        variables = []
        for i in range(lde.NumberOfSurfaces):
            row = lde.GetSurfaceAt(i)
            for col in range(first, last + 1):
                if hasattr(row, "GetCellAt"):
                    cell = row.GetCellAt(col)
                else:
                    cell = row.GetSurfaceCell(enum_member(columns, col))
                if cell is None or not cell.IsActive or enum_name(cell.Solve) != "Variable":
                    continue
                if enum_name(cell.DataType) != "Double" or getattr(cell, "IsReadOnly", False):
                    raise ValueError(f"unsupported variable cell at surface {i}, column {col}")
                key = (i, enum_name(enum_member(columns, col)))
                variables.append(Variable(key, cell, self.bounds.get(key, FREE)))
        layout = (
            getattr(system, "SystemID", None),
            lde.NumberOfSurfaces,
            tuple((v.key, str(v.cell.Header)) for v in variables),
        )
        if self.layout and self.layout != layout:
            stale = bool(self.bounds)
            self.reset()
            if stale:
                raise ValueError("variable layout changed; bounds cleared, rescan and set again")
        self.layout = layout
        return variables

    def get_variables(self) -> dict[str, Any]:
        variables = self.scan()
        return {
            "number_of_variables": len(variables),
            "variables": [v.describe(i) for i, v in enumerate(variables, 1)],
            "native_hard_constraints_supported": False,
            "constraint_note": "Session bounds apply only to constrained and multistart "
            "optimization; Radius is the LDE radius, not curvature.",
        }

    def set_variable_constraints(self, constraints: list[dict[str, Any]]) -> dict[str, Any]:
        variables = self.scan()
        if not constraints:
            raise ValueError("provide at least one variable constraint")
        updated = self.bounds.copy()
        seen: set[int] = set()
        for item in constraints:
            number = item.get("variableNumber")
            if type(number) is not int or not 1 <= number <= len(variables) or number in seen:
                raise ValueError("invalid or duplicate variableNumber; call zemax_get_variables")
            seen.add(number)
            key = variables[number - 1].key
            bounds = _parse(item)
            if bounds == FREE:
                updated.pop(key, None)
            else:
                updated[key] = bounds
        self.bounds = updated
        self.checkpoint = None
        return self.get_variables()

    def constrained_optimize(
        self,
        *,
        max_iterations: int = 200,
        initial_mu: float = 0.001,
        delta: float = 1e-7,
        use_broyden_update: bool = True,
        max_restarts: int = 2,
    ) -> dict[str, Any]:
        from .lm import solve

        if not 1 <= max_iterations <= 5000 or not 0 <= max_restarts <= 20:
            raise ValueError("maxIterations must be 1..5000 and maxRestarts 0..20")
        self.checkpoint = None
        p = Problem(self.system(), self.scan())
        start = p.project(p.original)
        try:
            p.evaluate(start)
            initial = p.merit
            result = solve(
                p.evaluate,
                start,
                p.lower,
                p.upper,
                max_iterations=max_iterations,
                initial_mu=initial_mu,
                delta=delta,
                use_broyden_update=use_broyden_update,
                max_restarts=max_restarts,
            )
            p.evaluate(result["x"])
            if p.merit > initial:
                raise ValueError("native merit worsened; reverting changes")
            return {
                **result,
                "initial_merit": initial,
                "final_merit": p.merit,
                "projected_start": start != p.original,
                "native_evaluations": p.calls,
            }
        except Exception:
            p.rollback()
            raise

    def _fingerprint(self, p: Problem, glasses: list[str]) -> tuple[Any, ...]:
        return (
            self.layout,
            tuple(p.original),
            tuple(glasses),
            tuple(sorted(self.bounds.items())),
            tuple((enum_name(row.Type), w, target) for row, w, target in p.rows),
        )

    def multistart_optimize(
        self,
        *,
        job: Job,
        max_trials: int = 100,
        lm_iterations_per_trial: int = 50,
        initial_lm_iterations: int = 200,
        randomization_percent: float = 5,
        initial_mu: float = 0.001,
        delta: float = 1e-7,
        use_broyden_update: bool = True,
        max_restarts: int = 0,
        constrained_only: bool = False,
        glass_substitution_probability: float = 0.5,
        progress_interval: int = 0,
        resume: bool = False,
    ) -> dict[str, Any]:
        from .lm import solve

        if not (
            1 <= max_trials <= 10000
            and 1 <= lm_iterations_per_trial <= 5000
            and 0 <= initial_lm_iterations <= 5000
            and 0 <= max_restarts <= 20
            and 0 <= randomization_percent <= 100
            and progress_interval >= 0
            and 0 <= glass_substitution_probability <= 1
            and 0 < delta < math.inf
            and 0 < initial_mu < math.inf
        ):
            raise ValueError("invalid multistart limits, damping, delta or probability")
        system = self.system()
        p = Problem(system, self.scan())
        choices = _glass_choices(system)
        original_glass = [str(row.Material) for row, _ in choices]
        if resume and self.checkpoint != self._fingerprint(p, original_glass):
            raise ValueError("no matching multistart checkpoint; start with resume=false")
        if not resume:
            self.trials = 0
        self.checkpoint = None
        rng = random.Random()
        best, glasses = p.project(p.original), original_glass
        substitutions = 0
        completed = 0
        state = "completed"

        def evaluate(x: list[float]) -> list[float]:
            if job.cancel.is_set():
                raise _Stopped
            return p.evaluate(x)

        try:
            p.evaluate(best)
            initial = score = p.merit
            job.update(
                initial_merit=initial,
                best_merit=score,
                max_trials=max_trials,
                eligible_glasses=len(choices),
                resumed=resume,
                total_trials=self.trials,
            )
            try:
                for index in range(
                    0 if not resume and initial_lm_iterations else 1, max_trials + 1
                ):
                    if job.cancel.is_set():
                        raise _Stopped
                    trial, materials = best.copy(), glasses.copy()
                    if index:
                        for i, (x, v) in enumerate(zip(best, p.variables, strict=True)):
                            if constrained_only and v.bounds == FREE:
                                continue
                            width = v.bounds[1] - v.bounds[0]
                            span = width if math.isfinite(width) else abs(x) or 1.0
                            trial[i] += rng.uniform(-1, 1) * span * randomization_percent / 100
                        if choices and rng.random() < glass_substitution_probability:
                            i = rng.randrange(len(choices))
                            materials[i] = rng.choice(
                                [s for s in choices[i][1] if s != materials[i]]
                            )
                            substitutions += 1
                    _set_glasses(choices, materials)
                    result = solve(
                        evaluate,
                        p.project(trial),
                        p.lower,
                        p.upper,
                        max_iterations=lm_iterations_per_trial if index else initial_lm_iterations,
                        initial_mu=initial_mu,
                        delta=delta,
                        use_broyden_update=use_broyden_update,
                        max_restarts=0 if index else max_restarts,
                    )
                    evaluate(result["x"])
                    if p.merit < score:
                        score, best, glasses = p.merit, result["x"], materials
                    else:
                        _set_glasses(choices, glasses)
                        p.write(best)
                    completed = index
                    job.update(
                        trials_completed=index,
                        total_trials=self.trials + index,
                        best_merit=score,
                        native_evaluations=p.calls,
                    )
                    if progress_interval and index and index % progress_interval == 0:
                        logging.getLogger(__name__).info("trial %d best merit %.8g", index, score)
            except _Stopped:
                state = "stopped"
            _set_glasses(choices, glasses)
            p.evaluate(best)
            if not math.isclose(p.merit, score, rel_tol=1e-8, abs_tol=1e-12):
                raise ValueError("best merit could not be reproduced")
            p.original = [v.value for v in p.variables]
            self.checkpoint = self._fingerprint(p, glasses)
            self.trials += completed
            return {
                "state": state,
                "trials_completed": completed,
                "total_trials": self.trials,
                "best_merit": p.merit,
                "native_evaluations": p.calls,
                "x": best,
                "glass_trials": substitutions,
                "eligible_glasses": len(choices),
            }
        except Exception:
            _set_glasses(choices, original_glass)
            p.rollback()
            raise
