"""Cooperative, one-native-cycle-at-a-time search on immutable checkpoint inputs."""

from __future__ import annotations

import math
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from pydantic import Field

from .audit import Policy, audit
from .optimization import OptimizationTolerancingOperations
from .review import run
from .review_models import Model, Spec, digest
from .snapshots import Data, Snapshots, check, scratch


class Budget(Model):
    maxCycles: int = Field(default=5, ge=1, le=20)
    maxCandidates: int = Field(default=5, ge=1, le=20)
    maxSeconds: float = Field(default=180, gt=0, le=1800)
    stagnation: int = Field(default=2, ge=1, le=20)
    algorithm: Literal["DLS", "Orthogonal"] = "DLS"


@contextmanager
def loaded(v: Snapshots, key: str) -> Iterator[Any]:
    meta, data = v.store.get(key)
    s = v.source()
    check(
        meta["engine"] == v.engine() and str(s.Mode) == meta["state"]["mode"] == "Sequential",
        "incompatible engine or system",
    )
    with TemporaryDirectory(dir=v.store.folder()) as folder, scratch(s) as copy:
        path = Path(folder) / "trial.zos"
        path.write_bytes(data)
        v.load(copy, path, meta["state"])
        yield copy


def measure(v: Snapshots, key: str, spec: Spec) -> Data:
    with loaded(v, key) as s:
        api = v.backend._api
        owner = v.backend.ownership
        report = run(s, api, owner, spec)
        contexts = report["contexts"]
        issues = {}
        unknown = []
        for entry in contexts:
            config = entry["context"]["configuration"]
            checks = audit(s, api, owner, Policy(configuration=config))["checks"]
            for row in checks:
                label = f"{config}:{row['id']}:{row['surface']}:{row['field']}"
                if row["status"] == "NOT_EVALUATED":
                    unknown.append(label)
                if row["status"] == "FINDING":
                    issues[label] = abs(row["measured"] - row["threshold"])
        samples = [x["value"] for metric in report["metrics"] for x in metric["samples"]]
        return {
            "snapshotId": key,
            "verdict": report["verdict"],
            "requirements": report["requirements"],
            "samples": samples,
            "auditFindings": issues,
            "notEvaluated": unknown,
            "settings": digest(
                [
                    spec.model_dump(),
                    [e["context"] for e in contexts],
                    str(s.SystemData.Aperture.ApertureType),
                    float(s.SystemData.Aperture.ApertureValue),
                    float(s.SystemData.Environment.Temperature),
                ]
            ),
            "selectors": [x["sample"] for metric in report["metrics"] for x in metric["samples"]],
        }


def rank(base: Data, item: Data) -> Data:
    same = base["settings"] == item["settings"] and base["selectors"] == item["selectors"]
    regressions = [
        k for k, v in item["auditFindings"].items() if v > base["auditFindings"].get(k, 0) + 1e-9
    ]
    lost = sorted(set(item["notEvaluated"]) - set(base["notEvaluated"]))
    reason = "eligible"
    if not same:
        reason = "incomparable settings"
    elif item["verdict"] != "PASS" or not item["requirements"]:
        reason = "mandatory rules not satisfied"
    elif regressions or lost:
        reason = "audit regression or lost coverage"
    margins = [
        v["margin"] / max(abs(v["bounds"]["min"] or 0), abs(v["bounds"]["max"] or 0), 1e-12)
        for v in item["requirements"]
        if v["margin"] is not None
    ]
    if len(margins) != len(item["requirements"]):
        reason = "missing margin"
    return {
        **item,
        "reason": reason,
        "score": min(margins) if reason == "eligible" else None,
        "auditRegressions": regressions,
        "lostCoverage": lost,
        "deltas": [
            None if x is None or y is None else y - x
            for x, y in zip(base["samples"], item["samples"], strict=True)
        ]
        if same
        else None,
    }


def best(rows: list[Data]) -> Data | None:
    return max(
        (row for row in rows if row["score"] is not None),
        key=lambda row: row["score"],
        default=None,
    )


def compare_designs(
    v: Snapshots, *, baseline_id: str, candidate_ids: list[str], spec: Data
) -> Data:
    check(
        isinstance(candidate_ids, list)
        and 1 <= len(candidate_ids) <= 6
        and len(set([baseline_id, *candidate_ids])) == 1 + len(candidate_ids),
        "select 1-6 distinct checkpoints",
    )
    request = Spec.model_validate(spec)
    base = measure(v, baseline_id, request)
    rows = [rank(base, base)]
    for key in candidate_ids:
        rows.append(rank(base, measure(v, key, request)))
    return {
        "designs": rows,
        "bestId": (best(rows) or {}).get("snapshotId"),
        "specHash": digest(request.model_dump()),
    }


class Search:
    def __init__(self, v: Snapshots) -> None:
        self.v = v
        self.rows: list[Data] = []
        self.token = ""
        self.reason = "not started"
        self.start = 0.0
        self.stale = 0

    def status(self) -> Data:
        return {
            "runId": self.token,
            "termination": self.reason,
            "cycles": len(self.rows) - 1,
            "bestId": (best(self.rows) or {}).get("snapshotId"),
            "lastRecoverableId": self.rows[-1]["snapshotId"],
            "history": self.rows,
            "elapsedSeconds": time.monotonic() - self.start,
        }

    def dispatch(
        self,
        *,
        action: str,
        run_id: str | None = None,
        spec: Data | None = None,
        budget: Data | None = None,
    ) -> Data:
        v = self.v
        s = v.source()
        if action == "start":
            check(self.reason != "running" and run_id is None, "cancel the running trial first")
            rules = Spec.model_validate(spec)
            limits = Budget.model_validate({} if budget is None else budget)
            check(str(s.Mode) == "Sequential", "sequential only")
            start = time.monotonic()
            key = v.snapshot(label="search baseline")["snapshotId"]
            base = measure(v, key, rules)
            self.spec = rules
            self.limits = limits
            self.start = start
            self.stale = 0
            self.token = secrets.token_hex(16)
            self.rows = [rank(base, base)]
            self.reason = "running"
        else:
            check(
                self.token
                and self.token == run_id
                and action in ("step", "status", "cancel")
                and spec is None
                and budget is None,
                "invalid run or action",
            )
        if self.reason != "running":
            return self.status()
        if action == "cancel":
            self.reason = "cancelled"
        elif time.monotonic() - self.start >= self.limits.maxSeconds:
            self.reason = "time budget"
        elif action == "step":
            try:
                self.step()
            except Exception:
                self.reason = "trial failed; inspect lastRecoverableId via status"
                raise
        return self.status()

    def step(self) -> None:
        v = self.v
        parent = self.rows[-1]["snapshotId"]
        limits = self.limits
        with loaded(v, parent) as s:
            if time.monotonic() - self.start >= limits.maxSeconds:
                self.reason = "time budget"
                return
            v.store.reserve()
            ops = OptimizationTolerancingOperations(
                lambda: s, v.backend._api, lambda: v.backend.ownership
            )
            before = float(s.MFE.CalculateMeritFunction())
            result = ops.optimize(algorithm=limits.algorithm, cycles=1, cores=1)
            after = float(s.MFE.CalculateMeritFunction())
            check(
                result["succeeded"] and math.isfinite(before) and math.isfinite(after),
                "no verified optimization result",
            )
            key = v.save_copy(s, label="search trial", parent_id=parent)["snapshotId"]
        row = rank(self.rows[0], measure(v, key, self.spec))
        row.update(initialMerit=before, finalMerit=after)
        self.rows.append(row)
        self.stale = 0 if best(self.rows) is row else self.stale + 1
        if time.monotonic() - self.start >= limits.maxSeconds:
            self.reason = "time budget"
        elif len(self.rows) - 1 >= limits.maxCycles:
            self.reason = "cycle budget"
        elif len(self.rows) - 1 >= limits.maxCandidates:
            self.reason = "candidate budget"
        elif self.stale >= limits.stagnation:
            self.reason = "stagnation"
