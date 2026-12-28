"""Independent uniform TTHI sampling, distinct from native criterion Monte Carlo."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, ValidationError, model_validator

from zemax_mcp.errors import BackendError

from .diagnostics import finite, require
from .engineering import supported
from .optimization import OptimizationTolerancingOperations
from .review import Data, coordinates, isolated, run
from .review_models import UNITS, Index, Model, Spec, digest, schema
from .snapshots import scratch


class Thickness(Model):
    surface: Index
    halfWidthMm: float = Field(gt=0, le=5)


class Study(Model):
    spec: Spec
    table: list[Thickness] = Field(min_length=1, max_length=8)
    requireTdeMatch: bool = False
    distribution: Literal["uniformIndependent"] = "uniformIndependent"
    temperatureC: float
    runs: int = Field(ge=1, le=100)
    seed: int = Field(ge=0, le=2147483647)
    travelLimitMm: float | None = Field(default=None, gt=0, le=10)
    minimumYield: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_table(self) -> Study:
        if len(set(v.surface for v in self.table)) != len(self.table):
            raise ValueError("duplicate thickness row")
        if len(self.spec.requirements) > 8:
            raise ValueError("at most eight rules")
        return self


class Comparison(Model):
    baselineId: str
    candidateId: str
    study: Study
    minimumDelta: float = Field(ge=-1, le=1)
    validationSeed: int = Field(ge=0, le=2147483647)


SPECS = {
    "yield_study": (
        "Full spec on independent thickness draws, not native criterion yield.",
        "tolerancing",
        {"request": schema(Study)},
        ("request",),
    )
}


def counts(verdicts: list[str], target: float) -> Data:
    n = len(verdicts)
    ok = verdicts.count("PASS")
    failed = verdicts.count("FAIL")
    valid = ok + failed
    missing = n - valid
    lo = ok / n if n else None
    hi = (ok + missing) / n if n else None
    interval = None
    if n and not missing:
        p = ok / n
        z = 1.95996398454
        d = 1 + z * z / n
        center = (p + z * z / (2 * n)) / d
        w = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
        interval = [max(0.0, center - w), min(1.0, center + w)]
    return {
        "attempted": n,
        "valid": valid,
        "passed": ok,
        "failed": failed,
        "unresolved": missing,
        "yield": lo if interval else None,
        "bounds": [lo, hi],
        "wilson95": interval,
        "denominator": "all attempted",
        "verdict": "UNKNOWN"
        if not interval
        else "PASS"
        if interval[0] >= target
        else "FAIL"
        if interval[1] < target
        else "INCONCLUSIVE",
    }


def summarize(values: list[float]) -> Data | None:
    if not values:
        return None
    ordered = sorted(values)

    def quantile(p: float) -> float:
        x = (len(values) - 1) * p
        i = int(x)
        return ordered[i] + (x - i) * (ordered[math.ceil(x)] - ordered[i])

    return {
        "n": len(values),
        "p05": quantile(0.05),
        "median": quantile(0.5),
        "p95": quantile(0.95),
        "min": ordered[0],
        "max": ordered[-1],
    }


def evaluate(s: Any, api: Callable[[], Any], owner: Any, q: Study, offsets: list[float]) -> Data:
    with scratch(s) as trial:
        for row, dx in zip(q.table, offsets, strict=True):
            surface = trial.LDE.GetSurfaceAt(row.surface)
            expected = surface.Thickness + dx
            surface.Thickness = expected
            require(abs(surface.Thickness - expected) < 1e-9, "thickness mismatch")
        travel = None
        clipped = False
        if q.travelLimitMm is not None:
            image = trial.LDE.GetSurfaceAt(trial.LDE.NumberOfSurfaces - 2)
            base = image.Thickness
            focus = OptimizationTolerancingOperations(lambda: trial, api).quick_focus()
            require(focus["succeeded"], "focus failed")
            desired = finite(image.Thickness - base)
            travel = max(-q.travelLimitMm, min(q.travelLimitMm, desired))
            clipped = abs(desired) > q.travelLimitMm
            image.Thickness = base + travel
            require(
                image.Thickness > 0 and abs(image.Thickness - base - travel) < 1e-9, "invalid focus"
            )
        report = run(trial, api, owner, q.spec)
        return {
            "verdict": report["verdict"],
            "travelMm": travel,
            "clipped": clipped,
            "margins": {
                r["id"]: r["margin"] if r["complete"] else None for r in report["requirements"]
            },
        }


def study(
    s: Any, api: Callable[[], Any], owner: Any, q: Study, *, sensitivity: bool = True
) -> Data:
    supported(s, api, owner)
    last = s.LDE.NumberOfSurfaces - 2
    require(s.SystemData.Environment.Temperature == q.temperatureC, "temperature mismatch")
    for row in q.table:
        require(
            row.surface <= last and (row.surface < last or q.travelLimitMm is None),
            "invalid or compensated surface",
        )
        r = s.LDE.GetSurfaceAt(row.surface)
        require(
            str(r.ThicknessCell.Solve) == "Fixed" and r.Thickness > row.halfWidthMm,
            "requires fixed positive space",
        )
    if q.travelLimitMm is not None:
        require(
            str(s.LDE.GetSurfaceAt(last).ThicknessCell.Solve) == "Fixed", "fixed image gap required"
        )
    if q.requireTdeMatch:
        native = OptimizationTolerancingOperations(lambda: s, api).tde_summary()["operands"]
        active = [
            r for r in native if not r["ignore"] and r["operand_type"] not in ("BLNK", "TOFF")
        ]
        require(len(active) == len(q.table), "expected only requested TTHI rows")
        for r0, row in zip(active, q.table, strict=True):
            require(
                r0["operand_type"] == "TTHI"
                and r0["param1"] == row.surface
                and not r0["param2"]
                and r0["minimum"] == -row.halfWidthMm
                and r0["maximum"] == row.halfWidthMm,
                "TDE table mismatch",
            )
    zero = [0.0] * len(q.table)
    nominal = evaluate(s, api, owner, q, zero)
    effects = []
    if sensitivity:
        for i, row in enumerate(q.table):
            for sign in (-1, 1):
                dx = zero.copy()
                dx[i] = row.halfWidthMm * sign
                try:
                    perturbed = evaluate(s, api, owner, q, dx)
                except Exception:
                    perturbed = {"margins": {}}
                for key, v in nominal["margins"].items():
                    x = perturbed["margins"].get(key)
                    effects.append(
                        {
                            "id": key,
                            "surface": row.surface,
                            "offsetMm": dx[i],
                            "marginLoss": None if v is None or x is None else v - x,
                        }
                    )
    rng = random.Random(q.seed)
    samples = []
    for _ in range(q.runs):
        draw = [rng.uniform(-r.halfWidthMm, r.halfWidthMm) for r in q.table]
        try:
            samples.append(evaluate(s, api, owner, q, draw))
        except Exception:
            samples.append({"verdict": "UNKNOWN", "travelMm": None, "clipped": None, "margins": {}})
    outcomes = [x["verdict"] for x in samples]
    summary = counts(outcomes, q.minimumYield)
    if nominal["verdict"] != "PASS":
        summary["verdict"] = "NOMINAL_" + nominal["verdict"]
    return {
        "schemaVersion": "1.0",
        "kind": "Python uniform thickness study; full spec, not native TDE Monte Carlo",
        "requested": q.runs,
        "studyHash": digest(q.model_dump()),
        "specHash": digest(q.spec.model_dump()),
        "minimumYield": q.minimumYield,
        "tdeMatched": q.requireTdeMatch,
        "contextHash": digest(
            [
                coordinates(s),
                [str(s.LDE.GetSurfaceAt(i).TypeName) for i in range(s.LDE.NumberOfSurfaces)],
                s.SystemData.Environment.Pressure,
                s.SystemData.Environment.AdjustIndexToEnvironment,
                str(s.SystemData.Aperture.ApertureType),
                s.SystemData.Aperture.ApertureValue,
            ]
        ),
        "table": [r.model_dump() for r in q.table],
        "seed": q.seed,
        "temperatureC": q.temperatureC,
        "distribution": q.distribution,
        "nominal": nominal,
        "summary": summary,
        "outcomes": outcomes,
        "travelLimitMm": q.travelLimitMm,
        "compensatorMm": summarize([x["travelMm"] for x in samples if x["travelMm"] is not None]),
        "saturated": sum(x["clipped"] is True for x in samples),
        "rules": [
            {
                "id": rule.id,
                "unit": rule.unit or UNITS.get(rule.metric),
                "margin": summarize(
                    [
                        x["margins"][rule.id]
                        for x in samples
                        if x["margins"].get(rule.id) is not None
                    ]
                ),
                "sensitivity": sorted(
                    [e for e in effects if e["id"] == rule.id],
                    key=lambda e: e["marginLoss"] if e["marginLoss"] is not None else -math.inf,
                    reverse=True,
                ),
            }
            for rule in q.spec.requirements
        ],
    }


def paired(a: Data, b: Data, minimum: float) -> Data:
    require(
        a["studyHash"] == b["studyHash"] and a["contextHash"] == b["contextHash"],
        "incomparable settings",
    )
    n = len(a["outcomes"])
    checkable = (
        n
        and len(b["outcomes"]) == n
        and all(
            x["nominal"]["verdict"] == "PASS" and not x["summary"]["unresolved"] for x in (a, b)
        )
    )
    if not checkable:
        return {"verdict": "INCONCLUSIVE"}
    gains = sum(
        x == "FAIL" and y == "PASS" for x, y in zip(a["outcomes"], b["outcomes"], strict=True)
    )
    losses = sum(
        x == "PASS" and y == "FAIL" for x, y in zip(a["outcomes"], b["outcomes"], strict=True)
    )
    delta = (gains - losses) / n
    radius = math.sqrt(2 * math.log(40) / n)
    lo = max(-1.0, delta - radius)
    hi = min(1.0, delta + radius)
    return {
        "delta": delta,
        "gains": gains,
        "losses": losses,
        "hoeffding95": [lo, hi],
        "verdict": "PASS"
        if lo >= minimum and b["summary"]["verdict"] == "PASS"
        else "FAIL"
        if hi < minimum
        else "INCONCLUSIVE",
    }


def compare_yield(v: Any, *, request: Data) -> Data:
    from .candidates import loaded

    q = Comparison.model_validate(request)
    require(
        q.validationSeed != q.study.seed and q.baselineId != q.candidateId,
        "distinct seeds and checkpoints required",
    )
    rounds = []
    for seed in (q.study.seed, q.validationSeed):
        reports = []
        for key in (q.baselineId, q.candidateId):
            with loaded(v, key) as s:
                reports.append(
                    study(
                        s,
                        v.backend._api,
                        v.backend.ownership,
                        q.study.model_copy(update={"seed": seed}),
                        sensitivity=False,
                    )
                )
        rounds.append(
            {
                "seed": seed,
                "baseline": reports[0]["summary"],
                "candidate": reports[1]["summary"],
                "paired": paired(reports[0], reports[1], q.minimumDelta),
            }
        )
    return {"rounds": rounds, "recommend": all(r["paired"]["verdict"] == "PASS" for r in rounds)}


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def execute(*, request: Data) -> Data:
        try:
            q = Study.model_validate(request)
        except ValidationError as e:
            raise BackendError("yield_study", e.errors()[0]["msg"]) from None
        with isolated(system(), ownership()) as (s, design):
            return {**study(s, api, ownership(), q), "source": design.model_dump()}

    return {"yield_study": execute}
