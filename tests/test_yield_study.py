from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.yield_study import Study, counts, paired, summarize


def test_wilson() -> None:
    r = counts(["PASS"] * 80 + ["FAIL"] * 20, 0.7)
    assert r["yield"] == 0.8 and r["wilson95"] == pytest.approx([0.71117, 0.86663], abs=0.0001)
    assert counts([], 0)["verdict"] == "UNKNOWN"
    r = counts(["PASS", "UNKNOWN"], 0.1)
    assert r["bounds"] == [0.5, 1.0] and r["yield"] is None and r["wilson95"] is None
    assert summarize([]) is None and summarize([1.0, 2.0]) == {
        "n": 2,
        "p05": 1.05,
        "median": 1.5,
        "p95": 1.95,
        "min": 1.0,
        "max": 2.0,
    }


def test_pair() -> None:
    def fixture(n: int) -> dict[str, Any]:
        v = ["PASS"] * n + ["FAIL"] * (100 - n)
        return dict(
            studyHash="T",
            contextHash="C",
            nominal={"verdict": "PASS"},
            summary=counts(v, 0.5),
            outcomes=v,
        )

    a, b = fixture(10), fixture(100)
    assert paired(a, b, 0.1)["verdict"] == "PASS"
    assert paired(b, b, 0)["verdict"] == "INCONCLUSIVE"
    with pytest.raises(BackendError):
        paired(a, {**b, "studyHash": "other"}, 0)


def test_two_limits() -> None:
    request: dict[str, Any] = dict(
        spec={
            "requirements": [
                {"id": str(i), "metric": "rms_wfe", "unit": "waves", "fields": [i], "max": 0.05 * i}
                for i in [1, 2]
            ]
        },
        table=[dict(surface=1, halfWidthMm=0.01)],
        temperatureC=20,
        runs=20,
        seed=0,
        minimumYield=0.7,
    )
    assert len(Study.model_validate(request).spec.requirements) == 2
    with pytest.raises(ValueError):
        Study.model_validate({**request, "table": request["table"] * 2})
