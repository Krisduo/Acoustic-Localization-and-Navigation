"""Shared utilities for lightweight dynamic cart simulation."""

from __future__ import annotations

from typing import Iterable

import numpy as np


def ranges_from_xy(xy: np.ndarray, anchors: np.ndarray) -> np.ndarray:
    """Compute range from a 2D point to anchors."""
    return np.linalg.norm(anchors - xy[None, :], axis=1)


def range_ls(anchors: np.ndarray, ranges: np.ndarray, valid: np.ndarray, initial_xy: np.ndarray) -> tuple[np.ndarray, str]:
    """Gauss-Newton least-squares range-only localization."""
    valid = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
    if int(np.sum(valid)) < 3:
        return np.array([np.nan, np.nan]), "not_enough_valid_anchors"
    x = np.array(initial_xy, dtype=float)
    if not np.all(np.isfinite(x)):
        x = np.mean(anchors[valid], axis=0)
    for _ in range(12):
        diffs = x[None, :] - anchors[valid]
        pred = np.linalg.norm(diffs, axis=1)
        pred = np.maximum(pred, 1e-9)
        residual = pred - ranges[valid]
        jac = diffs / pred[:, None]
        try:
            step, *_ = np.linalg.lstsq(jac, -residual, rcond=None)
        except np.linalg.LinAlgError:
            return np.array([np.nan, np.nan]), "ls_singular"
        x = x + step
        if np.linalg.norm(step) < 1e-6:
            break
    return x, "ok"


def join_anchor_ids(ids: Iterable[int]) -> str:
    """Format anchor id list for CSV diagnostics."""
    ids = [int(i) for i in ids]
    return ";".join(str(i) for i in ids) if ids else ""


def join_anchor_reasons(reason_map: dict[int, list[str]]) -> str:
    """Format per-anchor rejection reasons for CSV diagnostics."""
    parts = []
    for anchor_id in sorted(reason_map):
        reasons = [r for r in reason_map[anchor_id] if r]
        if reasons:
            parts.append(f"A{anchor_id}:{'|'.join(reasons)}")
    return ";".join(parts) if parts else "none"
