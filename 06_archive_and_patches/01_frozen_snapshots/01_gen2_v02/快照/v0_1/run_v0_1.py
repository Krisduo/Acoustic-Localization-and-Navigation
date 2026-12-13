#!/usr/bin/env python3
"""Reproduce M0-M3 and run the frozen-spec M4 Range Health v0.1 replay."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path.insert(0, str(PARENT))

import run_ablation as v0  # noqa: E402
from replay_core import GROUND_TRUTH, geometric_range, weighted_solve_multistart  # noqa: E402

sys.path.insert(0, str(HERE))
from health_state_machine_v0_1 import ISOLATED, NORMAL, StateMachineConfig  # noqa: E402
from range_health_v0_1 import RangeHealthV01  # noqa: E402


M4 = "M4_Health_v0_1"
METHODS = (*v0.METHODS, M4)


@dataclass(frozen=True)
class LooThreshold:
    internal_weighted_rms_q995: float
    heldout_abs_residual_m_q995: float


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write empty CSV: {path}")
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def state_config(config: dict) -> StateMachineConfig:
    value = config["state_machine"]
    return StateMachineConfig(
        suspect_health_threshold=float(value["suspect_health_threshold"]),
        normal_health_threshold=float(value["normal_health_threshold"]),
        isolated_health_threshold=float(value["bad_health_threshold"]),
        isolated_consecutive=int(value["bad_consecutive"]),
        recovery_health_threshold=float(value["recovery_health_threshold"]),
        recovery_good_consecutive=int(value["recovery_good_consecutive"]),
        recovery_hold_frames=int(value["recovery_hold_frames"]),
    )


def solve(measurements, variances, previous_xy, config):
    return weighted_solve_multistart(
        measurements, variances, previous_xy, v0.initial_xy(config), **v0.solver_options(config)
    )


def loo_metrics(corrected: dict[str, float], calibrations, reference_xy, config):
    tag_z = float(config["measurement_model"]["tag_z_m"])
    results = {}
    if len(corrected) != 4:
        return results
    for excluded in v0.ANCHOR_IDS:
        included = {anchor: value for anchor, value in corrected.items() if anchor != excluded}
        variances = {anchor: calibrations[anchor].r_base_m2 for anchor in included}
        result = solve(included, variances, reference_xy, config)
        if not result.valid:
            continue
        internal_terms = [
            (geometric_range(result.x_m, result.y_m, anchor, tag_z) - value) ** 2
            / calibrations[anchor].r_base_m2
            for anchor, value in included.items()
        ]
        heldout = abs(geometric_range(result.x_m, result.y_m, excluded, tag_z) - corrected[excluded])
        results[excluded] = {
            "result": result,
            "internal_weighted_rms": math.sqrt(statistics.fmean(internal_terms)),
            "heldout_abs_residual_m": heldout,
        }
    return results


def fit_loo_thresholds(frames, calibrations, config):
    values = {anchor: {"internal": [], "heldout": []} for anchor in v0.ANCHOR_IDS}
    selected = [
        frame for frame in frames
        if frame["strict_complete"] == "1"
        and frame["point_id"] in v0.CALIBRATION_POINTS
        and frame["phase"] == "clean"
    ]
    for frame in selected:
        raw = v0.frame_measurements(frame)
        corrected = {anchor: value - calibrations[anchor].offset_m for anchor, value in raw.items()}
        for excluded, item in loo_metrics(corrected, calibrations, v0.initial_xy(config), config).items():
            values[excluded]["internal"].append(item["internal_weighted_rms"])
            values[excluded]["heldout"].append(item["heldout_abs_residual_m"])
    return {
        anchor: LooThreshold(
            float(np.quantile(values[anchor]["internal"], 0.995)),
            float(np.quantile(values[anchor]["heldout"], 0.995)),
        )
        for anchor in v0.ANCHOR_IDS
    }


def bootstrap_reference(corrected, calibrations, thresholds, previous_reference, states, config):
    """Return (reference, mode, candidates, excluded, state-evidence map)."""
    variances = {anchor: calibrations[anchor].r_base_m2 for anchor in corrected}
    if len(corrected) == 4:
        probes = loo_metrics(corrected, calibrations, previous_reference, config)
        candidates = [
            anchor for anchor, item in probes.items()
            if item["internal_weighted_rms"] <= thresholds[anchor].internal_weighted_rms_q995
            and item["heldout_abs_residual_m"] > thresholds[anchor].heldout_abs_residual_m_q995
        ]
        excluded = ""
        if len(candidates) == 1:
            excluded = candidates[0]
        elif len(candidates) > 1:
            tag_z = float(config["measurement_model"]["tag_z_m"])
            risks = {
                anchor: calibrations[anchor].innov.map(
                    abs(corrected[anchor] - geometric_range(*previous_reference, anchor, tag_z))
                )
                for anchor in candidates
            }
            ordered = sorted(risks, key=lambda anchor: (-risks[anchor], anchor))
            if risks[ordered[0]] > risks[ordered[1]] + 1e-12:
                excluded = ordered[0]
            else:
                return None, "AMBIGUOUS_LOO", candidates, "", {anchor: 0.5 for anchor in corrected}
        if excluded:
            result = probes[excluded]["result"]
            evidence = {anchor: (0.0 if anchor == excluded else 1.0) for anchor in corrected}
            return (result.x_m, result.y_m), "LOO_EXCLUDE_ONE", candidates, excluded, evidence
        result = solve(corrected, variances, previous_reference, config)
        if result.valid:
            return (result.x_m, result.y_m), "ALL_FOUR_CONSISTENT", candidates, "", {anchor: 1.0 for anchor in corrected}
        return None, "BOOTSTRAP_SOLVER_FAILURE", candidates, "", {anchor: 0.5 for anchor in corrected}

    eligible = {anchor: value for anchor, value in corrected.items() if states[anchor].state != ISOLATED}
    if len(eligible) >= 3:
        result = solve(eligible, {anchor: variances[anchor] for anchor in eligible}, previous_reference, config)
        if result.valid:
            evidence = {anchor: (1.0 if anchor in eligible else 0.0) for anchor in corrected}
            return (result.x_m, result.y_m), "NONISOLATED_REFERENCE", [], "", evidence
    return None, "INSUFFICIENT_BOOTSTRAP_ANCHORS", [], "", {anchor: 0.5 for anchor in corrected}


def replay_m4(frames, calibrations, loo_thresholds, config):
    per_frame = []
    diagnostics = []
    tag_z = float(config["measurement_model"]["tag_z_m"])
    stale_factor = float(config["state_machine"]["stale_factor_of_anchor_period"])

    for point in v0.EVALUATION_POINTS:
        point_frames = sorted(
            [frame for frame in frames if frame["point_id"] == point and v0.eligible_evaluation_frame(frame)],
            key=v0.parse_frame_time,
        )
        health = RangeHealthV01(
            calibrations, state_config(config),
            int(config["feature_mapping"]["mad_window"]),
            int(config["feature_mapping"]["mad_min_history"]),
        )
        reference = v0.initial_xy(config)
        trusted_reference = None
        has_formal_output = False
        tx, ty = GROUND_TRUTH[point]

        for point_frame_index, frame in enumerate(point_frames, start=1):
            frame_time = v0.parse_frame_time(frame)
            raw = v0.frame_measurements(frame)
            anchor_times = v0.frame_anchor_times(frame)
            corrected = {anchor: value - calibrations[anchor].offset_m for anchor, value in raw.items()}
            reference_before = reference
            trusted_reference_before = trusted_reference
            bootstrap_active = not has_formal_output
            bootstrap_xy = None
            bootstrap_mode = "NOT_APPLICABLE"
            loo_candidates: list[str] = []
            loo_excluded = ""
            state_evidence = {anchor: None for anchor in corrected}
            if bootstrap_active:
                bootstrap_xy, bootstrap_mode, loo_candidates, loo_excluded, state_evidence = bootstrap_reference(
                    corrected, calibrations, loo_thresholds, reference, health.states, config
                )
                if bootstrap_xy is not None:
                    reference = bootstrap_xy

            predicted = {
                anchor: geometric_range(reference[0], reference[1], anchor, tag_z)
                for anchor in v0.ANCHOR_IDS
            }
            observations = {}
            unavailable = {}
            for anchor in v0.ANCHOR_IDS:
                if anchor in raw:
                    observations[anchor] = health.observe(
                        anchor, anchor_times[anchor], raw[anchor], predicted[anchor],
                        state_health_override=state_evidence.get(anchor) if bootstrap_active else None,
                    )
                else:
                    unavailable[anchor] = health.mark_missing(anchor, frame_time, stale_factor)

            used = {
                anchor: corrected[anchor]
                for anchor in corrected
                if health.states[anchor].state == NORMAL
            }
            variances = {anchor: observations[anchor].r_eff_m2 for anchor in used}
            if len(used) >= 3:
                result = solve(used, variances, reference, config)
            else:
                result = None

            if result is not None and result.valid:
                output_type = "MEASUREMENT_UPDATE"
                reason_code = "TRUSTED_NORMAL_ANCHORS"
                has_formal_output = True
                reference = (result.x_m, result.y_m)
                trusted_reference = reference
                error = math.hypot(result.x_m - tx, result.y_m - ty)
                x_m, y_m = result.x_m, result.y_m
                rank, condition, failure_reason = result.jacobian_rank, result.jacobian_condition, result.reason
            else:
                output_type = "NO_TRUSTED_SOLUTION"
                if bootstrap_mode == "AMBIGUOUS_LOO":
                    reason_code = "AMBIGUOUS_LOO"
                elif not has_formal_output:
                    reason_code = "WARMUP_RECOVERY"
                elif len(used) < 3:
                    reason_code = "INSUFFICIENT_NORMAL_ANCHORS"
                else:
                    reason_code = "SOLVER_FAILURE"
                error = x_m = y_m = ""
                rank = result.jacobian_rank if result is not None else 0
                condition = result.jacobian_condition if result is not None else math.inf
                failure_reason = result.reason if result is not None else reason_code.lower()

            per_frame.append({
                "point_id": point,
                "split": "CALIBRATION_DEVELOPMENT" if point in v0.CALIBRATION_POINTS else "DEVELOPMENT_HOLDOUT_NOT_BLIND",
                "point_frame_index": point_frame_index,
                "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                "frame_time": frame["frame_time"],
                "strict_complete": frame["strict_complete"],
                "boundary_evidence": frame["boundary_evidence"],
                "method": M4,
                "valid": int(output_type == "MEASUREMENT_UPDATE"),
                "output_type": output_type,
                "reason_code": reason_code,
                "x_m": x_m,
                "y_m": y_m,
                "error_m": error,
                "anchors_observed": ";".join(sorted(corrected)),
                "anchors_used": ";".join(sorted(used)),
                "anchor_count_used": len(used),
                "use_reasons": ";".join(
                    f"{anchor}:{'normal_used' if anchor in used else health.states[anchor].state.lower() if anchor in corrected else unavailable[anchor][0].lower()}"
                    for anchor in v0.ANCHOR_IDS
                ),
                "jacobian_rank": rank,
                "jacobian_condition": condition,
                "failure_reason": failure_reason,
                "bootstrap_mode": bootstrap_mode,
                "loo_candidates": ";".join(loo_candidates),
                "loo_excluded": loo_excluded,
                "reference_before_x_m": reference_before[0],
                "reference_before_y_m": reference_before[1],
                "reference_after_x_m": reference[0],
                "reference_after_y_m": reference[1],
                "trusted_reference_before_x_m": "" if trusted_reference_before is None else trusted_reference_before[0],
                "trusted_reference_before_y_m": "" if trusted_reference_before is None else trusted_reference_before[1],
                "trusted_reference_after_x_m": "" if trusted_reference is None else trusted_reference[0],
                "trusted_reference_after_y_m": "" if trusted_reference is None else trusted_reference[1],
                "reference_kind": "TRUSTED_FORMAL" if trusted_reference is not None else "BOOTSTRAP_REFERENCE_ONLY",
            })

            for anchor in v0.ANCHOR_IDS:
                if anchor in observations:
                    obs = observations[anchor]
                    update = obs.state_update
                    source_index = v0.ANCHOR_IDS.index(anchor) + 1
                    availability, age = "AVAILABLE", 0.0
                    values = {
                        "source_row": frame[f"bs{source_index}_source_row"],
                        "raw_range_m": obs.raw_range_m,
                        "corrected_range_m": obs.corrected_range_m,
                        "innovation_abs_m": obs.innovation_abs_m,
                        "mad_score": "" if obs.mad_score is None else obs.mad_score,
                        "jump_abs_m": "" if obs.jump_abs_m is None else obs.jump_abs_m,
                        "r_innov": obs.r_innov,
                        "r_mad": obs.r_mad,
                        "r_jump": obs.r_jump,
                        "health": obs.health,
                        "r_eff_m2": obs.r_eff_m2,
                        "r_multiplier": obs.r_multiplier,
                    }
                else:
                    availability, age, update = unavailable[anchor]
                    values = {key: "" for key in (
                        "source_row", "raw_range_m", "corrected_range_m", "innovation_abs_m",
                        "mad_score", "jump_abs_m", "r_innov", "r_mad", "r_jump",
                        "health", "r_eff_m2", "r_multiplier",
                    )}
                diagnostics.append({
                    "point_id": point,
                    "point_frame_index": point_frame_index,
                    "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                    "frame_time": frame["frame_time"],
                    "strict_complete": frame["strict_complete"],
                    "anchor_id": anchor,
                    "availability": availability,
                    "age_since_last_s": "" if age is None else age,
                    **values,
                    "predicted_range_before_update_m": predicted[anchor],
                    "r_base_m2": calibrations[anchor].r_base_m2,
                    "state_before": update.state_before,
                    "state_after": update.state_after,
                    "bad_count": update.bad_count,
                    "recovery_good_count": update.recovery_good_count,
                    "recovery_hold_count": update.recovery_hold_count,
                    "transition": update.transition,
                    "reset_reason": update.reset_reason,
                    "state_evidence": "BOOTSTRAP_LOO" if bootstrap_active and state_evidence.get(anchor) is not None else "HEALTH",
                    "participated": int(anchor in used),
                    "participation_reason": "normal_used" if anchor in used else (update.state_after.lower() if anchor in corrected else availability.lower()),
                    "actual_anchor_set": ";".join(sorted(used)),
                    "output_type": output_type,
                    "reason_code": reason_code,
                    "jacobian_rank": rank,
                    "jacobian_condition": condition,
                    "position_error_m": error,
                    "bootstrap_mode": bootstrap_mode,
                    "loo_candidates": ";".join(loo_candidates),
                    "loo_excluded": loo_excluded,
                })
    return per_frame, diagnostics


def normalize_v0_rows(rows):
    normalized = []
    for row in rows:
        item = dict(row)
        item["output_type"] = "MEASUREMENT_UPDATE" if int(row["valid"]) else "NO_TRUSTED_SOLUTION"
        item["reason_code"] = "V0_VALID" if int(row["valid"]) else (row["failure_reason"] or "V0_INVALID")
        item["bootstrap_mode"] = "NOT_APPLICABLE"
        item["loo_candidates"] = ""
        item["loo_excluded"] = ""
        normalized.append(item)
    return normalized


def verify_v0_reproduction(replayed, path: Path):
    existing = v0.read_csv(path)
    keys = ("point_id", "point_frame_index", "candidate_cycle_id", "method")
    old = {tuple(row[key] for key in keys): row for row in existing}
    if len(old) != len(replayed):
        raise AssertionError(f"v0 row count changed: existing={len(old)} replay={len(replayed)}")
    max_delta = 0.0
    for row in replayed:
        key = tuple(str(row[k]) for k in keys)
        target = old[key]
        if int(row["valid"]) != int(target["valid"]):
            raise AssertionError(f"v0 validity mismatch: {key}")
        for field in ("x_m", "y_m", "error_m"):
            if row[field] != "" and target[field] != "":
                max_delta = max(max_delta, abs(float(row[field]) - float(target[field])))
    if max_delta > 1e-12:
        raise AssertionError(f"v0 numerical reproduction delta={max_delta}")
    return {"rows": len(replayed), "max_abs_numeric_delta": max_delta, "status": "PASS"}


def metrics(values):
    if not values:
        return {name: math.nan for name in ("rmse_m", "p95_m", "p99_m", "median_m", "max_m")}
    return {
        "rmse_m": math.sqrt(statistics.fmean(value * value for value in values)),
        "p95_m": float(np.quantile(values, 0.95)),
        "p99_m": float(np.quantile(values, 0.99)),
        "median_m": statistics.median(values),
        "max_m": max(values),
    }


def summarize(rows):
    output = []
    for point in (*v0.EVALUATION_POINTS, "ALL"):
        selected = rows if point == "ALL" else [row for row in rows if row["point_id"] == point]
        opportunities = sorted({(row["point_id"], str(row["candidate_cycle_id"])) for row in selected})
        valid_sets = {
            method: {(row["point_id"], str(row["candidate_cycle_id"])) for row in selected if row["method"] == method and int(row["valid"]) == 1}
            for method in METHODS
        }
        common = set.intersection(*(valid_sets[method] for method in METHODS)) if opportunities else set()
        for method in METHODS:
            method_rows = [row for row in selected if row["method"] == method]
            valid = [row for row in method_rows if int(row["valid"]) == 1]
            no_trusted = [row for row in method_rows if row.get("output_type") == "NO_TRUSTED_SOLUTION"]
            prediction = [row for row in method_rows if row.get("output_type") == "PREDICTION_ONLY"]
            common_errors = [
                float(row["error_m"]) for row in valid
                if (row["point_id"], str(row["candidate_cycle_id"])) in common
            ]
            base = {
                "point_id": point,
                "method": method,
                "total_expected_opportunities": len(opportunities),
                "measurement_updates": len(valid),
                "measurement_success_rate": len(valid) / len(opportunities) if opportunities else math.nan,
                "no_trusted_solution_count": len(no_trusted),
                "no_trusted_solution_rate": len(no_trusted) / len(opportunities) if opportunities else math.nan,
                "prediction_only_count": len(prediction),
                "prediction_only_rate": len(prediction) / len(opportunities) if opportunities else math.nan,
                "common_valid_frames": len(common),
                "site_a_status": "DEVELOPMENT_NOT_BLIND",
            }
            output.append({**base, "metric_scope": "method_valid", **metrics([float(row["error_m"]) for row in valid])})
            output.append({**base, "metric_scope": "common_valid", **metrics(common_errors)})
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", type=Path, default=PARENT)
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args()
    config = yaml.safe_load((args.parent / "range_health_dev.yaml").read_text(encoding="utf-8"))
    frames = v0.load_frames(args.parent)
    calibrations = v0.fit_calibration(frames, config)
    loo_thresholds = fit_loo_thresholds(frames, calibrations, config)
    v0_rows, _ = v0.replay(frames, calibrations, config)
    reproduction = verify_v0_reproduction(v0_rows, args.parent / "ablation_per_frame.csv")
    m4_rows, diagnostics = replay_m4(frames, calibrations, loo_thresholds, config)
    combined = normalize_v0_rows(v0_rows) + m4_rows
    combined.sort(key=lambda row: (v0.parse_frame_time(row), str(row["point_id"]), METHODS.index(row["method"])))
    summary = summarize(combined)
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "D_逐帧消融结果.csv", combined)
    write_csv(args.output / "D_逐点消融结果.csv", summary)
    write_csv(args.output / "M4_逐站诊断.csv", diagnostics)
    (args.output / "M4_LOO校准参数.json").write_text(
        json.dumps({anchor: asdict(value) for anchor, value in loo_thresholds.items()}, indent=2) + "\n",
        encoding="utf-8",
    )
    (args.output / "V0复现结果.json").write_text(json.dumps(reproduction, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"v0_reproduction": reproduction, "m4_rows": len(m4_rows)}, indent=2))


if __name__ == "__main__":
    main()
