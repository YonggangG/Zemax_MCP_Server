from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.review import collect, interpolate
from zemax_mcp.zos.subsystems.review_models import (
    Request,
    Requirement,
    Result,
    Spec,
    evaluate,
    overall,
)

RULE = {
    "id": "contrast",
    "metric": "mtf",
    "method": "fft",
    "frequency": 60,
    "frequencyUnit": "cycles/mm",
    "fields": [1, 2, 3],
    "wavelength": "polychromatic",
    "directions": ["S", "T"],
    "aggregation": "all",
    "min": 0.30,
}


@pytest.mark.parametrize(("bad", "expected"), [(0.29, "FAIL"), (None, "UNKNOWN"), (0.30, "PASS")])
def test_all(bad: float | None, expected: str) -> None:
    r = Requirement.model_validate(RULE)
    rows = [
        Result(sample={"field": i, "direction": d}, value=0.30 if bad == 0.30 else 0.40)
        for i in range(1, 4)
        for d in ("S", "T")
    ]
    rows[-1].value = bad
    v = evaluate(r, rows)
    assert v.verdict == expected
    if bad == 0.29:
        assert v.margin == pytest.approx(-0.01) and v.worstSample == {"field": 3, "direction": "T"}
        rows[0].value = None
        assert evaluate(r, rows).verdict == "FAIL"
    assert overall([]) == "UNKNOWN" and evaluate(r, []).verdict == "UNKNOWN"


@pytest.mark.parametrize(
    "patch",
    [
        {"unit": "mm"},
        {"frequencyUnit": "cycles/deg"},
        {"max": 0.1},
        {"fields": []},
        {"min": float("nan")},
        {"max": float("inf")},
        {"fields": [1, 1]},
        {"directions": ["X"]},
        {"frequency": True},
        {"id": ""},
    ],
)
def test_invalid(patch: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Requirement.model_validate({**RULE, **patch})


def test_distortion() -> None:
    r = Requirement(id="d", metric="distortion", unit="percent", transform="absolute", max=2)
    row = Result(value=-2.1, sample={})
    v = evaluate(r, [row])
    assert v.verdict == "FAIL" and v.actual == 2.1
    assert overall([evaluate(r, []), v]) == "FAIL"
    assert evaluate(r.model_copy(update={"transform": None}), [row]).verdict == "PASS"
    with pytest.raises(ValueError):
        Spec(requirements=[r, r])
    assert interpolate([0.0, 2.0], [1.0, 0.0], 1) == 0.5
    with pytest.raises(BackendError):
        interpolate([0.0, 2.0], [1.0, 0.0], 3)


def test_fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    c = {"configuration": 1, "fieldType": "Angle", "waves": [{"primary": True}], "fields": [{}] * 3}
    state = {"T": 0.5, "S": 0.4}
    monkeypatch.setattr("zemax_mcp.zos.subsystems.review.measure", lambda *args: state)
    r = Requirement.model_validate(RULE)
    before = collect(None, lambda: None, c, r)
    assert len(before) == 6
    state["S"] = 0.2
    c["configuration"] = 2
    after = collect(None, lambda: None, c, r)
    assert (
        evaluate(r, before).verdict == "PASS"
        and evaluate(r, after).verdict == "FAIL"
        and after[0].sample["configuration"] == 2
    )
    assert len(Request(metrics=["mtf"], wavelengths=[1, 2]).expand()) == 2


@pytest.mark.parametrize(
    "operand",
    [
        {"operandType": "BAD"},
        {"operandType": "REAY", "int1": 1, "data3": 1, "data4": 1},
        {"operandType": "CTVA", "int1": 1, "int2": 1},
        {"operandType": "EFFL", "int1": 1},
    ],
)
def test_operand_validation(operand: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Requirement.model_validate({"metric": "operand", "id": "o", "operand": operand, "min": 1})
