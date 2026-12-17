"""Projected Levenberg-Marquardt for a black-box vector of weighted residuals."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TypedDict


class _Result(TypedDict):
    x: list[float]
    iterations: int
    restarts: int
    evaluations: int
    message: str


def _probe(value: float, low: float, high: float, delta: float) -> float:
    """Choose a representable one-sided difference, even in a very narrow box."""
    h = delta * max(1.0, abs(value))
    if high - value >= min(h, value - low):
        return min(high, max(value + h, math.nextafter(value, high)))
    return max(low, min(value - h, math.nextafter(value, low)))


def solve(
    evaluate: Callable[[list[float]], list[float]],
    x: list[float],
    lower: list[float],
    upper: list[float],
    *,
    max_iterations: int = 200,
    initial_mu: float = 0.001,
    delta: float = 1e-7,
    use_broyden_update: bool = True,
    max_restarts: int = 2,
) -> _Result:
    """Minimize the squared residual norm; never retry a failed evaluation.

    A restart replaces a stale rank-one model at the last accepted point. All
    model attempts, including rejected steps and restarts, share one budget.
    """
    import numpy as np
    from numpy.typing import NDArray

    if max_iterations < 0 or max_restarts < 0:
        raise ValueError("Iteration and restart limits cannot be negative")
    if not all(math.isfinite(v) and v > 0 for v in (initial_mu, delta)):
        raise ValueError("initial_mu and delta must be finite and positive")
    if not len(x) == len(lower) == len(upper) or not all(map(math.isfinite, x)):
        raise ValueError("Expected finite coordinates and matching bounds")
    lo, hi = np.asarray(lower, dtype=float), np.asarray(upper, dtype=float)
    if not np.all(lo <= hi):
        raise ValueError("Invalid bounds")
    point = np.clip(np.asarray(x, dtype=float), lo, hi)
    iterations = restarts = evaluations = 0

    def residual(at: NDArray[np.float64], size: int | None = None) -> NDArray[np.float64]:
        nonlocal evaluations
        if not np.isfinite(at).all():
            raise ValueError("Non-finite evaluation point")
        evaluations += 1
        values = np.asarray(evaluate(at.tolist()), dtype=float)
        if values.ndim != 1 or not values.size or not np.isfinite(values).all():
            raise ValueError("Expected a nonempty finite residual vector")
        if size is not None and values.size != size:
            raise ValueError("Residual vector length changed")
        return values

    def squared_norm(values: NDArray[np.float64]) -> float:
        with np.errstate(over="ignore"):
            result = float(values @ values)
        if not math.isfinite(result):
            raise ValueError("Non-finite squared residual norm")
        return result

    def jacobian() -> NDArray[np.float64]:
        jac = np.zeros((r.size, point.size))
        for j in np.flatnonzero(lo < hi):
            probe = point.copy()
            probe[j] = _probe(float(point[j]), float(lo[j]), float(hi[j]), delta)
            sampled = residual(probe, r.size)
            with np.errstate(over="raise", invalid="raise"):
                jac[:, j] = (sampled - r) / (probe[j] - point[j])
        return jac

    r = residual(point)
    cost = squared_norm(r)
    gradient_tol = 1e-10 * min(1.0, math.sqrt(cost))
    mu = initial_mu
    jac = None
    stale = False
    message = "Iteration limit reached"
    while iterations < max_iterations:
        if cost == 0 or np.all(lo == hi):
            message = "Zero residual" if cost == 0 else "All coordinates fixed"
            break
        iterations += 1
        if jac is None:
            jac = jacobian()
            stale = False

        with np.errstate(over="raise", invalid="raise", divide="raise"):
            gradient = jac.T @ r
            free = ((point > lo) | (gradient < 0)) & ((point < hi) | (gradient > 0))
            # Solve the augmented least-squares system rather than squaring
            # its condition number. Column scaling accommodates mixed units.
            scale = np.linalg.norm(jac[:, free], axis=0)
            scale[scale == 0] = 1.0
            stationary = np.all(np.abs(gradient[free] / scale) <= gradient_tol)
            trial = point.copy()
            if not stationary:
                system = np.vstack((jac[:, free] / scale, math.sqrt(mu) * np.eye(scale.size)))
                rhs = np.concatenate((-r, np.zeros(scale.size)))
                step = np.linalg.lstsq(system, rhs, rcond=None)[0] / scale
                trial[free] = np.clip(point[free] + step, lo[free], hi[free])
            # Both the gain prediction and Broyden secant use the projected step.
            s = trial - point
            change = jac @ s
            predicted = float(-change @ (2 * r + change))

        if predicted > 0:
            candidate = residual(trial, r.size)
            new_cost = squared_norm(candidate)
            # A rejected sample still supplies a secant when the stale
            # model has no fresh-Jacobian restarts left. The point stays put.
            accepted = new_cost < cost
            reuse = accepted or (stale and restarts == max_restarts)
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                if use_broyden_update and reuse and (length_sq := float(s @ s)) > 0:
                    jac += np.outer(candidate - r - change, s / length_sq)
                    stale = True
                elif accepted:
                    jac = None
            if accepted:
                gain = (cost - new_cost) / predicted
                if gain > 0.75:
                    mu = max(1e-15, mu / 3)
                elif gain < 0.25:
                    mu = min(1e15, mu * 2)
                point, r, cost = trial, candidate, new_cost
                continue

        if stale and restarts < max_restarts and iterations < max_iterations:
            jac = None
            restarts += 1
            mu = initial_mu
        elif stationary:
            message = "Projected gradient converged"
            break
        elif not s.any() or mu >= 1e15:
            message = "No improving step found"
            break
        else:
            mu *= 10

    return {
        "x": point.tolist(),
        "iterations": iterations,
        "restarts": restarts,
        "evaluations": evaluations,
        "message": message,
    }
