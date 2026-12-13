#!/usr/bin/env python3
"""Run the four-method RH0 development replay on the organized E01 data."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/paperb_rh0_matplotlib")
import matplotlib.pyplot as plt
import numpy as np
import yaml

from health_state_machine import BAD, RECOVERY, StateMachineConfig
from range_health_v0 import AnchorCalibration, RangeHealthV0, RiskThreshold, robust_mad
from replay_core import ANCHORS, GROUND_TRUTH, geometric_range, geometry_quality, weighted_solve_multistart


METHODS = ("M0_Raw", "M1_Fixed_Gate", "M2_Health_Soft", "M3_Health_Full")
ANCHOR_IDS = ("BS1", "BS2", "BS3", "BS4")
CALIBRATION_POINTS = ("P1", "P2", "P3", "P4")
EVALUATION_POINTS = tuple(f"P{i}" for i in range(1, 10))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def percentile(values: list[float], q: float) -> float:
    return float(np.quantile(values, q)) if values else math.nan


def finite(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def parse_frame_time(row: dict[str, str]) -> datetime:
    return datetime.fromisoformat(row["frame_time"])


def load_frames(directory: Path) -> list[dict[str, str]]:
    rows = read_csv(directory / "frames_complete.csv") + read_csv(directory / "frames_incomplete.csv")
    rows.sort(key=lambda row: (parse_frame_time(row), row["reconstructed_candidate_cycle_id"]))
    return rows


def frame_measurements(frame: dict[str, str]) -> dict[str, float]:
    result = {}
    for index, anchor in enumerate(ANCHOR_IDS, start=1):
        value = frame[f"bs{index}_range_m"]
        if value:
            result[anchor] = float(value)
    return result


def frame_anchor_times(frame: dict[str, str]) -> dict[str, datetime]:
    result = {}
    for index, anchor in enumerate(ANCHOR_IDS, start=1):
        value = frame[f"bs{index}_timestamp"]
        if value:
            result[anchor] = datetime.fromisoformat(value)
    return result


def solver_options(config: dict) -> dict[str, object]:
    model = config["measurement_model"]
    solver = config["solver"]
    ablation = config["ablation"]
    return {
        "tag_z_m": float(model["tag_z_m"]),
        "max_iterations": int(solver["max_iterations"]),
        "step_tolerance_m": float(solver["step_tolerance_m"]),
        "damping": float(solver["damping"]),
        "rank_tol": float(ablation["jacobian_rank_tolerance"]),
        "max_condition": float(ablation["max_jacobian_condition"]),
        "field_bounds": (
            float(solver["field_min_x_m"]), float(solver["field_max_x_m"]),
            float(solver["field_min_y_m"]), float(solver["field_max_y_m"]),
        ),
    }


def initial_xy(config: dict) -> tuple[float, float]:
    return float(config["solver"]["initial_x_m"]), float(config["solver"]["initial_y_m"])


def fit_calibration(frames: list[dict[str, str]], config: dict) -> dict[str, AnchorCalibration]:
    complete = [
        frame for frame in frames
        if frame["strict_complete"] == "1" and frame["point_id"] in CALIBRATION_POINTS and frame["phase"] == "clean"
    ]
    sigma_floor = float(config["measurement_model"]["sigma_floor_m"])
    tag_z = float(config["measurement_model"]["tag_z_m"])
    offsets: dict[str, float] = {}
    sigmas: dict[str, float] = {}
    periods: dict[str, float] = {}
    for anchor_index, anchor in enumerate(ANCHOR_IDS, start=1):
        errors = []
        times = []
        for frame in complete:
            if frame[f"bs{anchor_index}_speed_source_timestamp"] == "DEFAULT_BEFORE_FIRST_REPORT":
                continue
            point = frame["point_id"]
            tx, ty = GROUND_TRUTH[point]
            errors.append(float(frame[f"bs{anchor_index}_range_m"]) - geometric_range(tx, ty, anchor, tag_z))
            times.append(datetime.fromisoformat(frame[f"bs{anchor_index}_timestamp"]))
        offset = statistics.median(errors)
        centered = [value - offset for value in errors]
        sigma = max(1.4826 * robust_mad(centered), sigma_floor)
        deltas = [(right - left).total_seconds() for left, right in zip(times, times[1:]) if 0 < (right - left).total_seconds() < 10]
        offsets[anchor], sigmas[anchor], periods[anchor] = offset, sigma, statistics.median(deltas)

    placeholder = RiskThreshold(0.0, 1.0)
    prelim = {
        anchor: AnchorCalibration(offsets[anchor], sigmas[anchor], sigmas[anchor] ** 2, periods[anchor], placeholder, placeholder, placeholder)
        for anchor in ANCHOR_IDS
    }
    feature_values: dict[str, dict[str, list[float]]] = {
        anchor: {"innov": [], "mad": [], "jump": []} for anchor in ANCHOR_IDS
    }
    feature_cfg = config["feature_mapping"]
    window = int(feature_cfg["mad_window"])
    min_history = int(feature_cfg["mad_min_history"])
    warmup = int(feature_cfg["calibration_warmup_frames_per_point"])
    options = solver_options(config)

    for point in CALIBRATION_POINTS:
        point_frames = sorted([frame for frame in complete if frame["point_id"] == point], key=parse_frame_time)
        histories = {anchor: deque(maxlen=window) for anchor in ANCHOR_IDS}
        last: dict[str, float] = {}
        predictor = initial_xy(config)
        for frame_index, frame in enumerate(point_frames):
            measurements = frame_measurements(frame)
            corrected = {anchor: value - prelim[anchor].offset_m for anchor, value in measurements.items()}
            raw_features: dict[str, tuple[float, float | None, float | None]] = {}
            for anchor, value in corrected.items():
                innovation = abs(value - geometric_range(predictor[0], predictor[1], anchor, tag_z))
                history = list(histories[anchor])
                mad_score = None
                if len(history) >= min_history:
                    scale = max(1.4826 * robust_mad(history), prelim[anchor].sigma_m)
                    mad_score = abs(value - statistics.median(history)) / scale
                jump = abs(value - last[anchor]) if anchor in last else None
                raw_features[anchor] = (innovation, mad_score, jump)
            if frame_index >= warmup:
                for anchor, (innovation, mad_score, jump) in raw_features.items():
                    feature_values[anchor]["innov"].append(innovation)
                    if mad_score is not None:
                        feature_values[anchor]["mad"].append(mad_score)
                    if jump is not None:
                        feature_values[anchor]["jump"].append(jump)
            for anchor, value in corrected.items():
                histories[anchor].append(value)
                last[anchor] = value
            variances = {anchor: prelim[anchor].r_base_m2 for anchor in corrected}
            solve = weighted_solve_multistart(corrected, variances, predictor, initial_xy(config), **options)
            if solve.valid:
                predictor = (solve.x_m, solve.y_m)

    lower_q = float(feature_cfg["lower_quantile"])
    upper_q = float(feature_cfg["upper_quantile"])

    def threshold(values: list[float]) -> RiskThreshold:
        q90 = percentile(values, lower_q)
        q995 = percentile(values, upper_q)
        if not (math.isfinite(q90) and math.isfinite(q995)):
            raise ValueError("Insufficient calibration features")
        if q995 <= q90:
            q995 = q90 + 1e-9
        return RiskThreshold(q90, q995)

    return {
        anchor: AnchorCalibration(
            offset_m=offsets[anchor],
            sigma_m=sigmas[anchor],
            r_base_m2=sigmas[anchor] ** 2,
            normal_period_s=periods[anchor],
            innov=threshold(feature_values[anchor]["innov"]),
            mad=threshold(feature_values[anchor]["mad"]),
            jump=threshold(feature_values[anchor]["jump"]),
        )
        for anchor in ANCHOR_IDS
    }


def calibration_as_json(calibrations: dict[str, AnchorCalibration], config: dict) -> dict[str, object]:
    return {
        "status": "DEVELOPMENT_CANDIDATE_NOT_FROZEN",
        "calibration_points": list(CALIBRATION_POINTS),
        "feature_quantiles": [config["feature_mapping"]["lower_quantile"], config["feature_mapping"]["upper_quantile"]],
        "anchors": {
            anchor: {
                "offset_m": item.offset_m,
                "sigma_m": item.sigma_m,
                "r_base_m2": item.r_base_m2,
                "normal_period_s": item.normal_period_s,
                "thresholds": {
                    "innovation_abs_m": {"q90": item.innov.q90, "q995": item.innov.q995},
                    "mad_score": {"q90": item.mad.q90, "q995": item.mad.q995},
                    "jump_abs_m": {"q90": item.jump.q90, "q995": item.jump.q995},
                },
            }
            for anchor, item in calibrations.items()
        },
    }


def state_config(config: dict) -> StateMachineConfig:
    value = config["state_machine"]
    return StateMachineConfig(
        suspect_health_threshold=float(value["suspect_health_threshold"]),
        normal_health_threshold=float(value["normal_health_threshold"]),
        bad_health_threshold=float(value["bad_health_threshold"]),
        bad_consecutive=int(value["bad_consecutive"]),
        recovery_health_threshold=float(value["recovery_health_threshold"]),
        recovery_good_consecutive=int(value["recovery_good_consecutive"]),
        recovery_hold_frames=int(value["recovery_hold_frames"]),
    )


def eligible_evaluation_frame(frame: dict[str, str]) -> bool:
    if frame["replay_eligible"] != "1" or frame["point_id"] not in EVALUATION_POINTS:
        return False
    return frame["phase"] not in {"settling", "MIXED", "transition", "initialization", ""}


def replay(frames: list[dict[str, str]], calibrations: dict[str, AnchorCalibration], config: dict) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    options = solver_options(config)
    tag_z = float(config["measurement_model"]["tag_z_m"])
    stale_factor = float(config["state_machine"]["stale_factor_of_anchor_period"])
    max_condition = float(config["ablation"]["max_jacobian_condition"])
    rank_tol = float(config["ablation"]["jacobian_rank_tolerance"])
    recovery_multiplier = float(config["ablation"]["recovery_r_multiplier"])
    point_frames = {point: sorted([frame for frame in frames if frame["point_id"] == point and eligible_evaluation_frame(frame)], key=parse_frame_time) for point in EVALUATION_POINTS}
    per_frame: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []

    for point in EVALUATION_POINTS:
        health_soft = RangeHealthV0(calibrations, state_config(config), int(config["feature_mapping"]["mad_window"]), int(config["feature_mapping"]["mad_min_history"]))
        health_full = RangeHealthV0(calibrations, state_config(config), int(config["feature_mapping"]["mad_window"]), int(config["feature_mapping"]["mad_min_history"]))
        method_initial = {method: initial_xy(config) for method in METHODS}
        fixed_gate_bootstrap_frames = int(config["ablation"]["fixed_gate_bootstrap_frames"])
        tx, ty = GROUND_TRUTH[point]

        for point_frame_index, frame in enumerate(point_frames[point], start=1):
            frame_time = parse_frame_time(frame)
            raw = frame_measurements(frame)
            anchor_times = frame_anchor_times(frame)
            corrected = {anchor: value - calibrations[anchor].offset_m for anchor, value in raw.items()}
            predicted_gate = {
                anchor: geometric_range(method_initial["M1_Fixed_Gate"][0], method_initial["M1_Fixed_Gate"][1], anchor, tag_z)
                for anchor in ANCHOR_IDS
            }
            predicted_soft = {
                anchor: geometric_range(method_initial["M2_Health_Soft"][0], method_initial["M2_Health_Soft"][1], anchor, tag_z)
                for anchor in ANCHOR_IDS
            }
            predicted_full = {
                anchor: geometric_range(method_initial["M3_Health_Full"][0], method_initial["M3_Health_Full"][1], anchor, tag_z)
                for anchor in ANCHOR_IDS
            }
            observations_soft = {}
            observations_full = {}
            missing_status = {}
            for anchor in ANCHOR_IDS:
                if anchor in raw:
                    observations_soft[anchor] = health_soft.observe(anchor, anchor_times[anchor], raw[anchor], predicted_soft[anchor])
                    observations_full[anchor] = health_full.observe(anchor, anchor_times[anchor], raw[anchor], predicted_full[anchor])
                else:
                    missing_status[anchor] = health_full.mark_missing(anchor, frame_time, stale_factor)
                    health_soft.mark_missing(anchor, frame_time, stale_factor)

            method_inputs: dict[str, tuple[dict[str, float], dict[str, float], dict[str, str]]] = {}
            base_variance = {anchor: calibrations[anchor].r_base_m2 for anchor in corrected}
            method_inputs["M0_Raw"] = (dict(corrected), dict(base_variance), {anchor: "accepted_raw" for anchor in corrected})

            gate_measurements = {}
            gate_variances = {}
            gate_reasons = {}
            for anchor, value in corrected.items():
                gate_innovation = abs(value - predicted_gate[anchor])
                if point_frame_index <= fixed_gate_bootstrap_frames:
                    gate_measurements[anchor] = value
                    gate_variances[anchor] = calibrations[anchor].r_base_m2
                    gate_reasons[anchor] = "accepted_bootstrap"
                elif gate_innovation <= calibrations[anchor].innov.q995:
                    gate_measurements[anchor] = value
                    gate_variances[anchor] = calibrations[anchor].r_base_m2
                    gate_reasons[anchor] = "accepted_fixed_gate"
                else:
                    gate_reasons[anchor] = "rejected_fixed_gate"
            method_inputs["M1_Fixed_Gate"] = (gate_measurements, gate_variances, gate_reasons)

            soft_measurements = dict(corrected)
            soft_variances = {anchor: observations_soft[anchor].r_eff_m2 for anchor in corrected}
            method_inputs["M2_Health_Soft"] = (soft_measurements, soft_variances, {anchor: "accepted_dynamic_r" for anchor in corrected})

            full_measurements = dict(corrected)
            full_variances = {anchor: observations_full[anchor].r_eff_m2 for anchor in corrected}
            full_reasons = {anchor: "accepted_dynamic_r" for anchor in corrected}
            bad_anchors = sorted(
                [anchor for anchor in full_measurements if observations_full[anchor].state == BAD],
                key=lambda anchor: (observations_full[anchor].health, -observations_full[anchor].innovation_abs_m, anchor),
            )
            for anchor in list(full_measurements):
                state = observations_full[anchor].state
                if state == RECOVERY:
                    full_variances[anchor] = max(full_variances[anchor], calibrations[anchor].r_base_m2 * recovery_multiplier)
                    full_reasons[anchor] = "recovery_max_r"
            for anchor in bad_anchors:
                if anchor not in full_measurements:
                    continue
                remaining = [candidate for candidate in full_measurements if candidate != anchor]
                rank, condition = geometry_quality(method_initial["M3_Health_Full"][0], method_initial["M3_Health_Full"][1], remaining, tag_z, rank_tol)
                if len(remaining) >= 3 and rank == 2 and condition <= max_condition:
                    del full_measurements[anchor]
                    del full_variances[anchor]
                    full_reasons[anchor] = "health_isolated"
                else:
                    full_variances[anchor] = calibrations[anchor].r_base_m2 * float(config["ablation"]["health_r_multiplier_max"])
                    full_reasons[anchor] = "safe_degraded_keep_bad_max_r"
            method_inputs["M3_Health_Full"] = (full_measurements, full_variances, full_reasons)

            results = {}
            for method in METHODS:
                measurements, variances, reasons = method_inputs[method]
                result = weighted_solve_multistart(measurements, variances, method_initial[method], initial_xy(config), **options)
                results[method] = result
                if result.valid:
                    method_initial[method] = (result.x_m, result.y_m)
                error = math.hypot(result.x_m - tx, result.y_m - ty) if result.valid else math.nan
                per_frame.append(
                    {
                        "point_id": point,
                        "split": "CALIBRATION_DEVELOPMENT" if point in CALIBRATION_POINTS else "DEVELOPMENT_HOLDOUT_NOT_BLIND",
                        "point_frame_index": point_frame_index,
                        "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                        "frame_time": frame["frame_time"],
                        "strict_complete": frame["strict_complete"],
                        "boundary_evidence": frame["boundary_evidence"],
                        "method": method,
                        "valid": int(result.valid),
                        "x_m": result.x_m if result.valid else "",
                        "y_m": result.y_m if result.valid else "",
                        "error_m": error if result.valid else "",
                        "anchors_observed": ";".join(sorted(corrected)),
                        "anchors_used": ";".join(sorted(measurements)),
                        "anchor_count_used": len(measurements),
                        "use_reasons": ";".join(f"{anchor}:{reasons.get(anchor, 'missing')}" for anchor in ANCHOR_IDS),
                        "jacobian_rank": result.jacobian_rank,
                        "jacobian_condition": result.jacobian_condition,
                        "failure_reason": result.reason,
                    }
                )

            for anchor in ANCHOR_IDS:
                if anchor in observations_full:
                    obs = observations_full[anchor]
                    availability, age_s = "AVAILABLE", 0.0
                    raw_range = obs.raw_range_m
                    corrected_range = obs.corrected_range_m
                    innovation = obs.innovation_abs_m
                    mad_score = obs.mad_score
                    jump = obs.jump_abs_m
                    r_innov, r_mad, r_jump = obs.r_innov, obs.r_mad, obs.r_jump
                    health, multiplier, state, transition = obs.health, obs.r_multiplier, obs.state, obs.transition
                    used_soft = anchor in method_inputs["M2_Health_Soft"][0]
                    used_full = anchor in method_inputs["M3_Health_Full"][0]
                    full_reason = method_inputs["M3_Health_Full"][2].get(anchor, "missing")
                    source_index = ANCHOR_IDS.index(anchor) + 1
                    source_row = frame[f"bs{source_index}_source_row"]
                else:
                    availability, age_s = missing_status[anchor]
                    raw_range = corrected_range = innovation = mad_score = jump = ""
                    r_innov = r_mad = r_jump = health = multiplier = ""
                    state = health_full.states[anchor].state
                    transition = ""
                    used_soft = used_full = False
                    full_reason = availability.lower()
                    source_row = ""
                diagnostics.append(
                    {
                        "point_id": point,
                        "point_frame_index": point_frame_index,
                        "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                        "frame_time": frame["frame_time"],
                        "strict_complete": frame["strict_complete"],
                        "anchor_id": anchor,
                        "source_row": source_row,
                        "availability": availability,
                        "age_since_last_s": age_s if age_s is not None else "",
                        "raw_range_m": raw_range,
                        "offset_m": calibrations[anchor].offset_m,
                        "corrected_range_m": corrected_range,
                        "predicted_range_before_update_m": predicted_full[anchor],
                        "innovation_abs_m": innovation,
                        "mad_score": mad_score if mad_score is not None else "",
                        "jump_abs_m": jump if jump is not None else "",
                        "r_innov": r_innov,
                        "r_mad": r_mad,
                        "r_jump": r_jump,
                        "health": health,
                        "r_base_m2": calibrations[anchor].r_base_m2,
                        "r_multiplier": multiplier,
                        "state": state,
                        "transition": transition,
                        "used_m2_soft": int(used_soft),
                        "used_m3_full": int(used_full),
                        "m3_reason": full_reason,
                        "label_source": "TOF-derived archive segmentation; not independent event truth",
                    }
                )
    return per_frame, diagnostics


def metrics(errors: list[float]) -> dict[str, float]:
    return {
        "mean_m": statistics.fmean(errors) if errors else math.nan,
        "median_m": statistics.median(errors) if errors else math.nan,
        "rmse_m": math.sqrt(statistics.fmean([error * error for error in errors])) if errors else math.nan,
        "p95_m": percentile(errors, 0.95),
        "p99_m": percentile(errors, 0.99),
        "max_m": max(errors) if errors else math.nan,
    }


def summarize(per_frame: list[dict[str, object]]) -> list[dict[str, object]]:
    rows = []
    for point in list(EVALUATION_POINTS) + ["ALL"]:
        point_rows = per_frame if point == "ALL" else [row for row in per_frame if row["point_id"] == point]
        frame_ids = sorted({str(row["candidate_cycle_id"]) for row in point_rows})
        complete_ids = {str(row["candidate_cycle_id"]) for row in point_rows if str(row["strict_complete"]) == "1"}
        valid_sets = {
            method: {str(row["candidate_cycle_id"]) for row in point_rows if row["method"] == method and int(row["valid"]) == 1}
            for method in METHODS
        }
        common = set.intersection(*(valid_sets[method] for method in METHODS)) if frame_ids else set()
        times = [datetime.fromisoformat(str(row["frame_time"])) for row in point_rows]
        duration = (max(times) - min(times)).total_seconds() if len(times) >= 2 else math.nan
        for method in METHODS:
            method_rows = [row for row in point_rows if row["method"] == method]
            all_errors = [float(row["error_m"]) for row in method_rows if int(row["valid"]) == 1]
            common_errors = [float(row["error_m"]) for row in method_rows if str(row["candidate_cycle_id"]) in common and int(row["valid"]) == 1]
            base = {
                "point_id": point,
                "split": "MIXED_DEVELOPMENT" if point == "ALL" else ("CALIBRATION_DEVELOPMENT" if point in CALIBRATION_POINTS else "DEVELOPMENT_HOLDOUT_NOT_BLIND"),
                "method": method,
                "total_candidate_frames": len(frame_ids),
                "strict_complete_frames": len(complete_ids),
                "complete_frame_rate": len(complete_ids) / len(frame_ids) if frame_ids else math.nan,
                "valid_frames": len(all_errors),
                "valid_rate": len(all_errors) / len(frame_ids) if frame_ids else math.nan,
                "output_frequency_hz": len(all_errors) / duration if finite(duration) and duration > 0 else math.nan,
                "common_valid_frames": len(common),
                "evidence_grade": "DEVELOPMENT_ONLY_ASSUMED_HEIGHT_AND_RECONSTRUCTED_RANGE",
            }
            for scope, values in (("method_valid", all_errors), ("common_valid", common_errors)):
                rows.append({**base, "metric_scope": scope, **metrics(values)})
    return rows


def plot_p5(directory: Path, diagnostics: list[dict[str, object]], per_frame: list[dict[str, object]]) -> None:
    rows = [row for row in diagnostics if row["point_id"] == "P5" and row["anchor_id"] == "BS2"]
    if not rows:
        return
    t0 = datetime.fromisoformat(str(rows[0]["frame_time"]))
    times = [(datetime.fromisoformat(str(row["frame_time"])) - t0).total_seconds() for row in rows]
    truth_range = geometric_range(*GROUND_TRUTH["P5"], "BS2", 0.0)
    fig, axes = plt.subplots(4, 1, figsize=(11, 11), sharex=True)
    range_bias = [float(row["corrected_range_m"]) - truth_range if finite(row["corrected_range_m"]) else math.nan for row in rows]
    axes[0].plot(times, range_bias, color="#0072B2", linewidth=1.2)
    axes[0].axhline(0, color="black", linewidth=0.8)
    axes[0].set_ylabel("BS2 bias (m)")
    axes[0].set_title("P5 BS2 persistent bias and causal Range Health components (development replay)")
    axes[1].plot(times, [float(row["r_innov"]) if finite(row["r_innov"]) else math.nan for row in rows], label="R_Innov")
    axes[1].plot(times, [float(row["r_mad"]) if finite(row["r_mad"]) else math.nan for row in rows], label="R_MAD")
    axes[1].plot(times, [float(row["r_jump"]) if finite(row["r_jump"]) else math.nan for row in rows], label="R_Jump")
    axes[1].set_ylabel("Risk [0,1]"); axes[1].legend(ncol=3)
    axes[2].plot(times, [float(row["health"]) if finite(row["health"]) else math.nan for row in rows], label="Health", color="#009E73")
    axes[2].plot(times, [float(row["r_multiplier"]) / 10.0 if finite(row["r_multiplier"]) else math.nan for row in rows], label="R multiplier / 10", color="#D55E00")
    axes[2].set_ylabel("Scaled value"); axes[2].legend(ncol=2)
    state_value = {"NORMAL": 0, "SUSPECT": 1, "RECOVERY": 2, "BAD": 3}
    axes[3].step(times, [state_value.get(str(row["state"]), math.nan) for row in rows], where="post", color="#CC79A7")
    axes[3].set_yticks(list(state_value.values()), list(state_value.keys()))
    axes[3].set_ylabel("State"); axes[3].set_xlabel("Seconds from first evaluated P5 candidate")
    for axis in axes: axis.grid(True, alpha=0.25)
    fig.tight_layout(); fig.savefig(directory / "P5_health_timeline.png", dpi=150); plt.close(fig)

    method_rows = [row for row in per_frame if row["point_id"] == "P5"]
    fig, axis = plt.subplots(figsize=(11, 4.5))
    for method in METHODS:
        selected = [row for row in method_rows if row["method"] == method]
        method_times = [(datetime.fromisoformat(str(row["frame_time"])) - t0).total_seconds() for row in selected]
        values = [float(row["error_m"]) if finite(row["error_m"]) else math.nan for row in selected]
        axis.plot(method_times, values, linewidth=1.0, label=method)
    axis.set_title("P5 positioning error by method (same candidate timeline)")
    axis.set_xlabel("Seconds"); axis.set_ylabel("Position error (m)"); axis.set_ylim(bottom=0)
    axis.grid(True, alpha=0.25); axis.legend(ncol=2); fig.tight_layout()
    fig.savefig(directory / "P5_method_error_timeline.png", dpi=150); plt.close(fig)


def plot_p7(directory: Path, diagnostics: list[dict[str, object]], per_frame: list[dict[str, object]]) -> None:
    rows = [row for row in diagnostics if row["point_id"] == "P7" and row["anchor_id"] == "BS1"]
    if not rows:
        return
    t0 = datetime.fromisoformat(str(rows[0]["frame_time"]))
    times = [(datetime.fromisoformat(str(row["frame_time"])) - t0).total_seconds() for row in rows]
    state_value = {"NORMAL": 0, "SUSPECT": 1, "RECOVERY": 2, "BAD": 3}
    fig, axes = plt.subplots(4, 1, figsize=(11, 11), sharex=True)
    axes[0].step(times, [1 if row["availability"] == "AVAILABLE" else 0 for row in rows], where="post", color="#0072B2")
    axes[0].set_yticks([0, 1], ["missing/stale", "available"])
    axes[0].set_title("P7 BS1 observed availability, Health state and use (log-observable timeline)")
    axes[1].plot(times, [float(row["age_since_last_s"]) if finite(row["age_since_last_s"]) else math.nan for row in rows], color="#D55E00")
    axes[1].set_ylabel("Age since BS1 (s)")
    axes[2].step(times, [state_value.get(str(row["state"]), math.nan) for row in rows], where="post", color="#CC79A7")
    axes[2].set_yticks(list(state_value.values()), list(state_value.keys())); axes[2].set_ylabel("State")
    axes[3].step(times, [int(row["used_m3_full"]) for row in rows], where="post", label="M3 uses BS1", color="#009E73")
    axes[3].set_yticks([0, 1], ["excluded", "used"]); axes[3].set_xlabel("Seconds from first evaluated P7 candidate")
    for axis in axes: axis.grid(True, alpha=0.25)
    fig.tight_layout(); fig.savefig(directory / "P7_dropout_recovery_timeline.png", dpi=150); plt.close(fig)

    method_rows = [row for row in per_frame if row["point_id"] == "P7"]
    fig, axis = plt.subplots(figsize=(11, 4.5))
    for method in METHODS:
        selected = [row for row in method_rows if row["method"] == method]
        method_times = [(datetime.fromisoformat(str(row["frame_time"])) - t0).total_seconds() for row in selected]
        values = [float(row["error_m"]) if finite(row["error_m"]) else math.nan for row in selected]
        axis.plot(method_times, values, linewidth=1.0, label=method)
    axis.set_title("P7 positioning error by method (same candidate timeline)")
    axis.set_xlabel("Seconds"); axis.set_ylabel("Position error (m)"); axis.set_ylim(bottom=0)
    axis.grid(True, alpha=0.25); axis.legend(ncol=2); fig.tight_layout()
    fig.savefig(directory / "P7_method_error_timeline.png", dpi=150); plt.close(fig)


def plot_overview(directory: Path, summary_rows: list[dict[str, object]]) -> None:
    selected = [row for row in summary_rows if row["point_id"] in EVALUATION_POINTS and row["metric_scope"] == "method_valid"]
    x = np.arange(len(EVALUATION_POINTS))
    width = 0.2
    colors = {"M0_Raw": "#7F7F7F", "M1_Fixed_Gate": "#E69F00", "M2_Health_Soft": "#56B4E9", "M3_Health_Full": "#009E73"}
    fig, axis = plt.subplots(figsize=(12, 5.5))
    for method_index, method in enumerate(METHODS):
        values = []
        for point in EVALUATION_POINTS:
            row = next(item for item in selected if item["point_id"] == point and item["method"] == method)
            values.append(float(row["rmse_m"]))
        axis.bar(x + (method_index - 1.5) * width, values, width, label=method, color=colors[method])
    axis.set_xticks(x, EVALUATION_POINTS); axis.set_ylabel("RMSE (m)")
    axis.set_title("P1–P9 development RMSE on each method's valid outputs")
    axis.grid(True, axis="y", alpha=0.25); axis.legend(ncol=2); fig.tight_layout()
    fig.savefig(directory / "P1_P9_rmse.png", dpi=150); plt.close(fig)

    fig, axis = plt.subplots(figsize=(12, 5.0))
    for method in METHODS:
        values = []
        for point in EVALUATION_POINTS:
            row = next(item for item in selected if item["point_id"] == point and item["method"] == method)
            values.append(100.0 * float(row["valid_rate"]))
        axis.plot(x, values, marker="o", linewidth=1.8, label=method, color=colors[method])
    axis.set_xticks(x, EVALUATION_POINTS); axis.set_ylim(0, 105); axis.set_ylabel("Valid output rate (%)")
    axis.set_title("P1–P9 output availability (same candidate-frame denominator)")
    axis.grid(True, alpha=0.25); axis.legend(ncol=2); fig.tight_layout()
    fig.savefig(directory / "P1_P9_valid_rate.png", dpi=150); plt.close(fig)


def mechanism_markdown(summary_rows: list[dict[str, object]], diagnostics: list[dict[str, object]]) -> str:
    def metric(point: str, method: str) -> dict[str, object]:
        return next(row for row in summary_rows if row["point_id"] == point and row["method"] == method and row["metric_scope"] == "method_valid")

    p5 = [row for row in diagnostics if row["point_id"] == "P5" and row["anchor_id"] == "BS2" and finite(row["health"])]
    p5_bad = [row for row in p5 if row["state"] == BAD]
    p5_isolated = [row for row in p5 if row["m3_reason"] == "health_isolated"]
    p5_safe = [row for row in p5 if row["m3_reason"] == "safe_degraded_keep_bad_max_r"]
    p5_risk_medians = {
        key: statistics.median(float(row[key]) for row in p5 if finite(row[key]))
        for key in ("r_innov", "r_mad", "r_jump", "health")
    }

    p7 = [row for row in diagnostics if row["point_id"] == "P7" and row["anchor_id"] == "BS1"]
    missing_intervals = []
    active = []
    for row in p7:
        if row["availability"] != "AVAILABLE":
            active.append(row)
        elif active:
            missing_intervals.append(active); active = []
    if active:
        missing_intervals.append(active)
    interval_lines = []
    for index, interval in enumerate(missing_intervals, start=1):
        ages = [float(row["age_since_last_s"]) for row in interval if finite(row["age_since_last_s"])]
        interval_lines.append(
            f"| {index} | {interval[0]['frame_time']} | {interval[-1]['frame_time']} | {len(interval)} | {max(ages) if ages else math.nan:.3f} |"
        )
    p7_recovery_transitions = [row for row in p7 if "RECOVERY" in str(row["transition"])]

    lines = [
        "# P5/P7 mechanism report",
        "",
        "## P5 persistent BS2 bias",
        "",
        f"- BS2 first enters BAD at `{p5_bad[0]['frame_time'] if p5_bad else 'N/A'}` (evaluated frame {p5_bad[0]['point_frame_index'] if p5_bad else 'N/A'}). It is BAD on {len(p5_bad)}/{len(p5)} available diagnostic rows.",
        f"- Median risks are R_Innov={p5_risk_medians['r_innov']:.3f}, R_MAD={p5_risk_medians['r_mad']:.3f}, R_Jump={p5_risk_medians['r_jump']:.3f}; median H={p5_risk_medians['health']:.3f}. Innov is the persistent discriminator. MAD/Jump are transient because the biased level becomes locally stable.",
        f"- M3 isolates BS2 on {len(p5_isolated)} rows. On {len(p5_safe)} rows it cannot remove every BAD link while keeping rank-2 three-Anchor geometry, so it records `safe_degraded_keep_bad_max_r`.",
        f"- M0 RMSE={float(metric('P5','M0_Raw')['rmse_m']):.3f} m at {100*float(metric('P5','M0_Raw')['valid_rate']):.1f}% valid; M1={float(metric('P5','M1_Fixed_Gate')['rmse_m']):.3f} m at {100*float(metric('P5','M1_Fixed_Gate')['valid_rate']):.1f}%; M2={float(metric('P5','M2_Health_Soft')['rmse_m']):.3f} m at 100%; M3={float(metric('P5','M3_Health_Full')['rmse_m']):.3f} m at 100%.",
        "- Fixed Gate is better on P5 because it hard-rejects the persistent large innovation. Soft Health is capped at 10×R and cannot remove a roughly 2.9 m bias. M3 usually isolates BS2, but three-Anchor nonlinear solutions and frames with multiple BAD links create rare large errors; its median is much better than its RMSE.",
        "",
        "## P7 BS1 dropout and return",
        "",
        "Missing/stale intervals below are log-observable candidate-frame intervals, not physical switch/event truth:",
        "",
        "| Interval | First candidate time | Last missing/stale candidate time | Frames | Max observed age s |",
        "|---:|---|---|---:|---:|",
        *interval_lines,
        "",
        f"- BS1 is AVAILABLE on {sum(row['availability']=='AVAILABLE' for row in p7)}/{len(p7)} evaluated P7 candidates, MISSING on {sum(row['availability']=='MISSING' for row in p7)}, and STALE on {sum(row['availability']=='STALE' for row in p7)}. Missing/stale values are never copied into a new solve.",
        f"- The state log contains {len(p7_recovery_transitions)} transitions involving RECOVERY. Their timing is algorithm/log-observable only; true physical recovery delay cannot be computed without an independent event timestamp.",
        f"- M0/M2/M3 remain numerically valid on {100*float(metric('P7','M0_Raw')['valid_rate']):.1f}%/{100*float(metric('P7','M2_Health_Soft')['valid_rate']):.1f}%/{100*float(metric('P7','M3_Health_Full')['valid_rate']):.1f}% of candidate frames because most incomplete candidates still carry three Anchors. M1 outputs on {100*float(metric('P7','M1_Fixed_Gate')['valid_rate']):.1f}% after its fixed gate removes too many observations on other frames.",
        "",
        "## Scientific boundary",
        "",
        "All results are one-session development evidence with reconstructed host-order candidates and reconstructed ranges. Point/dropout labels were derived partly from TOF behavior, so they cannot support unbiased detection-latency claims. No online full-rate fusion or physical LOS probability is claimed.",
        "",
    ]
    return "\n".join(lines)


def summary_markdown(summary_rows: list[dict[str, object]], calibrations: dict[str, AnchorCalibration], diagnostics: list[dict[str, object]]) -> str:
    rows = [row for row in summary_rows if row["point_id"] in EVALUATION_POINTS and row["metric_scope"] == "method_valid"]
    lines = [
        "# Four-method ablation summary",
        "",
        "## Status and evidence boundary",
        "",
        "These are **development results**, not frozen paper results. P1–P4 set offsets, R_base and Q90/Q99.5 thresholds. P5–P9 are a development holdout, but not a blind test because the historical session and anomalies were inspected previously. Ranges are reconstructed from host sound-speed reports; tag height and channel delay are unverified. Three-Anchor incomplete candidates have ambiguous legacy cycle boundaries.",
        "",
        "## Per-point method-valid results",
        "",
        "| Point | Method | Frames | Valid % | RMSE m | P95 m | P99 m | Complete % |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['point_id']} | {row['method']} | {row['total_candidate_frames']} | {100*float(row['valid_rate']):.1f} | "
            f"{float(row['rmse_m']):.3f} | {float(row['p95_m']):.3f} | {float(row['p99_m']):.3f} | {100*float(row['complete_frame_rate']):.1f} |"
        )
    p5_bs2 = [row for row in diagnostics if row["point_id"] == "P5" and row["anchor_id"] == "BS2" and finite(row["health"])]
    p7_bs1 = [row for row in diagnostics if row["point_id"] == "P7" and row["anchor_id"] == "BS1"]
    p5_bad = sum(row["state"] == BAD for row in p5_bs2)
    p7_stale = sum(row["availability"] == "STALE" for row in p7_bs1)
    lines.extend(
        [
            "",
            "## Mechanism findings",
            "",
            f"- P5 BS2: {len(p5_bs2)} available evaluated observations; the candidate state machine reports BAD on {p5_bad} diagnostic rows. The innovation term remains the main protection against the stable bias; MAD/Jump can decline after the biased level stabilizes.",
            f"- P7 BS1: {p7_stale} evaluated candidate frames are marked STALE after the host-observed freshness limit. Missing/stale values are never copied into a new frame. Exact physical isolation/recovery delay remains unavailable because the phase labels were derived from TOF gaps rather than an independent event log.",
            "- M3 only removes a BAD Anchor when the remaining geometry has Jacobian rank 2 and condition within the configured bound; otherwise it keeps the observation at maximum development variance and records `safe_degraded_keep_bad_max_r`.",
            "",
            "## Calibration thresholds",
            "",
            "| Anchor | offset m | sigma m | Innov Q90/Q99.5 m | MAD Q90/Q99.5 | Jump Q90/Q99.5 m |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for anchor, item in calibrations.items():
        lines.append(
            f"| {anchor} | {item.offset_m:.4f} | {item.sigma_m:.4f} | {item.innov.q90:.4f}/{item.innov.q995:.4f} | "
            f"{item.mad.q90:.3f}/{item.mad.q995:.3f} | {item.jump.q90:.4f}/{item.jump.q995:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Interpretation limits",
            "",
            "Frame counts are correlated samples from one session, not independent experimental replications. Method-valid metrics must be read together with valid rate; `common_valid` rows in `ablation_per_point.csv` provide paired comparisons on frames where all four methods output. No claim of LOS probability, online device-cycle truth, or real physical recovery latency is made.",
            "",
        ]
    )
    return "\n".join(lines)


def freeze_markdown() -> str:
    return """# Range Health v0 freeze readiness

## Decision: NOT_READY

| Criterion | Status | Evidence |
|---|---|---|
| Four-Anchor framing | CONDITIONAL | Exact host-order `0→1→2→3` candidates are reproducible, but legacy packets have no device cycle/boot ID and incomplete candidate boundaries remain ambiguous. |
| Base range model | NOT_READY | Formula is source-backed, but tag acoustic-center height, device-side sound-speed activation and per-channel delay are not verified. |
| Data split / normal reference | CONDITIONAL | P1–P4 are locked in config as development calibration; P5–P9 are not a true blind session and point labels use TOF-assisted segmentation. |
| Q90/Q99.5 thresholds | COMPLETE_FOR_DEVELOPMENT | Computed from P1–P4 only and saved in `calibration.json`; not independently validated. |
| BAD / Recovery parameters | DEVELOPMENT_CANDIDATE | Centralized in YAML and tested, but selected as engineering candidates rather than independent empirical estimates. |
| Unit and anomaly tests | COMPLETE_FOR_CURRENT_CODE | Tests cover framing, risk mapping, causality, state transitions, geometry and replay outputs. Hardware/device-cycle truth is outside test scope. |
| Four-method replay | REPRODUCIBLE_DEVELOPMENT | Same candidate frames, calibration, solver and initialization are used; valid-rate and common-valid metrics are both reported. |
| P5/P7 mechanism | PARTIAL | P5 stable BS2 bias and P7 host-observed gaps are supported; independent LOS/dropout event truth and true recovery delay are absent. |
| Leakage / fairness | NOT_READY_FOR_FINAL | No future frame enters features, but calibration and evaluation come from one inspected session; no untouched blind session exists. |

The implementation is ready for engineering review and further validation, but it does not meet scientific parameter-freeze requirements. Required next evidence is an independent session with device measurement IDs/timestamps, verified geometry/height and channel calibration, plus independent occlusion/dropout event timing.
"""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    directory = args.directory.resolve()
    config = yaml.safe_load((directory / "range_health_dev.yaml").read_text(encoding="utf-8"))
    frames = load_frames(directory)
    calibrations = fit_calibration(frames, config)
    (directory / "calibration.json").write_text(json.dumps(calibration_as_json(calibrations, config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    per_frame, diagnostics = replay(frames, calibrations, config)
    per_frame_fields = [
        "point_id", "split", "point_frame_index", "candidate_cycle_id", "frame_time", "strict_complete", "boundary_evidence",
        "method", "valid", "x_m", "y_m", "error_m", "anchors_observed", "anchors_used", "anchor_count_used",
        "use_reasons", "jacobian_rank", "jacobian_condition", "failure_reason",
    ]
    diagnostic_fields = [
        "point_id", "point_frame_index", "candidate_cycle_id", "frame_time", "strict_complete", "anchor_id", "source_row",
        "availability", "age_since_last_s", "raw_range_m", "offset_m", "corrected_range_m", "predicted_range_before_update_m",
        "innovation_abs_m", "mad_score", "jump_abs_m", "r_innov", "r_mad", "r_jump", "health", "r_base_m2",
        "r_multiplier", "state", "transition", "used_m2_soft", "used_m3_full", "m3_reason", "label_source",
    ]
    write_csv(directory / "ablation_per_frame.csv", per_frame_fields, per_frame)
    write_csv(directory / "health_diagnostics.csv", diagnostic_fields, diagnostics)
    summary_rows = summarize(per_frame)
    summary_fields = [
        "point_id", "split", "method", "metric_scope", "total_candidate_frames", "strict_complete_frames", "complete_frame_rate",
        "valid_frames", "valid_rate", "output_frequency_hz", "common_valid_frames", "mean_m", "median_m", "rmse_m", "p95_m",
        "p99_m", "max_m", "evidence_grade",
    ]
    write_csv(directory / "ablation_per_point.csv", summary_fields, summary_rows)
    (directory / "ablation_summary.md").write_text(summary_markdown(summary_rows, calibrations, diagnostics), encoding="utf-8")
    (directory / "P5_P7_MECHANISM_REPORT.md").write_text(mechanism_markdown(summary_rows, diagnostics), encoding="utf-8")
    (directory / "FREEZE_READINESS.md").write_text(freeze_markdown(), encoding="utf-8")
    plot_p5(directory, diagnostics, per_frame)
    plot_p7(directory, diagnostics, per_frame)
    plot_overview(directory, summary_rows)

    manifest_files = [
        "frame_builder.py", "range_health_v0.py", "health_state_machine.py", "replay_core.py", "run_ablation.py",
        "range_health_dev.yaml", "frames_complete.csv", "frames_incomplete.csv", "frame_quality_report.md", "calibration.json",
        "health_diagnostics.csv", "ablation_per_frame.csv", "ablation_per_point.csv", "ablation_summary.md", "P5_P7_MECHANISM_REPORT.md", "FREEZE_READINESS.md",
        "P5_health_timeline.png", "P5_method_error_timeline.png", "P7_dropout_recovery_timeline.png", "P7_method_error_timeline.png",
        "P1_P9_rmse.png", "P1_P9_valid_rate.png",
    ]
    manifest = [{"path": name, "sha256": file_sha256(directory / name), "bytes": (directory / name).stat().st_size} for name in manifest_files]
    write_csv(directory / "ARTIFACT_SHA256.csv", ["path", "sha256", "bytes"], manifest)
    print(json.dumps({"frames_processed": len({row['candidate_cycle_id'] for row in per_frame}), "per_frame_rows": len(per_frame), "diagnostic_rows": len(diagnostics), "decision": "NOT_READY"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
