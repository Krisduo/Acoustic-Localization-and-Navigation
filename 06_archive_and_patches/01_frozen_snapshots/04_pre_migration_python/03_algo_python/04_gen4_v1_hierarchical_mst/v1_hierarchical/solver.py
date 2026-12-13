from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Solution:
    valid: bool
    xy: np.ndarray
    covariance: np.ndarray
    weights: np.ndarray
    reason: str
    iterations: int


def directions(xy: np.ndarray, anchors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    displacement = xy - anchors
    distances = np.linalg.norm(displacement, axis=1)
    return displacement / np.maximum(distances[:, None], 1e-12), distances


def lambda_min_2x2(matrix: np.ndarray) -> float:
    xx, xy, yy = matrix[0, 0], matrix[0, 1], matrix[1, 1]
    return float(max(0.0, (xx + yy - np.sqrt((xx - yy) ** 2 + 4 * xy ** 2)) / 2))


def geometry_matrix(xy: np.ndarray, anchors: np.ndarray, health: np.ndarray) -> np.ndarray:
    unit, _ = directions(xy, anchors)
    return unit.T @ (health[:, None] * unit)


def _solve_candidates(
    anchors: np.ndarray,
    ranges: np.ndarray,
    variances: np.ndarray,
    initial_xy: np.ndarray,
    config: dict,
    *,
    prior_xy: np.ndarray | None = None,
    prior_covariance: np.ndarray | None = None,
    huber: bool = False,
    starts: list[np.ndarray] | None = None,
):
    precision = np.zeros((2, 2)) if prior_covariance is None else np.linalg.inv(prior_covariance)
    center = np.zeros(2) if prior_xy is None else prior_xy
    delta = config['huber_delta']

    def objective(xy):
        _, distance = directions(xy, anchors)
        residual = (distance - ranges) / np.sqrt(variances)
        if huber:
            loss = np.where(np.abs(residual) <= delta, residual ** 2 / 2, delta * (np.abs(residual) - delta / 2))
        else:
            loss = residual ** 2 / 2
        offset = xy - center
        return float(np.sum(loss) + offset @ precision @ offset / 2)

    def iterate(start):
        xy = start.copy()
        converged = False
        reason = 'max_iterations'
        weights = 1 / variances
        for iteration in range(1, config['max_iterations'] + 1):
            unit, distance = directions(xy, anchors)
            residual = distance - ranges
            robust = np.minimum(1.0, delta / np.maximum(np.abs(residual / np.sqrt(variances)), 1e-12)) if huber else np.ones(len(ranges))
            weights = robust / variances
            information = unit.T @ (weights[:, None] * unit) + precision
            gradient = unit.T @ (weights * residual) + precision @ (xy - center)
            try:
                step = -np.linalg.solve(information + config['damping'] * np.eye(2), gradient)
            except np.linalg.LinAlgError:
                reason = 'singular_information'
                break
            if not np.isfinite(step).all():
                reason = 'nonfinite_step'
                break
            if np.linalg.norm(step) < config['step_tolerance_m']:
                radial = 1 / variances
                if huber:
                    radial = radial * (np.abs(residual / np.sqrt(variances)) <= delta)
                curvature = precision.copy()
                for u, distance_i, residual_i, weight_i, radial_i in zip(unit, distance, residual, weights, radial):
                    outer = np.outer(u, u)
                    curvature += radial_i * outer + weight_i * residual_i / max(distance_i, 1e-12) * (np.eye(2) - outer)
                tolerance = 100 * np.finfo(float).eps * max(1.0, np.linalg.norm(curvature))
                if np.linalg.eigvalsh(curvature)[0] < -tolerance:
                    reason = 'stationary_negative_curvature'
                    break
                converged = True
                reason = ''
                break
            scale = 1.0
            cost = objective(xy)
            for _ in range(config['max_backtracks']):
                candidate = xy + scale * step
                if objective(candidate) <= cost + 1e-12:
                    xy = candidate
                    break
                scale *= 0.5
            else:
                reason = 'line_search_failed'
                break
        unit, distance = directions(xy, anchors)
        robust = np.minimum(1.0, delta / np.maximum(np.abs((distance - ranges) / np.sqrt(variances)), 1e-12)) if huber else np.ones(len(ranges))
        weights = robust / variances
        information = unit.T @ (weights[:, None] * unit) + precision
        try:
            covariance = np.linalg.inv(information)
        except np.linalg.LinAlgError:
            covariance = np.full((2, 2), np.nan)
            converged, reason = False, 'singular_covariance'
        valid = converged and np.isfinite(covariance).all() and np.linalg.eigvalsh(covariance).min() > 0
        return Solution(bool(valid), xy, covariance, weights, reason, iteration)

    anchor_center = np.mean(anchors, axis=0)
    if starts is None:
        starts = [np.asarray(initial_xy, dtype=float)]
        if not np.allclose(starts[0], anchor_center, rtol=0, atol=1e-12):
            starts.append(anchor_center)
    results = [iterate(start) for start in starts]
    if any(result.reason == 'stationary_negative_curvature' for result in results):
        span = np.maximum(np.ptp(anchors, axis=0), 1.0)
        for axis in np.eye(2):
            for sign in (-1, 1):
                results.append(iterate(anchor_center + sign * 0.25 * span * axis))
    return results, objective


def solve(
    anchors: np.ndarray,
    ranges: np.ndarray,
    variances: np.ndarray,
    initial_xy: np.ndarray,
    config: dict,
    *,
    prior_xy: np.ndarray | None = None,
    prior_covariance: np.ndarray | None = None,
    huber: bool = False,
) -> Solution:
    results, objective = _solve_candidates(anchors, ranges, variances, initial_xy, config,
                                          prior_xy=prior_xy, prior_covariance=prior_covariance, huber=huber)
    return min(results, key=lambda result: (not result.valid, objective(result.xy)))


def solve_branches(anchors, ranges, variances, starts, config, *, huber=False):
    results, _ = _solve_candidates(anchors, ranges, variances, starts[0], config, starts=starts, huber=huber)
    return results
