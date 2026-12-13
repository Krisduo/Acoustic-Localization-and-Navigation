#!/usr/bin/env python3
"""Lightweight dynamic cart localization simulation.

This module is a geometric error-injection simulator for future cart and
total-station experiments. It intentionally does not run pyroomacoustics or
generate acoustic waveforms. The default main line is acoustic-only: LS and
acoustic EKF. UWB, IMU and fusion are optional extensions kept for later.
The goal is to study trajectory, speed, polling ranging, delay, NLOS false
peaks, dropout, and simple sensor fusion behavior.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import sys
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import dynamic_cart_estimators as estimators
import dynamic_cart_sensors as sensors

METHODS = ["ls", "acoustic_ekf", "uwb_ekf", "fusion_ekf"]
ANCHOR_COUNT = 4


def parse_anchors(text: str) -> np.ndarray:
    """Parse anchor coordinates as 'x0,y0;x1,y1;x2,y2;x3,y3'."""
    try:
        pts = []
        for part in text.split(";"):
            x, y = part.split(",")
            pts.append((float(x), float(y)))
        arr = np.array(pts, dtype=float)
    except Exception as exc:
        raise argparse.ArgumentTypeError("anchors must be 'x0,y0;x1,y1;x2,y2;x3,y3'") from exc
    if arr.shape != (ANCHOR_COUNT, 2):
        raise argparse.ArgumentTypeError("dynamic_cart currently expects exactly 4 anchors")
    return arr


def finite_stats(values: Iterable[float]) -> dict[str, float]:
    """Return common error statistics for finite values."""
    arr = np.array([v for v in values if np.isfinite(v)], dtype=float)
    if arr.size == 0:
        return {
            "mean_error_m": np.nan,
            "rmse_m": np.nan,
            "median_error_m": np.nan,
            "p90_error_m": np.nan,
            "p95_error_m": np.nan,
            "p99_error_m": np.nan,
            "max_error_m": np.nan,
            "valid_frame_rate": 0.0,
            "lost_frame_count": np.nan,
        }
    return {
        "mean_error_m": float(np.mean(arr)),
        "rmse_m": float(np.sqrt(np.mean(arr * arr))),
        "median_error_m": float(np.median(arr)),
        "p90_error_m": float(np.quantile(arr, 0.90)),
        "p95_error_m": float(np.quantile(arr, 0.95)),
        "p99_error_m": float(np.quantile(arr, 0.99)),
        "max_error_m": float(np.max(arr)),
        "valid_frame_rate": np.nan,
        "lost_frame_count": np.nan,
    }


def triangular_wave(phase: float) -> tuple[float, float]:
    """Return triangular wave value in [0, 1] and derivative sign."""
    p = phase % 1.0
    if p < 0.5:
        return 2.0 * p, 1.0
    return 2.0 * (1.0 - p), -1.0


def segment_position(corners: np.ndarray, distance: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Return position, velocity direction, and yaw along a closed polyline."""
    segs = np.roll(corners, -1, axis=0) - corners
    lens = np.linalg.norm(segs, axis=1)
    total = float(np.sum(lens))
    d = distance % total
    for start, vec, length in zip(corners, segs, lens):
        if d <= length:
            direction = vec / max(length, 1e-12)
            pos = start + direction * d
            yaw = math.atan2(direction[1], direction[0])
            return pos, direction, yaw
        d -= length
    direction = segs[-1] / max(lens[-1], 1e-12)
    return corners[-1], direction, math.atan2(direction[1], direction[0])


def trajectory_state(trajectory: str, t: float, speed: float, anchors: np.ndarray, duration: float) -> dict[str, float]:
    """Analytic cart trajectory inside the anchor rectangle."""
    x_min, y_min = np.min(anchors, axis=0)
    x_max, y_max = np.max(anchors, axis=0)
    margin_x = max(0.7, 0.12 * (x_max - x_min))
    margin_y = max(0.6, 0.12 * (y_max - y_min))
    left, right = x_min + margin_x, x_max - margin_x
    bottom, top = y_min + margin_y, y_max - margin_y
    cx, cy = (left + right) / 2.0, (bottom + top) / 2.0

    if trajectory == "line":
        length = max(right - left, 1e-6)
        phase = (speed * max(t, 0.0) / (2.0 * length)) % 1.0
        u, sign = triangular_wave(phase)
        x, y = left + u * length, cy
        vx, vy = sign * speed, 0.0
    elif trajectory == "rectangle":
        corners = np.array([[left, bottom], [right, bottom], [right, top], [left, top]], dtype=float)
        pos, direction, yaw = segment_position(corners, speed * max(t, 0.0))
        x, y = float(pos[0]), float(pos[1])
        vx, vy = float(direction[0] * speed), float(direction[1] * speed)
        return {
            "timestamp": float(t),
            "x_true": x,
            "y_true": y,
            "vx_true": vx,
            "vy_true": vy,
            "speed_true": float(math.hypot(vx, vy)),
            "yaw_true": float(yaw),
        }
    elif trajectory == "s_curve":
        length = max(right - left, 1e-6)
        phase = (speed * max(t, 0.0) / (2.0 * length)) % 1.0
        u, sign = triangular_wave(phase)
        x = left + u * length
        amp = 0.35 * (top - bottom)
        y = cy + amp * math.sin(2.0 * math.pi * u)
        vx = sign * speed
        dydx = amp * 2.0 * math.pi * math.cos(2.0 * math.pi * u) / length
        vy = dydx * vx
        scale = speed / max(math.hypot(vx, vy), 1e-12)
        vx, vy = vx * scale, vy * scale
    else:
        raise ValueError(f"unsupported trajectory: {trajectory}")

    return {
        "timestamp": float(t),
        "x_true": float(x),
        "y_true": float(y),
        "vx_true": float(vx),
        "vy_true": float(vy),
        "speed_true": float(math.hypot(vx, vy)),
        "yaw_true": float(math.atan2(vy, vx)),
    }


def ranges_from_xy(xy: np.ndarray, anchors: np.ndarray) -> np.ndarray:
    """Compute range from a 2D point to anchors."""
    return np.linalg.norm(anchors - xy[None, :], axis=1)


def range_ls(anchors: np.ndarray, ranges: np.ndarray, valid: np.ndarray, initial_xy: np.ndarray) -> tuple[np.ndarray, str]:
    """Gauss-Newton least-squares range-only localization."""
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


def _join_anchor_ids(ids: Iterable[int]) -> str:
    """Format anchor id list for CSV diagnostics."""
    ids = [int(i) for i in ids]
    return ";".join(str(i) for i in ids) if ids else ""


def _join_anchor_reasons(reason_map: dict[int, list[str]]) -> str:
    """Format per-anchor rejection reasons for CSV diagnostics."""
    parts = []
    for anchor_id in sorted(reason_map):
        reasons = [r for r in reason_map[anchor_id] if r]
        if reasons:
            parts.append(f"A{anchor_id}:{'|'.join(reasons)}")
    return ";".join(parts) if parts else "none"


def _empty_range_update_diag(reason: str, valid_count: int = 0) -> dict[str, float | int | bool | str]:
    """Return a complete range-update diagnostic record."""
    return {
        "accepted": False,
        "accepted_count": 0,
        "rejected_count": int(valid_count),
        "rejected_anchor_ids": "",
        "reject_reasons": reason,
        "positive_large_residual_anchor_ids": "",
        "innovation": np.nan,
        "max_innovation": np.nan,
        "mean_innovation": np.nan,
        "gate_m": np.nan,
        "reason": reason,
    }


class RangeEKF:
    """Constant-velocity EKF with range and optional velocity pseudo updates."""

    def __init__(self, init_xy: np.ndarray, init_v: np.ndarray, process_std: float = 0.2):
        self.x = np.array([init_xy[0], init_xy[1], init_v[0], init_v[1]], dtype=float)
        self.P = np.diag([0.25, 0.25, 0.5, 0.5])
        self.process_std = float(process_std)
        self.initialized = True

    def predict(self, dt: float) -> None:
        """Predict state with a constant velocity model."""
        dt = max(float(dt), 0.0)
        F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        q = self.process_std**2
        Q = q * np.array(
            [
                [dt**4 / 4, 0, dt**3 / 2, 0],
                [0, dt**4 / 4, 0, dt**3 / 2],
                [dt**3 / 2, 0, dt**2, 0],
                [0, dt**3 / 2, 0, dt**2],
            ],
            dtype=float,
        )
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q

    def update_ranges(
        self,
        anchors: np.ndarray,
        ranges: np.ndarray,
        valid: np.ndarray,
        sigma: float,
        gate_m: float,
        *,
        prefit_consistency: bool = False,
        allow_position_fallback: bool = False,
    ) -> dict[str, float | int | bool | str]:
        """Update with range measurements after per-anchor innovation gating.

        The gating uses only estimator-available quantities: predicted range,
        measured range, measurement sigma, and optional prefit LS consistency.
        It intentionally does not use NLOS labels or true target position.
        """
        ranges = np.asarray(ranges, dtype=float)
        valid_mask = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
        valid_idx = np.where(valid_mask)[0]
        if valid_idx.size < 3:
            return _empty_range_update_diag("not_enough_valid_anchors", int(valid_idx.size))

        scalar_gate_floor = max(3.0 * max(float(sigma), 1e-6), 0.05)
        if np.isfinite(gate_m) and gate_m > 0:
            scalar_gate_floor = min(float(gate_m), scalar_gate_floor)

        xy = self.x[:2]
        pred_all = ranges_from_xy(xy, anchors)
        residual_by_prediction = ranges - pred_all
        valid_residuals = residual_by_prediction[valid_idx]
        reject_reasons: dict[int, list[str]] = {int(i): [] for i in valid_idx}
        collectively_consistent = False
        gate_by_anchor: dict[int, float] = {}
        for anchor_id in valid_idx:
            pred_i = max(float(pred_all[anchor_id]), 1e-9)
            h_i = np.zeros(4, dtype=float)
            h_i[:2] = (xy - anchors[anchor_id]) / pred_i
            predicted_std_i = math.sqrt(max(float(h_i @ self.P @ h_i.T), 0.0) + max(float(sigma), 1e-6) ** 2)
            adaptive_gate_i = max(scalar_gate_floor, 3.0 * predicted_std_i)
            if np.isfinite(gate_m) and gate_m > 0:
                adaptive_gate_i = min(float(gate_m), adaptive_gate_i)
            gate_by_anchor[int(anchor_id)] = float(adaptive_gate_i)

        if prefit_consistency and valid_idx.size >= 4:
            ls_all, reason_all = range_ls(anchors, ranges, valid_mask, xy)
            if reason_all == "ok" and np.all(np.isfinite(ls_all)):
                prefit_residuals = ranges[valid_idx] - ranges_from_xy(ls_all, anchors)[valid_idx]
                prefit_rms = float(np.sqrt(np.mean(prefit_residuals * prefit_residuals)))
                if prefit_rms <= max(2.5 * max(float(sigma), 1e-6), 0.02):
                    collectively_consistent = True
                worst_local = int(np.argmax(np.abs(prefit_residuals)))
                worst_anchor = int(valid_idx[worst_local])
                valid_without_worst = valid_mask.copy()
                valid_without_worst[worst_anchor] = False
                ls_drop, reason_drop = range_ls(anchors, ranges, valid_without_worst, ls_all)
                if reason_drop == "ok" and np.all(np.isfinite(ls_drop)):
                    residual_drop = ranges[valid_without_worst] - ranges_from_xy(ls_drop, anchors)[valid_without_worst]
                    norm_all = float(np.linalg.norm(prefit_residuals))
                    norm_drop = float(np.linalg.norm(residual_drop))
                    worst_abs = float(abs(prefit_residuals[worst_local]))
                    if norm_all > 1e-12 and norm_drop < 0.6 * norm_all and worst_abs > gate_by_anchor.get(worst_anchor, scalar_gate_floor):
                        reject_reasons[worst_anchor].append("prefit_consistency")

        positive_large_residual_ids: list[int] = []
        for anchor_id in valid_idx:
            if collectively_consistent and not any(reject_reasons.values()):
                break
            residual_i = float(residual_by_prediction[anchor_id])
            gate_i = gate_by_anchor[int(anchor_id)]
            if abs(residual_i) > gate_i:
                if residual_i > gate_i:
                    reject_reasons[int(anchor_id)].append("positive_large_residual")
                    positive_large_residual_ids.append(int(anchor_id))
                else:
                    reject_reasons[int(anchor_id)].append("negative_large_residual")

        rejected_ids = [int(i) for i in valid_idx if reject_reasons[int(i)]]
        idx = np.array([int(i) for i in valid_idx if not reject_reasons[int(i)]], dtype=int)
        if idx.size < 3:
            if allow_position_fallback:
                ls_xy, ls_reason = range_ls(anchors, ranges, valid_mask, xy)
                if ls_reason == "ok" and np.all(np.isfinite(ls_xy)):
                    self.x[:2] = ls_xy
                    self.P[:2, :2] = self.P[:2, :2] + np.eye(2) * max(0.05, float(sigma)) ** 2
                    return {
                        "accepted": True,
                        "accepted_count": int(valid_idx.size),
                        "rejected_count": int(len(rejected_ids)),
                        "rejected_anchor_ids": _join_anchor_ids(rejected_ids),
                        "reject_reasons": _join_anchor_reasons(reject_reasons),
                        "positive_large_residual_anchor_ids": _join_anchor_ids(positive_large_residual_ids),
                        "innovation": float(np.linalg.norm(valid_residuals)),
                        "max_innovation": float(np.max(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
                        "mean_innovation": float(np.mean(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
                        "gate_m": float(max(gate_by_anchor.values())) if gate_by_anchor else np.nan,
                        "reason": "position_fallback_ls",
                    }
            return {
                "accepted": False,
                "accepted_count": int(idx.size),
                "rejected_count": int(len(rejected_ids)),
                "rejected_anchor_ids": _join_anchor_ids(rejected_ids),
                "reject_reasons": _join_anchor_reasons(reject_reasons),
                "positive_large_residual_anchor_ids": _join_anchor_ids(positive_large_residual_ids),
                "innovation": float(np.linalg.norm(valid_residuals)),
                "max_innovation": float(np.max(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
                "mean_innovation": float(np.mean(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
                "gate_m": float(max(gate_by_anchor.values())) if gate_by_anchor else np.nan,
                "reason": "not_enough_accepted_anchors",
            }
        pred = np.maximum(pred_all[idx], 1e-9)
        diffs = xy[None, :] - anchors[idx]
        H = np.zeros((idx.size, 4), dtype=float)
        H[:, :2] = diffs / pred[:, None]
        y = ranges[idx] - pred
        R = np.eye(idx.size) * max(float(sigma), 1e-6) ** 2
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.pinv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(4) - K @ H) @ self.P
        return {
            "accepted": True,
            "accepted_count": int(idx.size),
            "rejected_count": int(len(rejected_ids)),
            "rejected_anchor_ids": _join_anchor_ids(rejected_ids),
            "reject_reasons": _join_anchor_reasons(reject_reasons),
            "positive_large_residual_anchor_ids": _join_anchor_ids(positive_large_residual_ids),
            "innovation": float(np.linalg.norm(y)),
            "max_innovation": float(np.max(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
            "mean_innovation": float(np.mean(np.abs(valid_residuals))) if valid_residuals.size else np.nan,
            "gate_m": float(max(gate_by_anchor.values())) if gate_by_anchor else np.nan,
            "reason": "ok",
        }

    def update_velocity(self, vx: float, vy: float, speed_sigma: float) -> None:
        """Update with IMU-derived velocity pseudo measurement."""
        z = np.array([vx, vy], dtype=float)
        H = np.array([[0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        R = np.eye(2) * max(float(speed_sigma), 1e-6) ** 2
        y = z - H @ self.x
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.pinv(S)
        self.x = self.x + K @ y
        self.P = (np.eye(4) - K @ H) @ self.P


@dataclass
class SimConfig:
    """Serializable dynamic cart run configuration."""

    run_id: str
    trajectory: str
    speed_mps: float
    duration_s: float
    output_rate_hz: float
    acoustic_rate_hz: float
    uwb_rate_hz: float
    measurement_mode: str
    poll_interval_s: float
    acoustic_range_sigma_m: float
    uwb_range_sigma_m: float
    tof_offset_m: float
    tof_offset_samples: float | None
    sample_rate: float
    sound_speed: float
    dropout_prob: float
    dropout_anchor_id: int
    dropout_start_s: float
    dropout_end_s: float
    measurement_delay_s: float
    nlos_prob: float
    nlos_bias_min_m: float
    nlos_bias_max_m: float
    imu_speed_sigma_mps: float
    imu_yaw_sigma_deg: float
    random_seed: int
    range_gate_m: float
    enable_uwb: bool
    enable_imu: bool
    enable_fusion: bool
    anchors: list[list[float]]
    delay_definition: str = "system output at t reflects target state at t - measurement_delay_s"


def build_config(args: argparse.Namespace) -> SimConfig:
    """Build a serializable configuration, resolving TOF offset samples."""
    tof_offset_m = float(args.tof_offset_m)
    if args.tof_offset_samples is not None:
        tof_offset_m += float(args.tof_offset_samples) / float(args.sample_rate) * float(args.sound_speed)
    return SimConfig(
        run_id=args.run_id or uuid.uuid4().hex[:12],
        trajectory=args.trajectory,
        speed_mps=float(args.speed_mps),
        duration_s=float(args.duration_s),
        output_rate_hz=float(args.output_rate_hz),
        acoustic_rate_hz=float(args.acoustic_rate_hz),
        uwb_rate_hz=float(args.uwb_rate_hz),
        measurement_mode=args.measurement_mode,
        poll_interval_s=float(args.poll_interval_s),
        acoustic_range_sigma_m=float(args.acoustic_range_sigma_m),
        uwb_range_sigma_m=float(args.uwb_range_sigma_m),
        tof_offset_m=float(tof_offset_m),
        tof_offset_samples=args.tof_offset_samples,
        sample_rate=float(args.sample_rate),
        sound_speed=float(args.sound_speed),
        dropout_prob=float(args.dropout_prob),
        dropout_anchor_id=int(args.dropout_anchor_id),
        dropout_start_s=float(args.dropout_start_s),
        dropout_end_s=float(args.dropout_end_s),
        measurement_delay_s=float(args.measurement_delay_s),
        nlos_prob=float(args.nlos_prob),
        nlos_bias_min_m=float(args.nlos_bias_min_m),
        nlos_bias_max_m=float(args.nlos_bias_max_m),
        imu_speed_sigma_mps=float(args.imu_speed_sigma_mps),
        imu_yaw_sigma_deg=float(args.imu_yaw_sigma_deg),
        random_seed=int(args.random_seed),
        range_gate_m=float(args.range_gate_m),
        enable_uwb=bool(args.enable_uwb),
        enable_imu=bool(args.enable_imu),
        enable_fusion=bool(args.enable_fusion and args.enable_uwb and args.enable_imu),
        anchors=np.asarray(args.anchors, dtype=float).tolist(),
    )


def simulate_measurements(
    cfg: SimConfig,
    anchors: np.ndarray,
    t: float,
    rng: np.random.Generator,
) -> dict[str, object]:
    """Generate acoustic and UWB ranges with delay, polling, dropout, and NLOS."""
    acoustic = np.full(ANCHOR_COUNT, np.nan)
    uwb = np.full(ANCHOR_COUNT, np.nan)
    true_ranges = np.full(ANCHOR_COUNT, np.nan)
    valid = np.ones(ANCHOR_COUNT, dtype=bool)
    nlos = np.zeros(ANCHOR_COUNT, dtype=bool)
    nlos_bias = np.zeros(ANCHOR_COUNT, dtype=float)
    dropout_reason = []

    for i in range(ANCHOR_COUNT):
        # polling 模式下，第 i 个 anchor 的测量时刻不同；measurement_delay_s 进一步把观测回退到过去。
        poll_dt = i * cfg.poll_interval_s if cfg.measurement_mode == "polling" else 0.0
        t_meas = max(0.0, t + poll_dt - cfg.measurement_delay_s)
        state = trajectory_state(cfg.trajectory, t_meas, cfg.speed_mps, anchors, cfg.duration_s)
        xy = np.array([state["x_true"], state["y_true"]], dtype=float)
        r_true = float(np.linalg.norm(xy - anchors[i]))
        true_ranges[i] = r_true

        block_drop = cfg.dropout_anchor_id == i and cfg.dropout_start_s <= t <= cfg.dropout_end_s
        random_drop = rng.random() < cfg.dropout_prob
        if block_drop or random_drop:
            valid[i] = False
            reason = "block_dropout" if block_drop else "random_dropout"
            dropout_reason.append(f"A{i}:{reason}")
            continue

        nlos_i = rng.random() < cfg.nlos_prob
        if nlos_i:
            nlos[i] = True
            # NLOS bias 表示额外路径长度，所以按建模约定通常为正值。
            nlos_bias[i] = rng.uniform(cfg.nlos_bias_min_m, cfg.nlos_bias_max_m)
        acoustic[i] = r_true + cfg.tof_offset_m + nlos_bias[i] + rng.normal(0.0, cfg.acoustic_range_sigma_m)
        uwb[i] = r_true + rng.normal(0.0, cfg.uwb_range_sigma_m)

    return {
        "true_ranges": true_ranges,
        "acoustic": acoustic,
        "uwb": uwb,
        "valid": valid,
        "nlos": nlos,
        "nlos_bias": nlos_bias,
        "dropout_reason": ";".join(dropout_reason) if dropout_reason else "none",
    }


def measurement_due(frame_id: int, output_rate_hz: float, sensor_rate_hz: float) -> bool:
    """Return whether a sensor measurement is available at this output frame."""
    if sensor_rate_hz <= 0:
        return False
    if sensor_rate_hz >= output_rate_hz:
        return True
    step = max(1, int(round(output_rate_hz / sensor_rate_hz)))
    return frame_id % step == 0


def row_anchor_fields(row: dict[str, object], anchors: np.ndarray, meas: dict[str, object]) -> None:
    """Append per-anchor coordinates and measurement diagnostics to a result row."""
    true_ranges = np.asarray(meas["true_ranges"], dtype=float)
    acoustic = np.asarray(meas["acoustic"], dtype=float)
    uwb = np.asarray(meas.get("uwb", np.full(ANCHOR_COUNT, np.nan)), dtype=float)
    valid = np.asarray(meas["valid"], dtype=bool)
    nlos = np.asarray(meas["nlos"], dtype=bool)
    nlos_bias = np.asarray(meas["nlos_bias"], dtype=float)
    for i in range(ANCHOR_COUNT):
        row[f"anchor_{i}_x"] = float(anchors[i, 0])
        row[f"anchor_{i}_y"] = float(anchors[i, 1])
        row[f"anchor_{i}_range_true"] = float(true_ranges[i])
        row[f"anchor_{i}_range_acoustic_meas"] = float(acoustic[i]) if np.isfinite(acoustic[i]) else np.nan
        row[f"anchor_{i}_valid"] = bool(valid[i])
        # nlos / nlos_bias 是仿真标签与误差分量，只用于结果诊断，不应该作为 estimator 输入。
        row[f"anchor_{i}_nlos"] = bool(nlos[i])
        row[f"anchor_{i}_nlos_bias_m"] = float(nlos_bias[i])


def run_case(args: argparse.Namespace) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run one dynamic cart simulation case."""
    out_dir = Path(args.out)
    if (out_dir / "results.csv").exists() and not args.overwrite:
        raise FileExistsError(f"{out_dir}/results.csv already exists; use --overwrite or choose a new --out")
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = build_config(args)
    anchors = np.asarray(cfg.anchors, dtype=float)
    rng = np.random.default_rng(cfg.random_seed)
    n_frames = max(1, int(round(cfg.duration_s * cfg.output_rate_hz)) + 1)
    dt = 1.0 / cfg.output_rate_hz
    times = np.arange(n_frames, dtype=float) * dt

    init_state = trajectory_state(cfg.trajectory, 0.0, cfg.speed_mps, anchors, cfg.duration_s)
    init_xy = np.array([init_state["x_true"], init_state["y_true"]], dtype=float)
    init_v = np.array([init_state["vx_true"], init_state["vy_true"]], dtype=float)
    acoustic_sensor = sensors.AcousticRangeSensor()
    uwb_sensor = sensors.UWBRangeSensor() if cfg.enable_uwb else None
    imu_sensor = sensors.IMUSensor() if cfg.enable_imu else None
    ls_localizer = estimators.RangeOnlyLSLocalizer(init_xy)
    acoustic_ekf = estimators.RangeEKF(init_xy, init_v)
    uwb_ekf = estimators.RangeEKF(init_xy, init_v) if cfg.enable_uwb else None
    fusion_ekf = estimators.FusionEKF(init_xy, init_v) if cfg.enable_fusion else None
    rows: list[dict[str, object]] = []

    for k, t in enumerate(times):
        truth = trajectory_state(cfg.trajectory, float(t), cfg.speed_mps, anchors, cfg.duration_s)
        true_xy = np.array([truth["x_true"], truth["y_true"]], dtype=float)
        meas = acoustic_sensor.generate(cfg, anchors, float(t), rng, trajectory_state)
        acoustic_due = measurement_due(k, cfg.output_rate_hz, cfg.acoustic_rate_hz)
        uwb_due = measurement_due(k, cfg.output_rate_hz, cfg.uwb_rate_hz)
        if not acoustic_due:
            meas["acoustic"] = np.full(ANCHOR_COUNT, np.nan)
            meas["valid"] = np.zeros(ANCHOR_COUNT, dtype=bool)
        acoustic = np.asarray(meas["acoustic"], dtype=float)
        valid = np.asarray(meas["valid"], dtype=bool) & np.isfinite(acoustic)
        uwb = np.full(ANCHOR_COUNT, np.nan)
        uwb_valid = np.zeros(ANCHOR_COUNT, dtype=bool)
        uwb_meas: dict[str, object] | None = None
        if cfg.enable_uwb and uwb_sensor is not None and uwb_due:
            uwb_meas = uwb_sensor.generate(cfg, anchors, float(t), rng, trajectory_state)
            uwb = np.asarray(uwb_meas["uwb"], dtype=float)
            uwb_valid = np.asarray(uwb_meas["valid"], dtype=bool) & np.isfinite(uwb)

        ls_result = ls_localizer.estimate(anchors, acoustic, valid, true_xy=true_xy)
        ls_xy = np.asarray(ls_result["xy"], dtype=float)

        if k > 0:
            acoustic_ekf.predict(dt)
            if uwb_ekf is not None:
                uwb_ekf.predict(dt)
            if fusion_ekf is not None:
                fusion_ekf.predict(dt)

        # 这里的 timestamp 是输出帧时刻；measurement_delay_s / polling 可能让观测对应更早的真实位置。
        acoustic_diag = acoustic_ekf.update_ranges(
            anchors,
            acoustic,
            valid,
            cfg.acoustic_range_sigma_m,
            cfg.range_gate_m,
            prefit_consistency=True,
            allow_position_fallback=True,
        )
        uwb_diag = None
        if uwb_ekf is not None:
            uwb_diag = uwb_ekf.update_ranges(
                anchors,
                uwb,
                uwb_valid,
                cfg.uwb_range_sigma_m,
                cfg.range_gate_m,
                prefit_consistency=True,
                allow_position_fallback=True,
            )

        imu_prior = None
        if imu_sensor is not None:
            imu_prior = imu_sensor.generate(truth, cfg, rng)
        fusion_diag = None
        if fusion_ekf is not None:
            fusion_diag = fusion_ekf.update(
                anchors,
                acoustic,
                valid,
                cfg.acoustic_range_sigma_m,
                uwb if cfg.enable_uwb else None,
                uwb_valid if cfg.enable_uwb else None,
                cfg.uwb_range_sigma_m,
                cfg.range_gate_m,
                imu_prior=imu_prior,
            )

        acoustic_xy = acoustic_ekf.x[:2].copy()
        uwb_xy = uwb_ekf.x[:2].copy() if uwb_ekf is not None else np.array([np.nan, np.nan])
        fusion_xy = fusion_ekf.x[:2].copy() if fusion_ekf is not None else np.array([np.nan, np.nan])
        delay_truth = trajectory_state(cfg.trajectory, max(0.0, float(t) - cfg.measurement_delay_s), cfg.speed_mps, anchors, cfg.duration_s)
        delay_xy = np.array([delay_truth["x_true"], delay_truth["y_true"]], dtype=float)

        row: dict[str, object] = {
            # 这些字段按“输出时刻”组织，便于后续 summary / replay 对齐。
            "run_id": cfg.run_id,
            "trajectory_type": cfg.trajectory,
            "speed_mps": cfg.speed_mps,
            "measurement_mode": cfg.measurement_mode,
            "poll_interval_s": cfg.poll_interval_s,
            "timestamp": float(t),
            **truth,
            "x_est_ls": float(ls_xy[0]) if np.isfinite(ls_xy[0]) else np.nan,
            "y_est_ls": float(ls_xy[1]) if np.isfinite(ls_xy[1]) else np.nan,
            "error_ls": ls_result["error"],
            "fail_reason_ls": ls_result["reason"],
            "x_est_acoustic_ekf": float(acoustic_xy[0]),
            "y_est_acoustic_ekf": float(acoustic_xy[1]),
            "error_acoustic_ekf": float(np.linalg.norm(acoustic_xy - true_xy)),
            "innovation_acoustic_ekf": acoustic_diag["innovation"],
            "ekf_update_accepted": acoustic_diag["accepted"],
            "acoustic_accepted_count": acoustic_diag["accepted_count"],
            "acoustic_rejected_count": acoustic_diag["rejected_count"],
            "acoustic_rejected_anchor_ids": acoustic_diag["rejected_anchor_ids"],
            "acoustic_reject_reasons": acoustic_diag["reject_reasons"],
            "acoustic_reject_reason": acoustic_diag["reason"],
            "acoustic_gate_m": acoustic_diag["gate_m"],
            "positive_large_acoustic_residual_anchor_ids": acoustic_diag["positive_large_residual_anchor_ids"],
            "max_acoustic_innovation_m": acoustic_diag["max_innovation"],
            "mean_acoustic_innovation_m": acoustic_diag["mean_innovation"],
            "acoustic_measurement_available": bool(acoustic_due),
            "valid_anchor_count": int(np.sum(valid)),
            "nlos_anchor_count": int(np.sum(np.asarray(meas["nlos"], dtype=bool))),
            "dropout_anchor_count": int(ANCHOR_COUNT - np.sum(np.asarray(meas["valid"], dtype=bool))),
            "dropout_reason": meas["dropout_reason"],
            "measurement_delay_s": cfg.measurement_delay_s,
            # 这不是 estimator 的最终输出误差，而是“如果不补偿 delay，真值位置会偏多少”的诊断量。
            "position_error_without_delay_compensation": float(np.linalg.norm(true_xy - delay_xy)),
            "tof_offset_m": cfg.tof_offset_m,
            "tof_offset_samples": cfg.tof_offset_samples if cfg.tof_offset_samples is not None else np.nan,
            "sample_rate": cfg.sample_rate,
            "sound_speed": cfg.sound_speed,
            "acoustic_range_sigma_m": cfg.acoustic_range_sigma_m,
            "random_seed": cfg.random_seed,
            "enable_uwb": cfg.enable_uwb,
            "enable_imu": cfg.enable_imu,
            "enable_fusion": cfg.enable_fusion,
        }
        if cfg.enable_uwb and uwb_diag is not None:
            row.update(
                {
                    "x_est_uwb_ekf": float(uwb_xy[0]),
                    "y_est_uwb_ekf": float(uwb_xy[1]),
                    "error_uwb_ekf": float(np.linalg.norm(uwb_xy - true_xy)),
                    "innovation_uwb_ekf": uwb_diag["innovation"],
                    "uwb_update_accepted": uwb_diag["accepted"],
                    "uwb_accepted_count": uwb_diag["accepted_count"],
                    "uwb_rejected_count": uwb_diag["rejected_count"],
                    "uwb_rejected_anchor_ids": uwb_diag["rejected_anchor_ids"],
                    "uwb_reject_reasons": uwb_diag["reject_reasons"],
                    "uwb_reject_reason": uwb_diag["reason"],
                    "uwb_gate_m": uwb_diag["gate_m"],
                    "max_uwb_innovation_m": uwb_diag["max_innovation"],
                    "mean_uwb_innovation_m": uwb_diag["mean_innovation"],
                    "uwb_measurement_available": bool(uwb_due),
                    "uwb_range_sigma_m": cfg.uwb_range_sigma_m,
                }
            )
        if cfg.enable_imu and imu_prior is not None:
            row.update({"imu_speed_meas_mps": float(imu_prior["speed"]), "imu_yaw_meas_rad": float(imu_prior["yaw"])})
        if cfg.enable_fusion and fusion_diag is not None:
            fusion_acoustic_diag = fusion_diag["acoustic"]
            fusion_uwb_diag = fusion_diag["uwb"]
            row.update(
                {
                    "x_est_fusion_ekf": float(fusion_xy[0]),
                    "y_est_fusion_ekf": float(fusion_xy[1]),
                    "error_fusion_ekf": float(np.linalg.norm(fusion_xy - true_xy)),
                    "fusion_innovation_acoustic": fusion_acoustic_diag["innovation"],
                    "fusion_innovation_uwb": fusion_uwb_diag["innovation"],
                    "used_acoustic": bool(fusion_acoustic_diag["accepted"]),
                    "used_uwb": bool(fusion_uwb_diag["accepted"]),
                    "used_imu": bool(imu_prior is not None),
                    "fusion_used_acoustic_count": int(fusion_acoustic_diag["accepted_count"]) if fusion_acoustic_diag["accepted"] else 0,
                    "fusion_used_uwb_count": int(fusion_uwb_diag["accepted_count"]) if fusion_uwb_diag["accepted"] else 0,
                    "fusion_update_source": fusion_diag["source"],
                    "fusion_rejected_measurement_count": int(fusion_acoustic_diag["rejected_count"]) + int(fusion_uwb_diag["rejected_count"]),
                    "fusion_reject_reason": f"acoustic:{fusion_acoustic_diag['reason']};uwb:{fusion_uwb_diag['reason']}",
                    "fusion_acoustic_rejected_anchor_ids": fusion_acoustic_diag["rejected_anchor_ids"],
                    "fusion_acoustic_reject_reasons": fusion_acoustic_diag["reject_reasons"],
                    "fusion_uwb_rejected_anchor_ids": fusion_uwb_diag["rejected_anchor_ids"],
                    "fusion_uwb_reject_reasons": fusion_uwb_diag["reject_reasons"],
                    "fusion_max_acoustic_innovation_m": fusion_acoustic_diag["max_innovation"],
                    "fusion_mean_acoustic_innovation_m": fusion_acoustic_diag["mean_innovation"],
                    "fusion_max_uwb_innovation_m": fusion_uwb_diag["max_innovation"],
                    "fusion_mean_uwb_innovation_m": fusion_uwb_diag["mean_innovation"],
                }
            )
        row_anchor_fields(row, anchors, meas)
        if cfg.enable_uwb and uwb_meas is not None:
            for i in range(ANCHOR_COUNT):
                row[f"anchor_{i}_range_uwb_meas"] = float(uwb[i]) if np.isfinite(uwb[i]) else np.nan
        rows.append(row)

    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "results.csv", index=False, encoding="utf-8")
    summary_df = write_summary(out_dir, df, cfg)
    write_config(out_dir, cfg, args)
    write_plots(out_dir, df, anchors)
    return df, summary_df


def write_config(out_dir: Path, cfg: SimConfig, args: argparse.Namespace) -> None:
    """Save run configuration metadata."""
    payload = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "command": " ".join(sys.argv),
        "config": asdict(cfg),
        "note": "lightweight dynamic error-injection simulation, not a full acoustic wave simulation",
    }
    (out_dir / "run_config.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_summary(out_dir: Path, df: pd.DataFrame, cfg: SimConfig) -> pd.DataFrame:
    """Write summary.json and summary.csv for all methods."""
    method_cols = {
        "ls": "error_ls",
        "acoustic_ekf": "error_acoustic_ekf",
    }
    if cfg.enable_uwb and "error_uwb_ekf" in df:
        method_cols["uwb_ekf"] = "error_uwb_ekf"
    if cfg.enable_fusion and "error_fusion_ekf" in df:
        method_cols["fusion_ekf"] = "error_fusion_ekf"
    acoustic_total = df["acoustic_accepted_count"].to_numpy(dtype=float) + df["acoustic_rejected_count"].to_numpy(dtype=float)
    if {"uwb_accepted_count", "uwb_rejected_count"}.issubset(df.columns):
        uwb_total = df["uwb_accepted_count"].to_numpy(dtype=float) + df["uwb_rejected_count"].to_numpy(dtype=float)
        mean_uwb_accepted = float(df["uwb_accepted_count"].mean())
        mean_uwb_rejected = float(df["uwb_rejected_count"].mean())
        uwb_rejection_rate = float(df["uwb_rejected_count"].sum() / max(np.nansum(uwb_total), 1.0))
    else:
        mean_uwb_accepted = np.nan
        mean_uwb_rejected = np.nan
        uwb_rejection_rate = np.nan
    gating_stats = {
        "mean_acoustic_accepted_count": float(df["acoustic_accepted_count"].mean()),
        "mean_acoustic_rejected_count": float(df["acoustic_rejected_count"].mean()),
        "acoustic_rejection_rate": float(df["acoustic_rejected_count"].sum() / max(np.nansum(acoustic_total), 1.0)),
        "mean_uwb_accepted_count": mean_uwb_accepted,
        "mean_uwb_rejected_count": mean_uwb_rejected,
        "uwb_rejection_rate": uwb_rejection_rate,
    }
    rows = []
    for method, col in method_cols.items():
        stats = finite_stats(df[col].to_numpy(dtype=float))
        valid_count = int(np.isfinite(df[col].to_numpy(dtype=float)).sum())
        stats["valid_frame_rate"] = valid_count / max(len(df), 1)
        stats["lost_frame_count"] = int(len(df) - valid_count)
        row = {
            "trajectory_type": cfg.trajectory,
            "speed_mps": cfg.speed_mps,
            "measurement_mode": cfg.measurement_mode,
            "poll_interval_s": cfg.poll_interval_s,
            "error_source_config": error_source_label(cfg),
            "method": method,
            **stats,
            **gating_stats,
        }
        rows.append(row)
    summary_df = pd.DataFrame(rows)
    summary_df.to_csv(out_dir / "summary.csv", index=False, encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary_df


def error_source_label(cfg: SimConfig) -> str:
    """Compact label for batch summaries."""
    return (
        f"ac{cfg.acoustic_range_sigma_m:g}_uwb{cfg.uwb_range_sigma_m:g}_off{cfg.tof_offset_m:g}_"
        f"drop{cfg.dropout_prob:g}_nlos{cfg.nlos_prob:g}_delay{cfg.measurement_delay_s:g}"
    )


def write_plots(out_dir: Path, df: pd.DataFrame, anchors: np.ndarray) -> None:
    """Write per-case diagnostic figures."""
    plot_anchor_layout(out_dir, anchors)
    plot_trajectory(out_dir, df, anchors)
    plot_error_vs_time(out_dir, df)
    plot_error_cdf(out_dir, df)
    plot_anchor_ranges(out_dir, df)
    plot_nlos_dropout(out_dir, df)


def plot_anchor_layout(out_dir: Path, anchors: np.ndarray) -> None:
    """Plot anchor layout only."""
    fig, ax = plt.subplots(figsize=(6, 4), dpi=160)
    ax.scatter(anchors[:, 0], anchors[:, 1], c="tab:red", marker="^", s=110)
    for i, a in enumerate(anchors):
        ax.text(a[0], a[1], f" anchor_{i}", va="bottom")
    closed = np.vstack([anchors, anchors[0]])
    ax.plot(closed[:, 0], closed[:, 1], "--", color="tab:gray", alpha=0.7)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title("anchor layout")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "anchor_layout.png")
    plt.close(fig)


def plot_trajectory(out_dir: Path, df: pd.DataFrame, anchors: np.ndarray) -> None:
    """Plot true and estimated trajectories."""
    fig, ax = plt.subplots(figsize=(7, 5), dpi=160)
    ax.plot(df["x_true"], df["y_true"], "k-", label="true")
    ax.plot(df["x_est_ls"], df["y_est_ls"], ".", label="range-only LS", alpha=0.7)
    ax.plot(df["x_est_acoustic_ekf"], df["y_est_acoustic_ekf"], "-", label="acoustic EKF")
    if {"x_est_uwb_ekf", "y_est_uwb_ekf"}.issubset(df.columns):
        ax.plot(df["x_est_uwb_ekf"], df["y_est_uwb_ekf"], "-", label="UWB EKF")
    if {"x_est_fusion_ekf", "y_est_fusion_ekf"}.issubset(df.columns):
        ax.plot(df["x_est_fusion_ekf"], df["y_est_fusion_ekf"], "-", label="fusion EKF")
    ax.scatter(anchors[:, 0], anchors[:, 1], c="tab:red", marker="^", s=80, label="anchors")
    for i, a in enumerate(anchors):
        ax.text(a[0], a[1], f" A{i}")
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, alpha=0.3)
    ax.set_title("trajectory overlay")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "trajectory_overlay.png")
    plt.close(fig)


def plot_error_vs_time(out_dir: Path, df: pd.DataFrame) -> None:
    """Plot localization error over time."""
    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    for label, col in [
        ("LS", "error_ls"),
        ("acoustic EKF", "error_acoustic_ekf"),
        ("UWB EKF", "error_uwb_ekf"),
        ("fusion EKF", "error_fusion_ekf"),
    ]:
        if col in df:
            ax.plot(df["timestamp"], df[col], label=label)
    ax.set_xlabel("time (s)")
    ax.set_ylabel("error (m)")
    ax.set_title("error vs time")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "error_vs_time.png")
    plt.close(fig)


def plot_error_cdf(out_dir: Path, df: pd.DataFrame) -> None:
    """Plot CDF of localization errors."""
    fig, ax = plt.subplots(figsize=(6, 4), dpi=160)
    for label, col in [
        ("LS", "error_ls"),
        ("acoustic EKF", "error_acoustic_ekf"),
        ("UWB EKF", "error_uwb_ekf"),
        ("fusion EKF", "error_fusion_ekf"),
    ]:
        if col not in df:
            continue
        vals = np.sort(df[col].dropna().to_numpy(dtype=float))
        if vals.size:
            ax.plot(vals, np.arange(1, vals.size + 1) / vals.size, label=label)
    ax.set_xlabel("error (m)")
    ax.set_ylabel("CDF")
    ax.set_title("error CDF")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "error_cdf.png")
    plt.close(fig)


def plot_anchor_ranges(out_dir: Path, df: pd.DataFrame) -> None:
    """Plot true and acoustic measured ranges per anchor."""
    fig, axes = plt.subplots(ANCHOR_COUNT, 1, figsize=(8, 7), dpi=150, sharex=True)
    for i, ax in enumerate(axes):
        ax.plot(df["timestamp"], df[f"anchor_{i}_range_true"], label="true", color="black")
        ax.plot(df["timestamp"], df[f"anchor_{i}_range_acoustic_meas"], ".", label="acoustic", alpha=0.7)
        ax.set_ylabel(f"A{i} (m)")
        ax.grid(True, alpha=0.25)
    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("time (s)")
    fig.suptitle("anchor true vs acoustic measured ranges")
    fig.tight_layout()
    fig.savefig(out_dir / "anchor_ranges_vs_time.png")
    plt.close(fig)


def plot_nlos_dropout(out_dir: Path, df: pd.DataFrame) -> None:
    """Plot NLOS and dropout timeline."""
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=160)
    for i in range(ANCHOR_COUNT):
        nlos = df[f"anchor_{i}_nlos"].astype(int).to_numpy()
        dropout = (~df[f"anchor_{i}_valid"].astype(bool)).astype(int).to_numpy()
        ax.scatter(df["timestamp"], np.full(len(df), i + 0.18), c=nlos, cmap="Oranges", marker="s", s=25, label="NLOS" if i == 0 else None)
        ax.scatter(df["timestamp"], np.full(len(df), i - 0.18), c=dropout, cmap="Reds", marker="x", s=25, label="dropout" if i == 0 else None)
    ax.set_yticks(range(ANCHOR_COUNT))
    ax.set_yticklabels([f"A{i}" for i in range(ANCHOR_COUNT)])
    ax.set_xlabel("time (s)")
    ax.set_title("NLOS / dropout timeline")
    ax.grid(True, axis="x", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "nlos_dropout_timeline.png")
    plt.close(fig)


def write_batch_outputs(batch_dir: Path, rows: list[pd.DataFrame]) -> None:
    """Write batch summary and aggregate comparison figures."""
    if not rows:
        return
    batch = pd.concat(rows, ignore_index=True)
    batch.to_csv(batch_dir / "batch_summary.csv", index=False, encoding="utf-8")
    plot_batch_speed_error(batch_dir, batch)
    plot_batch_measurement_mode(batch_dir, batch)
    plot_batch_method_comparison(batch_dir, batch)
    write_batch_readme(batch_dir, batch)


def plot_batch_speed_error(batch_dir: Path, df: pd.DataFrame) -> None:
    """Plot speed-wise method mean/p95 errors."""
    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    for method in METHODS:
        sub = df[df["method"] == method].groupby("speed_mps", as_index=False)["mean_error_m"].mean()
        ax.plot(sub["speed_mps"], sub["mean_error_m"], marker="o", label=method)
    ax.set_xlabel("speed (m/s)")
    ax.set_ylabel("mean error (m)")
    ax.set_title("speed error bar")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(batch_dir / "speed_error_bar.png")
    plt.close(fig)


def plot_batch_measurement_mode(batch_dir: Path, df: pd.DataFrame) -> None:
    """Plot sync vs polling comparison."""
    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    df = df.copy()
    df["mode_label"] = df.apply(lambda r: "sync" if r["measurement_mode"] == "sync" else f"polling_{int(round(r['poll_interval_s'] * 1000))}ms", axis=1)
    labels = ["sync", "polling_20ms", "polling_50ms", "polling_100ms"]
    for method in METHODS:
        means = []
        for label in labels:
            vals = df[(df["method"] == method) & (df["mode_label"] == label)]["mean_error_m"]
            means.append(float(vals.mean()) if len(vals) else np.nan)
        ax.plot(labels, means, marker="o", label=method)
    ax.set_ylabel("mean error (m)")
    ax.set_title("measurement mode comparison")
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(batch_dir / "measurement_mode_comparison.png")
    plt.close(fig)


def plot_batch_method_comparison(batch_dir: Path, df: pd.DataFrame) -> None:
    """Plot global method comparison."""
    sub = df.groupby("method", as_index=False)["mean_error_m"].mean()
    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.bar(sub["method"], sub["mean_error_m"], color=["#5b8def", "#24a148", "#ff9f1c", "#7c3aed"])
    ax.set_ylabel("mean error (m)")
    ax.set_title("method comparison")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(batch_dir / "method_comparison_bar.png")
    plt.close(fig)


def write_batch_readme(batch_dir: Path, summary: pd.DataFrame) -> None:
    """Write a human-readable batch README."""
    top = summary.sort_values("mean_error_m").head(12)
    table_lines = [
        "| trajectory_type | speed_mps | measurement_mode | poll_interval_s | method | mean_error_m | p95_error_m | valid_frame_rate |",
        "|---|---:|---|---:|---|---:|---:|---:|",
    ]
    for _, r in top.iterrows():
        table_lines.append(
            f"| {r['trajectory_type']} | {r['speed_mps']:.3g} | {r['measurement_mode']} | "
            f"{r['poll_interval_s']:.3g} | {r['method']} | {r['mean_error_m']:.6g} | "
            f"{r['p95_error_m']:.6g} | {r['valid_frame_rate']:.3g} |"
        )
    lines = [
        "# dynamic_cart_sim batch summary",
        "",
        "## 本批实验目的",
        "",
        "本仿真是轻量级动态误差注入仿真，不是完整声场波形仿真。当前目的是指导实车实验设计，尤其是速度、轮询测距、时间延迟、NLOS 假峰和 anchor dropout 对定位误差的影响。",
        "",
        "## 参数设置",
        "",
        "- trajectories: line / rectangle / s_curve",
        "- speeds: 0.1 / 0.3 / 0.5 / 1.0 m/s",
        "- measurement modes: sync / polling_20ms / polling_50ms / polling_100ms",
        "- methods: range-only LS / acoustic EKF / UWB EKF / acoustic+UWB+IMU EKF",
        "",
        "## 主要结果表",
        "",
        "\n".join(table_lines),
        "",
        "## 关键结论",
        "",
        "- polling 测距会在动态运动下引入非同时刻距离误差，速度越高、poll interval 越大越需要关注。",
        "- NLOS 正偏差和 anchor dropout 会降低 LS 可用率，并可能触发 EKF innovation gate。",
        "- acoustic、UWB、IMU 融合结果用于评估真实小车实验中多传感器冗余的收益。",
        "",
        "## 后续全站仪实测设计",
        "",
        "- 后续真实实验需要用全站仪提供 x_true(t), y_true(t) 作为参考真值。",
        "- anchor 坐标应替换为全站仪实测坐标。",
        "- 真实系统中 TOF offset 必须通过已知距离标定得到。",
        "",
        "## 不能过度解释",
        "",
        "- 本仿真不包含完整声场、多径 RIR、麦克风阵列波形处理。",
        "- NLOS、dropout、IMU 是简化统计模型，不能直接等同真实硬件表现。",
    ]
    (batch_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def clone_args(args: argparse.Namespace, **updates: object) -> argparse.Namespace:
    """Clone argparse namespace with overrides."""
    data = vars(args).copy()
    data.update(updates)
    return argparse.Namespace(**data)


def run_batch(args: argparse.Namespace) -> None:
    """Run the predefined dynamic cart batch matrix."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    batch_dir = Path(args.out) / timestamp
    batch_dir.mkdir(parents=True, exist_ok=False)
    summaries: list[pd.DataFrame] = []
    for trajectory in ["line", "rectangle", "s_curve"]:
        for speed in [0.1, 0.3, 0.5, 1.0]:
            cases = [("sync", 0.0), ("polling", 0.02), ("polling", 0.05), ("polling", 0.10)]
            for mode, poll in cases:
                mode_label = "sync" if mode == "sync" else f"polling_{int(round(poll * 1000))}ms"
                case_dir = batch_dir / f"{trajectory}_{str(speed).replace('.', 'p')}_{mode_label}"
                case_args = clone_args(args, mode="single", trajectory=trajectory, speed_mps=speed, measurement_mode=mode, poll_interval_s=poll, out=str(case_dir), overwrite=False)
                print(f"[dynamic_cart_batch] {trajectory} speed={speed} mode={mode_label}", flush=True)
                _df, summary = run_case(case_args)
                summaries.append(summary)
    write_batch_outputs(batch_dir, summaries)
    print(f"dynamic cart batch complete: {batch_dir / 'batch_summary.csv'}")


def build_parser() -> argparse.ArgumentParser:
    """Build command-line parser."""
    parser = argparse.ArgumentParser(description="Dynamic cart geometric localization simulator")
    parser.add_argument("--mode", choices=["single", "batch"], default="single")
    parser.add_argument("--trajectory", choices=["line", "rectangle", "s_curve"], default="rectangle")
    parser.add_argument("--speed-mps", type=float, default=0.5)
    parser.add_argument("--duration-s", type=float, default=10.0)
    parser.add_argument("--output-rate-hz", "--rate-hz", dest="output_rate_hz", type=float, default=10.0)
    parser.add_argument("--acoustic-rate-hz", type=float, default=10.0)
    parser.add_argument("--uwb-rate-hz", type=float, default=20.0)
    parser.add_argument("--anchors", type=parse_anchors, default=parse_anchors("0,0;6,0;6,4;0,4"))
    parser.add_argument("--measurement-mode", choices=["sync", "polling"], default="sync")
    parser.add_argument("--poll-interval-s", type=float, default=0.02)
    parser.add_argument("--acoustic-range-sigma-m", type=float, default=0.01)
    parser.add_argument("--uwb-range-sigma-m", type=float, default=0.08)
    parser.add_argument("--tof-offset-m", type=float, default=0.0)
    parser.add_argument("--tof-offset-samples", type=float, default=None)
    parser.add_argument("--sample-rate", type=float, default=192000.0)
    parser.add_argument("--sound-speed", type=float, default=343.0)
    parser.add_argument("--dropout-prob", type=float, default=0.02)
    parser.add_argument("--dropout-anchor-id", type=int, default=-1)
    parser.add_argument("--dropout-start-s", type=float, default=math.inf)
    parser.add_argument("--dropout-end-s", type=float, default=-math.inf)
    parser.add_argument("--measurement-delay-s", type=float, default=0.05)
    parser.add_argument("--nlos-prob", type=float, default=0.05)
    parser.add_argument("--nlos-bias-min-m", type=float, default=0.10)
    parser.add_argument("--nlos-bias-max-m", type=float, default=0.50)
    parser.add_argument("--imu-speed-sigma-mps", type=float, default=0.03)
    parser.add_argument("--imu-yaw-sigma-deg", type=float, default=2.0)
    parser.add_argument("--range-gate-m", type=float, default=0.5)
    parser.add_argument("--enable-uwb", action="store_true", help="enable optional UWB range sensor and UWB EKF output")
    parser.add_argument("--enable-imu", action="store_true", help="enable optional IMU speed/yaw prior")
    parser.add_argument("--enable-fusion", action="store_true", help="enable optional acoustic/UWB/IMU fusion EKF output")
    parser.add_argument("--random-seed", type=int, default=12345)
    parser.add_argument("--run-id", default="")
    # 动态小车属于轻量误差注入仿真，结果与波形级声场仿真严格分区。
    parser.add_argument("--out", default="results/dynamic_cart_simulation/current/dynamic_cart_sim/single")
    parser.add_argument("--overwrite", action="store_true")
    return parser


def main() -> None:
    """CLI entry point."""
    args = build_parser().parse_args()
    if args.mode == "batch":
        run_batch(args)
    else:
        df, summary = run_case(args)
        print(f"dynamic cart complete: {Path(args.out) / 'results.csv'}")
        print(summary[["method", "mean_error_m", "p95_error_m", "valid_frame_rate"]].to_string(index=False))


if __name__ == "__main__":
    main()
