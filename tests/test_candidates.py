from types import SimpleNamespace
from typing import Any

import pytest

from zemax_mcp.zos.subsystems.candidates import Budget, Search, best, rank


def test_rank() -> None:
    base = {
        "settings": "A",
        "selectors": [{"field": 3, "direction": "T"}],
        "samples": [0.4],
        "requirements": [{"margin": 0.1, "bounds": {"min": 0.30, "max": None}}],
        "verdict": "PASS",
        "auditFindings": {},
        "notEvaluated": [],
        "finalMerit": 1.0,
    }
    a = rank(base, base)
    b = rank(base, {**base, "finalMerit": 0.01, "samples": [0.29], "verdict": "FAIL"})
    assert best([a, b]) is a and best([b]) is None
    assert best([a, rank(base, base)]) is a
    patches: list[dict[str, Any]] = [
        {"settings": "B"},
        {"notEvaluated": ["edge"]},
        {"auditFindings": {"gap": 1.0}},
        {"verdict": "UNKNOWN"},
    ]
    for patch in patches:
        assert rank(base, {**base, **patch})["score"] is None


def test_control(monkeypatch: pytest.MonkeyPatch) -> None:
    v: Any = SimpleNamespace(
        source=lambda: SimpleNamespace(Mode="Sequential"), snapshot=lambda **kw: {"snapshotId": "x"}
    )
    monkeypatch.setattr(
        "zemax_mcp.zos.subsystems.candidates.measure",
        lambda *a: {
            "snapshotId": "x",
            "settings": "A",
            "selectors": [],
            "samples": [],
            "requirements": [],
            "verdict": "UNKNOWN",
            "auditFindings": {},
            "notEvaluated": [],
        },
    )
    trial = Search(v)
    spec = {"requirements": [{"metric": "efl", "id": "a", "min": 1}]}
    token = trial.dispatch(action="start", spec=spec)["runId"]
    assert trial.dispatch(action="cancel", run_id=token)["termination"] == "cancelled"
    token = trial.dispatch(action="start", spec=spec)["runId"]
    trial.start -= 9999
    assert trial.dispatch(action="step", run_id=token)["termination"] == "time budget"
    with pytest.raises(ValueError):
        Budget(maxCycles=0)
    token = trial.dispatch(action="start", spec=spec)["runId"]

    def fail() -> None:
        raise ValueError("reload failed")

    monkeypatch.setattr(trial, "step", fail)
    with pytest.raises(ValueError):
        trial.dispatch(action="step", run_id=token)
    assert trial.status()["lastRecoverableId"] == "x"
