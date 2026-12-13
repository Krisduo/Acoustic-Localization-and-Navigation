"""Shared geometry and weighted 2-D range solver for all ablation methods."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


ANCHORS = {
    "BS1": (-9.92, 6.72, 1.098),
    "BS2": (0.0, 6.72, 1.087),
    "BS3": (0.0, 0.0, 1.126),
    "BS4": (-9.92, 0.0, 1.112),
}
GROUND_TRUTH = {
    "P1": (-8.12, 5.04), "P2": (-5.41, 5.04), "P3": (-1.80, 5.04),
    "P4": (-1.80, 3.36), "P5": (-5.41, 3.36), "P6": (-8.12, 3.36),
    "P7": (-8.12, 1.68), "P8": (-5.41, 1.68), "P9": (-1.80, 1.68),
}


@dataclass
class SolveResult:
    valid: bool
    x_m: float = math.nan
    y_m: float = math.nan
    iterations: int = 0
    jacobian_rank: int = 0
    jacobian_condition: float = math.inf
    reason: str = ""


def geometric_range(x_m: float, y_m: float, anchor_id: str, tag_z_m: float = 0.0) -> float:
    ax, ay, az = ANCHORS[anchor_id]
    return math.sqrt((x_m - ax) ** 2 + (y_m - ay) ** 2 + (tag_z_m - az) ** 2)


def geometry_quality(x_m: float, y_m: float, anchor_ids: list[str], tag_z_m: float = 0.0, rank_tol: float = 1e-8) -> tuple[int, float]:
    rows = []
    for anchor_id in anchor_ids:
        ax, ay, az = ANCHORS[anchor_id]
        dx, dy, dz = x_m - ax, y_m - ay, tag_z_m - az
        distance = math.sqrt(dx * dx + dy * dy + dz * dz)
        if distance <= 1e-12:
            return 0, math.inf
        rows.append([dx / distance, dy / distance])
    jacobian = np.asarray(rows, dtype=float)
    rank = int(np.linalg.matrix_rank(jacobian, tol=rank_tol))
    condition = float(np.linalg.cond(jacobian)) if rank == 2 else math.inf
    return rank, condition


def weighted_solve(
    measurements: dict[str, float],
    variances: dict[str, float],
    initial_xy: tuple[float, float],
    *,
    tag_z_m: float = 0.0,
    max_iterations: int = 30,
    step_tolerance_m: float = 1e-7,
    damping: float = 1e-3,
    rank_tol: float = 1e-8,
    max_condition: float = 100.0,
    field_bounds: tuple[float, float, float, float] = (-20.0, 10.0, -10.0, 15.0),
) -> SolveResult:
    anchor_ids = sorted(measurements)
    if len(anchor_ids) < 3:
        return SolveResult(False, reason="fewer_than_3_anchors")
    rank, condition = geometry_quality(initial_xy[0], initial_xy[1], anchor_ids, tag_z_m, rank_tol)
    if rank < 2 or condition > max_condition:
        return SolveResult(False, jacobian_rank=rank, jacobian_condition=condition, reason="geometry_degraded")

    x, y = initial_xy
    for iteration in range(1, max_iterations + 1):
        jacobian_rows = []
        residuals = []
        weights = []
        for anchor_id in anchor_ids:
            ax, ay, az = ANCHORS[anchor_id]
            dx, dy, dz = x - ax, y - ay, tag_z_m - az
            predicted = math.sqrt(dx * dx + dy * dy + dz * dz)
            if not math.isfinite(predicted) or predicted <= 1e-12:
                return SolveResult(False, reason="invalid_predicted_range")
            jacobian_rows.append([dx / predicted, dy / predicted])
            residuals.append(predicted - measurements[anchor_id])
            variance = max(float(variances[anchor_id]), 1e-12)
            weights.append(1.0 / variance)
        jacobian = np.asarray(jacobian_rows, dtype=float)
        residual = np.asarray(residuals, dtype=float)
        weight = np.diag(np.asarray(weights, dtype=float))
        hessian = jacobian.T @ weight @ jacobian + damping * np.eye(2)
        gradient = jacobian.T @ weight @ residual
        try:
            step = -np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            return SolveResult(False, reason="singular_normal_matrix")
        x += float(step[0])
        y += float(step[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            return SolveResult(False, reason="nonfinite_solution")
        if float(np.linalg.norm(step)) < step_tolerance_m:
            rank, condition = geometry_quality(x, y, anchor_ids, tag_z_m, rank_tol)
            min_x, max_x, min_y, max_y = field_bounds
            valid = rank == 2 and condition <= max_condition and min_x <= x <= max_x and min_y <= y <= max_y
            return SolveResult(valid, x, y, iteration, rank, condition, "" if valid else "final_geometry_or_bounds")
    rank, condition = geometry_quality(x, y, anchor_ids, tag_z_m, rank_tol)
    min_x, max_x, min_y, max_y = field_bounds
    valid = rank == 2 and condition <= max_condition and min_x <= x <= max_x and min_y <= y <= max_y
    return SolveResult(valid, x, y, max_iterations, rank, condition, "max_iterations" if valid else "max_iterations_invalid")


def weighted_residual_cost(result: SolveResult, measurements: dict[str, float], variances: dict[str, float], tag_z_m: float = 0.0) -> float:
    if not result.valid:
        return math.inf
    return sum(
        (geometric_range(result.x_m, result.y_m, anchor, tag_z_m) - value) ** 2 / max(variances[anchor], 1e-12)
        for anchor, value in measurements.items()
    )


def weighted_solve_multistart(
    measurements: dict[str, float],
    variances: dict[str, float],
    previous_xy: tuple[float, float],
    fixed_center_xy: tuple[float, float],
    **kwargs,
) -> SolveResult:
    """Use the same two causal initializations for every ablation method.

    The fixed center prevents a prior bad solution from trapping a later
    three-Anchor solve on the mirror/local branch.  Selection uses current
    weighted residual only; no position truth enters the decision.
    """
    starts = [previous_xy]
    if fixed_center_xy != previous_xy:
        starts.append(fixed_center_xy)
    results = [weighted_solve(measurements, variances, start, **kwargs) for start in starts]
    tag_z = float(kwargs.get("tag_z_m", 0.0))
    return min(results, key=lambda result: weighted_residual_cost(result, measurements, variances, tag_z))
