"""Offline tests for the projected numerical solver; no optical system required."""

from __future__ import annotations

import math

import pytest

from zemax_mcp.zos.subsystems.lm import solve

pytest.importorskip("numpy")


@pytest.mark.parametrize(("broyden", "limit"), [(True, 2), (True, 0), (False, 2)])
def test_nonlinear_coupled_residuals(broyden: bool, limit: int) -> None:
    def rosenbrock(p: list[float]) -> list[float]:
        return [10 * (p[1] - p[0] ** 2), 1 - p[0]]

    result = solve(
        rosenbrock,
        [-1.2, 1.0],
        [-math.inf, -math.inf],
        [math.inf, math.inf],
        use_broyden_update=broyden,
        max_restarts=limit,
    )
    assert result["x"] == pytest.approx([1, 1], abs=1e-6)
    assert 0 < result["iterations"] <= 200
    assert 0 <= result["restarts"] <= (limit if broyden else 0)


def test_feasible_differences_projection_and_frozen_coordinate() -> None:
    calls: list[list[float]] = []

    def evaluate(p: list[float]) -> list[float]:
        assert isinstance(p, list) and all(isinstance(v, float) for v in p)
        a, b, c, d = p
        assert 0 <= a <= 1 and -2 <= b <= 0 and c == 4 and 0 <= d <= 1e-9
        calls.append(p)
        return [a + 1, b - 2, c - 9, 1e9 * d - 0.4]

    x = [1.0, -2.0, -3.0, 0.0]
    result = solve(evaluate, x, [0.0, -2.0, 4.0, 0.0], [1.0, 0.0, 4.0, 1e-9])
    assert x == [1, -2, -3, 0]
    assert calls[1][0] < 1 and calls[2][1] > -2 and calls[3][3] == 1e-9
    assert set(result) == {"x", "iterations", "restarts", "evaluations", "message"}
    assert result["evaluations"] == len(calls)
    assert result["message"]
    assert result["x"] == pytest.approx([0, 0, 4, 4e-10], abs=1e-15)


def test_coupled_active_bound_does_not_block_free_coordinate() -> None:
    result = solve(
        lambda p: [p[0] + p[1] - 5, p[1] - 1], [1.0, 0.0], [-math.inf, 0.0], [1.0, math.inf]
    )
    assert result["x"] == pytest.approx([1, 2.5])


def test_rank_deficient_and_small_residuals() -> None:
    result = solve(lambda p: [1e-12 * (sum(p) - 2)], [0.0, 0.0], [-5.0, -5.0], [5.0, 5.0])
    assert sum(result["x"]) == pytest.approx(2)


def test_broyden_reuses_jacobian_after_accepted_step() -> None:
    def evaluate(p: list[float]) -> list[float]:
        return [p[0] - 3, p[1] + 4]

    x, lo, hi = [0.0, 0.0], [-5.0, -5.0], [5.0, 5.0]
    updated = solve(evaluate, x, lo, hi, max_iterations=2)
    fresh = solve(evaluate, x, lo, hi, max_iterations=2, use_broyden_update=False)
    assert updated["x"] == pytest.approx(fresh["x"])
    assert updated["evaluations"] == 5
    assert fresh["evaluations"] == 7


@pytest.mark.parametrize(("budget", "limit", "expected"), [(2, 2, 0), (3, 2, 1), (3, 0, 0)])
def test_restart_rechecks_projected_stationarity_within_budget(
    budget: int, limit: int, expected: int
) -> None:
    calls: list[float] = []

    def evaluate(p: list[float]) -> list[float]:
        calls.append(p[0])
        return [p[0] ** 2 - 2]

    result = solve(evaluate, [1.0], [0.0], [1.2], max_iterations=budget, max_restarts=limit)
    assert result["x"] == [1.2]
    assert result["restarts"] == expected
    assert result["iterations"] == 2 + expected <= budget
    assert result["evaluations"] == len(calls) == 3 + expected
    if expected:
        assert 1.19 < calls[-1] < 1.2


def test_rejected_trial_preserves_best_point_and_increases_damping() -> None:
    def evaluate(p: list[float]) -> list[float]:
        return [p[0] ** 2 - 4]

    first = solve(evaluate, [0.1], [0.0], [math.inf], max_iterations=1)
    assert first["x"] == [0.1]
    assert first["iterations"] == 1
    assert solve(evaluate, [0.1], [0.0], [math.inf])["x"] == pytest.approx([2])


def test_all_frozen_requires_no_probes() -> None:
    result = solve(lambda p: [p[0] - 2], [0.0], [1.0], [1.0])
    assert result["x"] == [1.0]
    assert result["evaluations"] == 1
    assert result["iterations"] == result["restarts"] == 0


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_callback_exceptions_propagate_immediately(fail_at: int) -> None:
    calls = 0
    cancelled = RuntimeError("cancelled")

    def evaluate(p: list[float]) -> list[float]:
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise cancelled
        return [p[0] - 1]

    with pytest.raises(RuntimeError) as exc:
        solve(evaluate, [0.0], [-2.0], [2.0])
    assert exc.value is cancelled
    assert calls == fail_at


@pytest.mark.parametrize("bad", [[], [math.nan], [math.inf], [1.0, 2.0], [1e300]])
def test_invalid_trial_residual_aborts(bad: list[float]) -> None:
    responses = iter([[-1.0], [-0.9999999], bad])
    with pytest.raises(ValueError, match=r"(?i)residual"):
        solve(lambda _: next(responses), [0.0], [-2.0], [2.0])


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_invalid_damping_or_delta_fails_before_evaluation(bad: float) -> None:
    def unexpected(_: list[float]) -> list[float]:
        pytest.fail("invalid inputs must not reach the callback")

    with pytest.raises(ValueError):
        solve(unexpected, [0.0], [-2.0], [2.0], initial_mu=bad)
    with pytest.raises(ValueError):
        solve(unexpected, [0.0], [-2.0], [2.0], delta=bad)


@pytest.mark.parametrize(
    ("x", "lower", "upper"),
    [([math.nan], [-2.0], [2.0]), ([1.0], [2.0], [1.0]), ([1.0], [], [1.0])],
)
def test_invalid_coordinates(x: list[float], lower: list[float], upper: list[float]) -> None:
    with pytest.raises(ValueError):
        solve(lambda _: pytest.fail("unexpected call"), x, lower, upper)


def test_zero_budget_only_evaluates_projected_start() -> None:
    result = solve(lambda p: [p[0] + 1], [3.0], [-1.0], [2.0], max_iterations=0)
    assert result["evaluations"] == 1
    assert result["iterations"] == result["restarts"] == 0
    assert result["x"] == [2.0]
