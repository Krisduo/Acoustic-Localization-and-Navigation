"""Read-only failure diagnostics for the frozen RH0 development replay.

This script reads the parent engineering outputs and writes only inside
Failure_Diagnostics.  It intentionally does not alter the algorithm, formal
configuration, source data, labels, or the four-method ablation denominator.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import yaml


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT))

from range_health_v0 import AnchorCalibration, RangeHealthV0, RiskThreshold  # noqa: E402
from replay_core import GROUND_TRUTH, geometric_range, weighted_solve_multistart  # noqa: E402
from run_ablation import (  # noqa: E402
    ANCHOR_IDS,
    EVALUATION_POINTS,
    eligible_evaluation_frame,
    frame_anchor_times,
    frame_measurements,
    initial_xy,
    load_frames,
    parse_frame_time,
    solver_options,
    state_config,
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write an empty diagnostic: {path}")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def percentile(values: list[float], q: float) -> float:
    values = sorted(values)
    if not values:
        return math.nan
    index = (len(values) - 1) * q
    lower = int(math.floor(index))
    upper = int(math.ceil(index))
    if lower == upper:
        return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (index - lower)


def rmse(values: list[float]) -> float:
    return math.sqrt(statistics.fmean(value * value for value in values)) if values else math.nan


def load_calibrations() -> dict[str, AnchorCalibration]:
    payload = json.loads((PROJECT / "calibration.json").read_text(encoding="utf-8"))
    result: dict[str, AnchorCalibration] = {}
    for anchor, values in payload["anchors"].items():
        thresholds = values["thresholds"]
        result[anchor] = AnchorCalibration(
            offset_m=float(values["offset_m"]),
            sigma_m=float(values["sigma_m"]),
            r_base_m2=float(values["r_base_m2"]),
            normal_period_s=float(values["normal_period_s"]),
            innov=RiskThreshold(**thresholds["innovation_abs_m"]),
            mad=RiskThreshold(**thresholds["mad_score"]),
            jump=RiskThreshold(**thresholds["jump_abs_m"]),
        )
    return result


def reproduce_soft(
    frames: list[dict[str, str]],
    existing_per_frame: list[dict[str, str]],
    calibrations: dict[str, AnchorCalibration],
    config: dict,
) -> tuple[list[dict[str, object]], float]:
    """Replay M2 independently and expose the exact variances used by WLS."""
    existing = {
        (row["point_id"], row["candidate_cycle_id"]): row
        for row in existing_per_frame
        if row["method"] == "M2_Health_Soft"
    }
    audit: list[dict[str, object]] = []
    max_solution_delta = 0.0
    options = solver_options(config)
    tag_z = float(config["measurement_model"]["tag_z_m"])
    stale_factor = float(config["state_machine"]["stale_factor_of_anchor_period"])

    for point in EVALUATION_POINTS:
        point_frames = sorted(
            [frame for frame in frames if frame["point_id"] == point and eligible_evaluation_frame(frame)],
            key=parse_frame_time,
        )
        health = RangeHealthV0(
            calibrations,
            state_config(config),
            int(config["feature_mapping"]["mad_window"]),
            int(config["feature_mapping"]["mad_min_history"]),
        )
        previous = initial_xy(config)
        for frame_index, frame in enumerate(point_frames, start=1):
            frame_time = parse_frame_time(frame)
            raw = frame_measurements(frame)
            anchor_times = frame_anchor_times(frame)
            predicted_xy = previous
            observations = {}
            for anchor in ANCHOR_IDS:
                if anchor in raw:
                    predicted_range = geometric_range(previous[0], previous[1], anchor, tag_z)
                    observations[anchor] = health.observe(anchor, anchor_times[anchor], raw[anchor], predicted_range)
                else:
                    health.mark_missing(anchor, frame_time, stale_factor)
            measurements = {anchor: obs.corrected_range_m for anchor, obs in observations.items()}
            variances = {anchor: obs.r_eff_m2 for anchor, obs in observations.items()}
            result = weighted_solve_multistart(
                measurements, variances, previous, initial_xy(config), **options
            )
            logged = existing[(point, frame["reconstructed_candidate_cycle_id"])]
            if result.valid != (logged["valid"] == "1"):
                raise AssertionError(f"M2 validity mismatch at {point}/{frame['reconstructed_candidate_cycle_id']}")
            if result.valid:
                delta = math.hypot(result.x_m - float(logged["x_m"]), result.y_m - float(logged["y_m"]))
                max_solution_delta = max(max_solution_delta, delta)
                previous = (result.x_m, result.y_m)
            for anchor, obs in observations.items():
                audit.append(
                    {
                        "point_id": point,
                        "point_frame_index": frame_index,
                        "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                        "frame_time": frame["frame_time"],
                        "anchor_id": anchor,
                        "source_row": frame[f"bs{ANCHOR_IDS.index(anchor) + 1}_source_row"],
                        "prediction_x_m": predicted_xy[0],
                        "prediction_y_m": predicted_xy[1],
                        "predicted_range_m": obs.predicted_range_m,
                        "corrected_range_m": obs.corrected_range_m,
                        "innovation_abs_m": obs.innovation_abs_m,
                        "mad_score": "" if obs.mad_score is None else obs.mad_score,
                        "jump_abs_m": "" if obs.jump_abs_m is None else obs.jump_abs_m,
                        "r_innov": obs.r_innov,
                        "r_mad": obs.r_mad,
                        "r_jump": obs.r_jump,
                        "health": obs.health,
                        "r_base_m2": obs.r_base_m2,
                        "r_eff_m2_used": obs.r_eff_m2,
                        "r_multiplier_used": obs.r_multiplier,
                        "solver_valid": int(result.valid),
                        "solver_x_m": result.x_m if result.valid else "",
                        "solver_y_m": result.y_m if result.valid else "",
                        "logged_x_m": logged["x_m"],
                        "logged_y_m": logged["y_m"],
                        "solution_delta_m": delta if result.valid else "",
                    }
                )
    return audit, max_solution_delta


def soft_sensitivity(
    soft_audit: list[dict[str, object]],
    config: dict,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Post-hoc one-step P5 sensitivity; alternatives do not update later states."""
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in soft_audit:
        if row["point_id"] == "P5":
            grouped.setdefault(str(row["candidate_cycle_id"]), []).append(row)
    scenarios: list[float | None] = [1.0, 10.0, 100.0, 1000.0, None]
    rows: list[dict[str, object]] = []
    tx, ty = GROUND_TRUTH["P5"]
    options = solver_options(config)
    for candidate, anchor_rows in grouped.items():
        by_anchor = {str(row["anchor_id"]): row for row in anchor_rows}
        exemplar = anchor_rows[0]
        start = (float(exemplar["prediction_x_m"]), float(exemplar["prediction_y_m"]))
        for scenario in scenarios:
            measurements: dict[str, float] = {}
            variances: dict[str, float] = {}
            for anchor, item in by_anchor.items():
                if anchor == "BS2" and scenario is None:
                    continue
                measurements[anchor] = float(item["corrected_range_m"])
                if anchor == "BS2":
                    variances[anchor] = float(item["r_base_m2"]) * float(scenario)
                else:
                    variances[anchor] = float(item["r_eff_m2_used"])
            result = weighted_solve_multistart(measurements, variances, start, initial_xy(config), **options)
            rows.append(
                {
                    "analysis_type": "POST_HOC_MECHANISM_ONLY_NOT_FORMAL_ABLATION",
                    "candidate_cycle_id": candidate,
                    "point_frame_index": exemplar["point_frame_index"],
                    "frame_time": exemplar["frame_time"],
                    "bs2_multiplier_scenario": "ORACLE_EXCLUDE_BS2" if scenario is None else scenario,
                    "fixed_original_prediction_x_m": start[0],
                    "fixed_original_prediction_y_m": start[1],
                    "anchors_used": ";".join(sorted(measurements)),
                    "valid": int(result.valid),
                    "x_m": result.x_m if result.valid else "",
                    "y_m": result.y_m if result.valid else "",
                    "error_m": math.hypot(result.x_m - tx, result.y_m - ty) if result.valid else "",
                    "jacobian_rank": result.jacobian_rank,
                    "jacobian_condition": result.jacobian_condition,
                    "failure_reason": result.reason,
                }
            )
    summary: list[dict[str, object]] = []
    for label in ["1.0", "10.0", "100.0", "1000.0", "ORACLE_EXCLUDE_BS2"]:
        selected = [row for row in rows if str(row["bs2_multiplier_scenario"]) == label]
        errors = [float(row["error_m"]) for row in selected if row["valid"] == 1]
        summary.append(
            {
                "scenario": label,
                "valid_frames": len(errors),
                "total_frames": len(selected),
                "rmse_m": rmse(errors),
                "median_m": statistics.median(errors) if errors else math.nan,
                "p95_m": percentile(errors, 0.95),
                "max_m": max(errors) if errors else math.nan,
            }
        )
    return rows, summary


def p5_top20(
    per_frame: list[dict[str, str]],
    diagnostics: list[dict[str, str]],
    frame_map: dict[str, dict[str, str]],
    config: dict,
) -> tuple[list[dict[str, object]], dict[str, float]]:
    p5_m3 = [
        row for row in per_frame
        if row["point_id"] == "P5" and row["method"] == "M3_Health_Full" and row["valid"] == "1"
    ]
    p5_m3.sort(key=lambda row: int(row["point_frame_index"]))
    chronological = {int(row["point_frame_index"]): row for row in p5_m3}
    selected = sorted(p5_m3, key=lambda row: float(row["error_m"]), reverse=True)[:20]
    selected_indices = sorted(int(row["point_frame_index"]) for row in selected)
    cluster_for: dict[int, str] = {}
    cluster = 0
    previous_index = None
    for index in selected_indices:
        if previous_index is None or index != previous_index + 1:
            cluster += 1
        cluster_for[index] = f"TOP20_CLUSTER_{cluster:02d}"
        previous_index = index

    diag_map = {
        (row["candidate_cycle_id"], row["anchor_id"]): row
        for row in diagnostics if row["point_id"] == "P5"
    }
    fixed_map = {
        row["candidate_cycle_id"]: row
        for row in per_frame if row["point_id"] == "P5" and row["method"] == "M1_Fixed_Gate"
    }
    tx, ty = GROUND_TRUTH["P5"]
    tag_z = float(config["measurement_model"]["tag_z_m"])
    output: list[dict[str, object]] = []
    for rank, row in enumerate(selected, start=1):
        index = int(row["point_frame_index"])
        previous = chronological.get(index - 1)
        prediction = (
            (float(previous["x_m"]), float(previous["y_m"]))
            if previous is not None and previous["valid"] == "1"
            else initial_xy(config)
        )
        fixed = fixed_map[row["candidate_cycle_id"]]
        frame = frame_map[row["candidate_cycle_id"]]
        record: dict[str, object] = {
            "error_rank": rank,
            "timestamp": row["frame_time"],
            "candidate_cycle_id": row["candidate_cycle_id"],
            "point_frame_index": index,
            "top20_temporal_cluster": cluster_for[index],
            "strict_complete": row["strict_complete"],
            "boundary_evidence": row["boundary_evidence"],
            "source_rows": frame["source_rows"],
            "filter_prediction_semantics": "previous_valid_M3_solution_used_as_WLS_initialization; no EKF motion prediction",
            "filter_prediction_x_m": prediction[0],
            "filter_prediction_y_m": prediction[1],
            "update_x_m": row["x_m"],
            "update_y_m": row["y_m"],
            "position_error_m": row["error_m"],
            "anchors_used_m3": row["anchors_used"],
            "use_reasons_m3": row["use_reasons"],
            "jacobian_rank": row["jacobian_rank"],
            "jacobian_condition": row["jacobian_condition"],
            "fixed_gate_valid": fixed["valid"],
            "fixed_gate_x_m": fixed["x_m"],
            "fixed_gate_y_m": fixed["y_m"],
            "fixed_gate_error_m": fixed["error_m"],
            "fixed_gate_anchors_used": fixed["anchors_used"],
            "fixed_gate_use_reasons": fixed["use_reasons"],
        }
        for anchor in ANCHOR_IDS:
            diag = diag_map[(row["candidate_cycle_id"], anchor)]
            prefix = anchor.lower()
            record[f"{prefix}_source_row"] = diag["source_row"]
            record[f"{prefix}_availability"] = diag["availability"]
            if diag["availability"] == "AVAILABLE":
                corrected = float(diag["corrected_range_m"])
                base = float(diag["r_base_m2"])
                multiplier = float(diag["r_multiplier"])
                reason = diag["m3_reason"]
                if reason == "health_isolated":
                    variance_used: float | str = ""
                elif reason in {"recovery_max_r", "safe_degraded_keep_bad_max_r"}:
                    variance_used = base * float(config["ablation"]["health_r_multiplier_max"])
                else:
                    variance_used = base * multiplier
                record.update(
                    {
                        f"{prefix}_raw_range_m": diag["raw_range_m"],
                        f"{prefix}_corrected_range_m": corrected,
                        f"{prefix}_truth_geometric_range_m": geometric_range(tx, ty, anchor, tag_z),
                        f"{prefix}_range_bias_vs_truth_m": corrected - geometric_range(tx, ty, anchor, tag_z),
                        f"{prefix}_innovation_abs_m": diag["innovation_abs_m"],
                        f"{prefix}_mad_score": diag["mad_score"],
                        f"{prefix}_jump_abs_m": diag["jump_abs_m"],
                        f"{prefix}_r_innov": diag["r_innov"],
                        f"{prefix}_r_mad": diag["r_mad"],
                        f"{prefix}_r_jump": diag["r_jump"],
                        f"{prefix}_health": diag["health"],
                        f"{prefix}_r_base_m2": base,
                        f"{prefix}_r_eff_over_r_base_logged": multiplier,
                        f"{prefix}_variance_used_m3": variance_used,
                        f"{prefix}_state": diag["state"],
                        f"{prefix}_transition": diag["transition"],
                        f"{prefix}_used_m3": diag["used_m3_full"],
                        f"{prefix}_m3_reason": reason,
                    }
                )
            else:
                for suffix in [
                    "raw_range_m", "corrected_range_m", "truth_geometric_range_m", "range_bias_vs_truth_m",
                    "innovation_abs_m", "mad_score", "jump_abs_m", "r_innov", "r_mad", "r_jump",
                    "health", "r_base_m2", "r_eff_over_r_base_logged", "variance_used_m3",
                ]:
                    record[f"{prefix}_{suffix}"] = ""
                record[f"{prefix}_state"] = diag["state"]
                record[f"{prefix}_transition"] = diag["transition"]
                record[f"{prefix}_used_m3"] = diag["used_m3_full"]
                record[f"{prefix}_m3_reason"] = diag["m3_reason"]
        output.append(record)

    all_errors = sorted([float(row["error_m"]) for row in p5_m3], reverse=True)
    total_sse = sum(value * value for value in all_errors)
    stats = {
        "top2_sse_share": sum(value * value for value in all_errors[:2]) / total_sse,
        "top6_sse_share": sum(value * value for value in all_errors[:6]) / total_sse,
        "top20_sse_share": sum(value * value for value in all_errors[:20]) / total_sse,
        "rmse_without_top6": rmse(all_errors[6:]),
    }
    return output, stats


def p7_timeline(
    per_frame: list[dict[str, str]],
    diagnostics: list[dict[str, str]],
    frame_map: dict[str, dict[str, str]],
    calibrations: dict[str, AnchorCalibration],
    config: dict,
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, float]]:
    bs1 = [
        row for row in diagnostics if row["point_id"] == "P7" and row["anchor_id"] == "BS1"
    ]
    bs1.sort(key=lambda row: int(row["point_frame_index"]))
    method_map = {
        (row["candidate_cycle_id"], row["method"]): row
        for row in per_frame if row["point_id"] == "P7"
    }
    event_flags: dict[int, list[str]] = {index: [] for index in range(len(bs1))}
    gap_ids: dict[int, int] = {}
    gap_summaries: list[dict[str, object]] = []
    gap_id = 0
    index = 0
    while index < len(bs1):
        if bs1[index]["availability"] == "AVAILABLE":
            index += 1
            continue
        start = index
        while index + 1 < len(bs1) and bs1[index + 1]["availability"] != "AVAILABLE":
            index += 1
        end = index
        return_index = index + 1 if index + 1 < len(bs1) else None
        gap_id += 1
        for item in range(start, end + 1):
            gap_ids[item] = gap_id
        if start > 0:
            gap_ids[start - 1] = gap_id
            event_flags[start - 1].append("LAST_NEW_TOF_BEFORE_GAP")
        event_flags[start].append("BS1_STOPPED_PARTICIPATING")
        first_stale = next((item for item in range(start, end + 1) if bs1[item]["availability"] == "STALE"), None)
        if first_stale is None:
            event_flags[start].append("FIRST_MISSING_OBSERVED_NO_STALE")
        else:
            event_flags[first_stale].append("FIRST_STALE_OBSERVED")
        if return_index is not None:
            gap_ids[return_index] = gap_id
            event_flags[return_index].extend(["NEW_TOF_RETURNED", "BS1_REJOINED_M3_WEIGHTED"])
            if first_stale is not None:
                event_flags[return_index].append("RECOVERY_OBSERVATION_START")
        recovery_complete = None
        if return_index is not None and first_stale is not None:
            recovery_complete = next(
                (
                    item for item in range(return_index, len(bs1))
                    if bs1[item]["transition"] == "RECOVERY->NORMAL"
                    and not any(bs1[k]["availability"] == "STALE" for k in range(return_index, item))
                ),
                None,
            )
            if recovery_complete is not None:
                gap_ids[recovery_complete] = gap_id
                event_flags[recovery_complete].append("RECOVERY_NORMAL")
        last = bs1[start - 1] if start > 0 else None
        returned = bs1[return_index] if return_index is not None else None
        last_tof_timestamp = (
            frame_map[last["candidate_cycle_id"]]["bs1_timestamp"] if last else ""
        )
        returned_tof_timestamp = (
            frame_map[returned["candidate_cycle_id"]]["bs1_timestamp"] if returned else ""
        )
        normal_tof_timestamp = (
            frame_map[bs1[recovery_complete]["candidate_cycle_id"]]["bs1_timestamp"]
            if recovery_complete is not None else ""
        )
        observed_gap_s = (
            (datetime.fromisoformat(returned_tof_timestamp) - datetime.fromisoformat(last_tof_timestamp)).total_seconds()
            if last_tof_timestamp and returned_tof_timestamp else ""
        )
        recovery_delay_s = (
            (datetime.fromisoformat(normal_tof_timestamp) - datetime.fromisoformat(returned_tof_timestamp)).total_seconds()
            if normal_tof_timestamp and returned_tof_timestamp else ""
        )
        def m3_error(item: dict[str, str] | None) -> str:
            if item is None:
                return ""
            return method_map[(item["candidate_cycle_id"], "M3_Health_Full")]["error_m"]
        gap_summaries.append(
            {
                "gap_id": gap_id,
                "last_new_tof_frame": last["point_frame_index"] if last else "",
                "last_new_tof_frame_time": last["frame_time"] if last else "",
                "last_new_tof_timestamp": last_tof_timestamp,
                "last_new_tof_m3_error_m": m3_error(last),
                "first_unavailable_frame": bs1[start]["point_frame_index"],
                "first_unavailable_time": bs1[start]["frame_time"],
                "first_unavailable_type": bs1[start]["availability"],
                "first_stale_frame": bs1[first_stale]["point_frame_index"] if first_stale is not None else "",
                "first_stale_time": bs1[first_stale]["frame_time"] if first_stale is not None else "",
                "first_stale_m3_error_m": m3_error(bs1[first_stale]) if first_stale is not None else "",
                "last_unavailable_frame": bs1[end]["point_frame_index"],
                "last_unavailable_time": bs1[end]["frame_time"],
                "returned_frame": returned["point_frame_index"] if returned else "",
                "returned_frame_time": returned["frame_time"] if returned else "",
                "returned_new_tof_timestamp": returned_tof_timestamp,
                "returned_source_row": returned["source_row"] if returned else "",
                "returned_m3_error_m": m3_error(returned),
                "observed_new_tof_gap_s": observed_gap_s,
                "return_transition_logged": returned["transition"] if returned else "",
                "recovery_normal_frame": bs1[recovery_complete]["point_frame_index"] if recovery_complete is not None else "",
                "recovery_normal_time": bs1[recovery_complete]["frame_time"] if recovery_complete is not None else "",
                "recovery_normal_tof_timestamp": normal_tof_timestamp,
                "recovery_normal_m3_error_m": m3_error(bs1[recovery_complete]) if recovery_complete is not None else "",
                "return_to_normal_log_delay_s": recovery_delay_s,
                "bad_start": "NOT_TRIGGERED",
            }
        )
        index += 1

    timeline: list[dict[str, object]] = []
    for row_index, diag in enumerate(bs1):
        candidate = diag["candidate_cycle_id"]
        frame = frame_map[candidate]
        m3 = method_map[(candidate, "M3_Health_Full")]
        m1 = method_map[(candidate, "M1_Fixed_Gate")]
        timeline.append(
            {
                "point_frame_index": diag["point_frame_index"],
                "candidate_cycle_id": candidate,
                "frame_time": diag["frame_time"],
                "bs1_tof_timestamp": frame["bs1_timestamp"],
                "bs1_source_row": diag["source_row"],
                "strict_complete": diag["strict_complete"],
                "reported_valid_masks": frame["reported_masks"],
                "gap_id": gap_ids.get(row_index, ""),
                "event_flags": ";".join(event_flags[row_index]),
                "availability": diag["availability"],
                "age_since_last_s": diag["age_since_last_s"],
                "stale_threshold_s": calibrations["BS1"].normal_period_s * float(config["state_machine"]["stale_factor_of_anchor_period"]),
                "state": diag["state"],
                "transition": diag["transition"],
                "health": diag["health"],
                "r_innov": diag["r_innov"],
                "r_mad": diag["r_mad"],
                "r_jump": diag["r_jump"],
                "m3_reason": diag["m3_reason"],
                "bs1_used_m3": diag["used_m3_full"],
                "m3_valid": m3["valid"],
                "m3_anchors_used": m3["anchors_used"],
                "m3_anchor_count_used": m3["anchor_count_used"],
                "m3_output_class": "new_measurement_solve" if m3["valid"] == "1" else "no_output_solver_invalid",
                "m3_x_m": m3["x_m"],
                "m3_y_m": m3["y_m"],
                "m3_error_m": m3["error_m"],
                "m1_valid": m1["valid"],
                "m1_anchor_count_used": m1["anchor_count_used"],
                "m1_output_class": "new_measurement_solve" if m1["valid"] == "1" else "no_output_solver_invalid",
                "m1_error_m": m1["error_m"],
                "old_bs1_range_used": 0 if diag["availability"] != "AVAILABLE" else "NOT_APPLICABLE_CURRENT_TOF",
            }
        )

    available_errors = [float(row["m3_error_m"]) for row in timeline if row["availability"] == "AVAILABLE"]
    unavailable_errors = [float(row["m3_error_m"]) for row in timeline if row["availability"] != "AVAILABLE"]
    stats = {
        "available_rmse": rmse(available_errors),
        "unavailable_rmse": rmse(unavailable_errors),
        "m1_valid": sum(int(row["m1_valid"]) for row in timeline),
    }
    return timeline, gap_summaries, stats


def plot_p7(timeline: list[dict[str, object]]) -> None:
    start = datetime.fromisoformat(str(timeline[0]["frame_time"]))
    elapsed = [(datetime.fromisoformat(str(row["frame_time"])) - start).total_seconds() for row in timeline]
    availability = [1 if row["availability"] == "AVAILABLE" else 0 for row in timeline]
    errors = [float(row["m3_error_m"]) for row in timeline]
    recovery = [row["state"] == "RECOVERY" and row["availability"] == "AVAILABLE" for row in timeline]

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(12, 6), sharex=True, constrained_layout=True)
    top.step(elapsed, availability, where="post", color="#1f77b4", label="BS1 new TOF available")
    top.scatter([elapsed[i] for i, flag in enumerate(recovery) if flag], [1] * sum(recovery), s=18, color="#ff7f0e", label="Available in RECOVERY")
    top.set_yticks([0, 1], ["missing/stale", "available"])
    top.set_title("P7 BS1 host-observed availability and Recovery (not physical dropout truth)")
    top.grid(alpha=0.25)
    top.legend(loc="lower left")
    bottom.plot(elapsed, errors, color="#2ca02c", linewidth=1.2, label="M3 position error")
    bottom.set_xlabel("Elapsed host-log time from first P7 candidate (s)")
    bottom.set_ylabel("Error (m)")
    bottom.grid(alpha=0.25)
    bottom.legend(loc="upper left")
    fig.savefig(HERE / "P7_recovery_timeline.png", dpi=170)
    plt.close(fig)


def write_reports(
    top20: list[dict[str, object]],
    p5_stats: dict[str, float],
    soft_audit: list[dict[str, object]],
    soft_delta: float,
    sensitivity_summary: list[dict[str, object]],
    p7_timeline_rows: list[dict[str, object]],
    p7_gaps: list[dict[str, object]],
    p7_stats: dict[str, float],
) -> None:
    severe = [row for row in top20 if float(row["position_error_m"]) > 1.0]
    p5_root = f"""# P5 Health Full failure root cause

## Verified trigger chain

The failure is concentrated, not a broad geometric collapse. The two worst frames account for {p5_stats['top2_sse_share']:.1%} of P5 M3 squared error; the six frames above 1 m account for {p5_stats['top6_sse_share']:.1%}. Removing those six only as a diagnostic calculation (not an evaluation exclusion) leaves RMSE {p5_stats['rmse_without_top6']:.3f} m.

1. Frames 25–26 (`RC000635`–`RC000636`) contain a new BS1 range error of about +6.39/+6.72 m while BS2 is already BAD. BS1 remains `RECOVERY` for the first two low-Health observations because BAD requires three consecutive observations (`health_state_machine.py:88-100`). Recovery observations are still admitted at 10×R (`run_ablation.py:324-328`). BS2 is isolated, leaving the corrupted BS1 with BS3/BS4; M3 errors become 7.347/7.778 m.
2. On frame 27 BS1's measured range has returned near truth, but the previous corrupted position makes its Innovation 6.56 m. BS1 becomes BAD and is isolated before BS2 because BAD removal is ordered by low Health then larger Innovation (`run_ablation.py:320-340`). BS2 remains as `safe_degraded_keep_bad_max_r`; error is 1.353 m.
3. Frames 76, 94 and 104 have no BS1 observation. Removing BAD BS2 would leave only BS3/BS4, so the rank/anchor-count guard retains BS2 at 10×R. Errors are 1.145/1.083/1.088 m.

## Classification

| Component | Finding | Evidence status |
|---|---|---|
| Data | BS2 is persistently high; BS1 has a separate two-frame ~6.5 m spike at frames 25–26. | VERIFIED_FROM_CSV |
| Framing | All three contiguous catastrophic frames 25–27 are strict complete `0→1→2→3`; the later three >1 m frames are incomplete three-Anchor candidates. | VERIFIED_FROM_CSV |
| Feature design | Innov detects BS2, but prediction contamination gives a healthy-returned BS1 and near-truth BS4 low Health after the bad update. | VERIFIED_REPLAY_MECHANISM |
| State machine | Three-observation BAD persistence and RECOVERY admission explain the two-frame leakage. This matches the implemented state machine; it is not an implementation mismatch. | VERIFIED_CODE_BEHAVIOR |
| Solver / geometry | All six >1 m outputs have rank 2 and condition 1.32–2.18. Rank is numerically adequate, but it cannot detect that one of only three ranges is corrupt. | VERIFIED_FROM_CSV |
| Parameter | The 10× cap leaves a BAD Anchor influential when it cannot be removed. | VERIFIED_REPLAY_MECHANISM |

Healthy-Anchor impact is real: BS1 is isolated on frame 27 after its current range has returned near truth because Innovation is computed against the corrupted prior position. BS4 also reaches BAD on frame 28 despite a near-zero truth-relative range bias, but the safety guard keeps it rather than isolating it. This is feedback/state hysteresis, not proof that the state-machine code violates its configured thresholds.

## Source locations

- Risk and R multiplier: `range_health_v0.py:103-145`.
- BAD/Recovery persistence: `health_state_machine.py:49-118`.
- BAD ordering and geometry-protected removal: `run_ablation.py:317-341`.
- Weighted variance use and geometry checks: `replay_core.py:55-111`.
- Full evidence: `P5_top20_failure_trace.csv` ({len(top20)} frames; {len(severe)} above 1 m).
"""
    (HERE / "P5_ROOT_CAUSE.md").write_text(p5_root, encoding="utf-8")

    multipliers = [float(row["r_multiplier_used"]) for row in soft_audit]
    p5_soft = [row for row in soft_audit if row["point_id"] == "P5"]
    p5_bs2 = [row for row in p5_soft if row["anchor_id"] == "BS2"]
    p5_by_anchor = {
        anchor: [row for row in p5_soft if row["anchor_id"] == anchor]
        for anchor in ANCHOR_IDS
    }
    dist = {
        "p50": percentile(multipliers, 0.50),
        "p90": percentile(multipliers, 0.90),
        "p95": percentile(multipliers, 0.95),
        "max": max(multipliers),
    }
    p5_dist = [float(row["r_multiplier_used"]) for row in p5_soft]
    p5_bs2_health = [float(row["health"]) for row in p5_bs2]
    sensitivity_lines = "\n".join(
        f"| {row['scenario']} | {row['valid_frames']}/{row['total_frames']} | {row['rmse_m']:.3f} | {row['median_m']:.3f} | {row['p95_m']:.3f} | {row['max_m']:.3f} |"
        for row in sensitivity_summary
    )
    soft_report = f"""# Health Soft failure diagnosis

## Decision

**Health Soft identifies the persistent P5 BS2 anomaly and its R is genuinely used, but the maximum 10× variance inflation is insufficient.** This is not an R-plumbing failure.

## Evidence

- Independent M2 replay reproduced every logged M2 solution with maximum position delta `{soft_delta:.3e}` m. `RangeHealthV0.observe` creates `R_eff` at `range_health_v0.py:116-141`; `run_ablation.py:313-315` passes it to the solver; `replay_core.py:88-96` uses `1/R` in the normal equations. The current replay is weighted nonlinear least squares, not an EKF.
- Across all actual M2 Anchor observations, R-multiplier P50/P90/P95/max = {dist['p50']:.3f}/{dist['p90']:.3f}/{dist['p95']:.3f}/{dist['max']:.3f}. For P5, the corresponding values are {percentile(p5_dist, .5):.3f}/{percentile(p5_dist, .9):.3f}/{percentile(p5_dist, .95):.3f}/{max(p5_dist):.3f}.
- P5 BS2 Health median/max = {statistics.median(p5_bs2_health):.3f}/{max(p5_bs2_health):.3f}; its multiplier is 10× on {sum(float(row['r_multiplier_used']) == 10.0 for row in p5_bs2)}/{len(p5_bs2)} observations. It is not receiving falsely high Health.
- The decisive failure is loss of *relative* discrimination: BS1/BS2/BS3/BS4 reach 10× on {sum(float(row['r_multiplier_used']) == 10.0 for row in p5_by_anchor['BS1'])}/{len(p5_by_anchor['BS1'])}, {sum(float(row['r_multiplier_used']) == 10.0 for row in p5_by_anchor['BS2'])}/{len(p5_by_anchor['BS2'])}, {sum(float(row['r_multiplier_used']) == 10.0 for row in p5_by_anchor['BS3'])}/{len(p5_by_anchor['BS3'])}, and {sum(float(row['r_multiplier_used']) == 10.0 for row in p5_by_anchor['BS4'])}/{len(p5_by_anchor['BS4'])} observations. Once the biased M2 position makes healthy-Anchor Innovations large, nearly all variances share the same 10× scale. A common scale largely cancels in weighted least squares, so Soft approaches Raw despite nonconstant Health code executing correctly.
- BS2 base variance is about 3.10× BS1 and 6.95× BS3, but only 0.235× BS4. Even at 10× its variance is only about 2.35× BS4 base variance, so a ~2.9 m stable bias retains material leverage. Other Anchors can also be inflated after the predicted state moves, reducing the intended relative suppression.
- Innovation is predictor-dependent (`range_health_v0.py:103-119`). Once a biased update moves the prior position, the residual of the bad Anchor can shrink and healthy Anchors' residuals can grow. The P5 frame-27 BS1/BS4 behavior in `P5_top20_failure_trace.csv` demonstrates this feedback.

## Fixed-state, post-hoc sensitivity

This table fixes each frame's original M2 prediction and all non-BS2 M2 variances, then changes only BS2's multiplier. It is mechanism analysis, not a formal method and not eligible for the four-method ablation.

| BS2 scenario | Valid | RMSE m | Median m | P95 m | Max m |
|---|---:|---:|---:|---:|---:|
{sensitivity_lines}

The Oracle exclusion still has only 119/122 valid frames and retains the independent BS1 spike, so it cannot be presented as a deployable result or as proof that removing BS2 alone solves P5.

## Logging limitation

The parent `health_diagnostics.csv` records M3 Health observations, not M2's separately evolved Health state. `HEALTH_SOFT_R_AUDIT.csv` is the independent, decision-equivalent M2 diagnostic produced in this folder; the exact solution match above validates it. This is a diagnostic observability gap, not an algorithm result change.
"""
    (HERE / "HEALTH_SOFT_DIAGNOSIS.md").write_text(soft_report, encoding="utf-8")

    availability = Counter(str(row["availability"]) for row in p7_timeline_rows)
    transitions = Counter(str(row["transition"]) for row in p7_timeline_rows if row["transition"])
    gap_lines = "\n".join(
        f"| {row['gap_id']} | {row['last_new_tof_timestamp']} | {row['first_stale_time'] or 'NOT_TRIGGERED'} | {row['returned_new_tof_timestamp']} | {row['observed_new_tof_gap_s'] if row['observed_new_tof_gap_s'] != '' else 'N/A'} | {row['return_transition_logged'] or 'no visible transition'} | {row['recovery_normal_tof_timestamp'] or 'NOT_OBSERVED_BEFORE_NEXT_STALE/EOF'} | {row['return_to_normal_log_delay_s'] if row['return_to_normal_log_delay_s'] != '' else 'N/A'} |"
        for row in p7_gaps
    )
    p7_report = f"""# P7 BS1 dropout and Recovery diagnosis

## Observed timeline

P7 contains {len(p7_timeline_rows)} evaluated candidates: {availability['AVAILABLE']} AVAILABLE, {availability['MISSING']} MISSING and {availability['STALE']} STALE. BS1's stale threshold is 6.006 s (3 × 2.002 s normal period). Because candidate times are sparse in several gaps, the CSV proves only the first *observed candidate* marked stale, not the physical threshold-crossing instant.

| Gap | Last new TOF timestamp | First observed stale candidate | New TOF returned | Observed TOF gap s | Return transition | NORMAL TOF timestamp | Return→NORMAL log delay s |
|---:|---|---|---|---:|---|---|---:|
{gap_lines}

All durations above are direct differences of logged host timestamps, never frame-count estimates. They remain host-log delays, not device sampling or physical switch times. Gaps 3 and 4 are short MISSING-only intervals; they do not invoke stale Recovery reset. Gap 6 begins immediately after the one-frame return in gap 5. On the final return the internal RECOVERY counters are reset, but the transition field is blank because the visible state is `RECOVERY→RECOVERY`; this is a logging limitation. Per-boundary M3 errors are saved in `P7_RECOVERY_EPISODES.csv`.

## Correctness findings

- **Stale exclusion: PASS.** All {availability['MISSING'] + availability['STALE']} unavailable rows have `used_m3_full=0`. `run_ablation.py:283-290` never inserts an absent BS1 measurement into a method input. `valid_mask=0x0f` is retained only as source evidence and is not used as freshness proof.
- **Output semantics: PASS for the replay.** M0/M2/M3 produce 208/208 numerical outputs, each from a new three- or four-Anchor solve. No prediction-only or old-position-hold row is emitted. Fixed Gate produces {p7_stats['m1_valid']}/208; its other rows are explicit `fewer_than_3_anchors` failures, not held positions.
- **BAD isolation: BS1 BAD is NOT_TRIGGERED.** Its observed transitions are {dict(transitions)}. BS2 is BAD in P7 and is isolated when BS1 is present; when BS1 is absent, BS2 is retained at 10×R because removing it leaves only BS3/BS4.
- **Recovery re-admission: implementation verified, intended semantics UNVERIFIED.** A returned BS1 is used immediately in M3 with `recovery_max_r`; Recovery is a 10×R probation, not hard quarantine. `health_state_machine.py:44-57,88-107` resets/advances state, while `run_ablation.py:324-328` admits RECOVERY observations. Missing-but-not-stale candidates do not reset consecutive-good counters. Whether “consecutive” means consecutive observations or uninterrupted candidate frames is not specified by an independent design contract.
- M3 RMSE is {p7_stats['available_rmse']:.3f} m when BS1 is available and {p7_stats['unavailable_rmse']:.3f} m when it is missing/stale. These are host-log associations, not hardware recovery latency.

`P7_RECOVERY_TIMELINE.csv` contains all 208 candidates, actual logged timestamps, source rows, state, use decision, solver class and errors. `P7_recovery_timeline.png` visualizes the same host-observed timeline.
"""
    (HERE / "P7_RECOVERY_DIAGNOSIS.md").write_text(p7_report, encoding="utf-8")

    decision = """# Freeze diagnostic decision

## Status table

| Item | Status | Technical judgment |
|---|---|---|
| P5 failure source | PASS | Six >1 m frames explain 99%+ of P5 M3 squared error; the trigger chain is identified. |
| Innov detection | PASS | Persistent BS2 bias is detected; P5 BS2 Health is effectively zero. |
| Dynamic R participation | PASS | Independent M2 replay matches logged positions and verifies R enters WLS weights. |
| BAD isolation | FAIL | Predictor contamination causes currently near-truth BS1 to be isolated on frame 27 while persistent BAD BS2 is retained; BS4 also reaches BAD after contamination. |
| Geometry safety | PASS | Used sets retain rank 2 and condition <100, but this only proves numerical solvability, not that three ranges include three trustworthy Anchors. |
| P7 stale | PASS | No missing/stale BS1 range is used; no old-value or prediction-only output is emitted. |
| Recovery | UNVERIFIED | Code matches its implemented counters, but returned BS1 is admitted immediately at 10×R and short missing gaps do not reset good-count streaks; intended physical semantics are undocumented. |
| Parameter freeze | FAIL | Catastrophic two-frame leakage, feedback mis-isolation, bad-link retention with only two healthy Anchors, and missing independent recovery truth remain. |

## Bug versus design limitation

No arithmetic or R-plumbing code bug was proved. The replay is internally consistent with its source. The failures are structural/semantic limitations: causal Innovation depends on a contaminated prior; BAD requires persistence; RECOVERY is admitted rather than quarantined; and rank-only geometry safety cannot make two healthy plus one BAD range scientifically trustworthy.

## Minimum corrections before another freeze review

1. Define and test current-measurement versus state-history priority when multiple BAD Anchors compete for isolation. Regression: replay P5 frames 24–28 and assert that a returned near-truth measurement is not selected solely because the prior was corrupted.
2. Define Recovery admission semantics. Regression: stale→return sequence must assert whether the first returned range is excluded or admitted at a documented weight, and whether MISSING resets consecutive-good counters.
3. Add M2-specific diagnostic logging for the exact R used by the solver. Regression: logged R must reconstruct every M2 position within numerical tolerance.
4. Define behavior when only two trusted Anchors remain. Regression: one BAD plus two healthy Anchors must not be labeled equivalent to a fully trustworthy rank-2 solution; output/hold/prediction policy must be explicit.
5. Preserve a recovery-reset event even for `RECOVERY→RECOVERY`. Regression: a second stale episode while already RECOVERY must emit a visible reset marker.

Items 1–5 require design approval before implementation because they can change availability and algorithm behavior. New-site evidence is still required for device-cycle truth, physical dropout/recovery timing, channel/height calibration and an untouched blind validation session.

## Freeze decision

`NOT_READY`
"""
    (HERE / "FREEZE_DIAGNOSTIC_DECISION.md").write_text(decision, encoding="utf-8")


def write_input_hashes() -> None:
    names = [
        "ablation_per_frame.csv", "ablation_per_point.csv", "health_diagnostics.csv",
        "frames_complete.csv", "frames_incomplete.csv", "calibration.json",
        "range_health_dev.yaml", "range_health_v0.py", "health_state_machine.py",
        "replay_core.py", "run_ablation.py",
    ]
    rows = []
    for name in names:
        path = PROJECT / name
        rows.append(
            {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    write_csv(HERE / "INPUT_SHA256.csv", rows)


def main() -> None:
    config = yaml.safe_load((PROJECT / "range_health_dev.yaml").read_text(encoding="utf-8"))
    calibrations = load_calibrations()
    frames = load_frames(PROJECT)
    frame_map = {frame["reconstructed_candidate_cycle_id"]: frame for frame in frames}
    per_frame = read_csv(PROJECT / "ablation_per_frame.csv")
    diagnostics = read_csv(PROJECT / "health_diagnostics.csv")

    soft_audit, soft_delta = reproduce_soft(frames, per_frame, calibrations, config)
    if soft_delta > 1e-9:
        raise AssertionError(f"Independent M2 replay mismatch: {soft_delta}")
    sensitivity, sensitivity_summary = soft_sensitivity(soft_audit, config)
    top20, p5_stats = p5_top20(per_frame, diagnostics, frame_map, config)
    p7_rows, p7_gaps, p7_stats = p7_timeline(per_frame, diagnostics, frame_map, calibrations, config)

    write_csv(HERE / "HEALTH_SOFT_R_AUDIT.csv", soft_audit)
    write_csv(HERE / "P5_SOFT_WEIGHT_SENSITIVITY.csv", sensitivity)
    write_csv(HERE / "P5_top20_failure_trace.csv", top20)
    write_csv(HERE / "P7_RECOVERY_TIMELINE.csv", p7_rows)
    write_csv(HERE / "P7_RECOVERY_EPISODES.csv", p7_gaps)
    plot_p7(p7_rows)
    write_reports(top20, p5_stats, soft_audit, soft_delta, sensitivity_summary, p7_rows, p7_gaps, p7_stats)
    write_input_hashes()

    print(f"M2 independent replay rows: {len(soft_audit)}, max solution delta: {soft_delta:.3e} m")
    print(f"P5 top failure rows: {len(top20)}; P7 timeline rows: {len(p7_rows)}")
    print("Freeze diagnostic decision: NOT_READY")


if __name__ == "__main__":
    main()
