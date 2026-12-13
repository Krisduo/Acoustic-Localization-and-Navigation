#!/usr/bin/env python3
"""Run the causal Range Health v0.2 attribution/isolation replay."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
V01 = PARENT / "v0_1"
sys.path[:0] = [str(HERE), str(V01), str(PARENT)]

import run_ablation as v0  # noqa: E402
import run_v0_1 as v1  # noqa: E402
from replay_core import GROUND_TRUTH, geometric_range  # noqa: E402
from health_state_machine_v0_2 import ISOLATED, NORMAL, StateMachineConfig  # noqa: E402
from range_health_v0_2 import RangeHealthV02, robust_mad  # noqa: E402


M5 = "M5_Health_v0_2"
METHODS = (*v1.METHODS, M5)
IDENTIFIABLE = {"IDENTIFIABLE_TEMPORAL_LOO", "IDENTIFIABLE_RESIDUAL_DOMINANCE"}


@dataclass(frozen=True)
class Attribution:
    status: str
    reason: str
    candidates: tuple[str, ...]
    excluded: str
    probes: dict
    evidence: dict[str, dict[str, float | int | bool]]


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write empty CSV: {path}")
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def state_config(config: dict) -> StateMachineConfig:
    item = config["state_machine"]
    return StateMachineConfig(
        suspect_health_threshold=float(item["suspect_health_threshold"]),
        normal_health_threshold=float(item["normal_health_threshold"]),
        isolated_health_threshold=float(item["bad_health_threshold"]),
        isolated_consecutive=int(item["bad_consecutive"]),
        recovery_health_threshold=float(item["recovery_health_threshold"]),
        recovery_good_consecutive=int(item["recovery_good_consecutive"]),
        recovery_hold_frames=int(item["recovery_hold_frames"]),
    )


def unique_extreme(values: dict[str, float], *, minimum: bool) -> str:
    if not values:
        return ""
    ordered = sorted(values, key=lambda key: (values[key], key), reverse=not minimum)
    if len(ordered) > 1 and abs(values[ordered[0]] - values[ordered[1]]) <= 1e-12:
        return ""
    return ordered[0]


def temporal_evidence(health: RangeHealthV02, corrected: dict[str, float]) -> dict[str, dict[str, float | int | bool]]:
    evidence = {}
    for anchor, value in corrected.items():
        calibration = health.calibrations[anchor]
        history = list(health.histories[anchor])
        mad_score = None
        if len(history) >= health.mad_min_history:
            scale = max(1.4826 * robust_mad(history), calibration.sigma_m)
            mad_score = abs(value - statistics.median(history)) / scale
        jump = abs(value - health.last_range[anchor]) if anchor in health.last_range else None
        r_mad = calibration.mad.map(mad_score)
        r_jump = calibration.jump.map(jump)
        evidence[anchor] = {
            "history_count": len(history),
            "history_ready": len(history) >= health.mad_min_history,
            "mad_score": math.nan if mad_score is None else mad_score,
            "jump_abs_m": math.nan if jump is None else jump,
            "r_mad": r_mad,
            "r_jump": r_jump,
            "temporal_risk": max(r_mad, r_jump),
        }
    return evidence


def assess_attribution(corrected, calibrations, thresholds, reference_xy, health, config) -> Attribution:
    evidence = temporal_evidence(health, corrected)
    if len(corrected) != 4:
        return Attribution("INSUFFICIENT_DATA", "fewer_than_four_fresh_ranges", (), "", {}, evidence)
    probes = v1.loo_metrics(corrected, calibrations, reference_xy, config)
    if len(probes) != 4:
        return Attribution("INSUFFICIENT_DATA", "incomplete_loo_solutions", (), "", probes, evidence)

    candidates = tuple(
        anchor for anchor in v0.ANCHOR_IDS
        if probes[anchor]["internal_weighted_rms"] <= thresholds[anchor].internal_weighted_rms_q995
        and probes[anchor]["heldout_abs_residual_m"] > thresholds[anchor].heldout_abs_residual_m_q995
    )
    for anchor in v0.ANCHOR_IDS:
        evidence[anchor].update({
            "internal_ratio": probes[anchor]["internal_weighted_rms"] / thresholds[anchor].internal_weighted_rms_q995,
            "heldout_ratio": probes[anchor]["heldout_abs_residual_m"] / thresholds[anchor].heldout_abs_residual_m_q995,
            "candidate": anchor in candidates,
        })
    if not candidates:
        return Attribution("CONSISTENT_NO_EXCLUSION", "no_loo_candidate", candidates, "", probes, evidence)

    internal_best = unique_extreme({a: float(evidence[a]["internal_ratio"]) for a in candidates}, minimum=True)
    heldout_best = unique_extreme({a: float(evidence[a]["heldout_ratio"]) for a in candidates}, minimum=False)
    saturated_temporal = {
        a: float(evidence[a]["temporal_risk"])
        for a in v0.ANCHOR_IDS if float(evidence[a]["temporal_risk"]) >= 1.0 - 1e-12
    }
    temporal_best = unique_extreme(saturated_temporal, minimum=False) if len(saturated_temporal) == 1 else ""
    if internal_best and internal_best == temporal_best:
        return Attribution(
            "IDENTIFIABLE_TEMPORAL_LOO", "unique_internal_best_agrees_with_unique_q995_temporal_risk",
            candidates, internal_best, probes, evidence,
        )
    history_ready = all(bool(evidence[a]["history_ready"]) for a in v0.ANCHOR_IDS)
    if history_ready and internal_best and internal_best == heldout_best:
        return Attribution(
            "IDENTIFIABLE_RESIDUAL_DOMINANCE", "unique_internal_best_agrees_with_unique_heldout_best_after_history_warmup",
            candidates, internal_best, probes, evidence,
        )
    return Attribution(
        "AMBIGUOUS", "loo_candidates_lack_independent_agreement",
        candidates, "", probes, evidence,
    )


def bootstrap_reference(corrected, calibrations, attribution, previous_reference, config):
    if attribution.status in IDENTIFIABLE:
        result = attribution.probes[attribution.excluded]["result"]
        evidence = {a: (0.0 if a == attribution.excluded else 1.0) for a in corrected}
        return (result.x_m, result.y_m), "V02_IDENTIFIABLE_EXCLUDE_ONE", evidence
    if attribution.status == "CONSISTENT_NO_EXCLUSION":
        variances = {a: calibrations[a].r_base_m2 for a in corrected}
        result = v1.solve(corrected, variances, previous_reference, config)
        if result.valid:
            return (result.x_m, result.y_m), "V02_ALL_FOUR_CONSISTENT", {a: 1.0 for a in corrected}
        return None, "V02_BOOTSTRAP_SOLVER_FAILURE", {a: 0.5 for a in corrected}
    mode = "V02_AMBIGUOUS" if attribution.status == "AMBIGUOUS" else "V02_INSUFFICIENT_DATA"
    return None, mode, {a: 0.5 for a in corrected}


def replay_m5(frames, calibrations, loo_thresholds, config):
    per_frame: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    tag_z = float(config["measurement_model"]["tag_z_m"])
    stale_factor = float(config["state_machine"]["stale_factor_of_anchor_period"])

    for point in v0.EVALUATION_POINTS:
        point_frames = sorted(
            [f for f in frames if f["point_id"] == point and v0.eligible_evaluation_frame(f)],
            key=v0.parse_frame_time,
        )
        health = RangeHealthV02(
            calibrations, state_config(config),
            int(config["feature_mapping"]["mad_window"]),
            int(config["feature_mapping"]["mad_min_history"]),
        )
        reference = v0.initial_xy(config)
        trusted_reference = None
        has_formal_output = False
        conflict_anchor = ""
        conflict_count = 0
        tx, ty = GROUND_TRUTH[point]

        for frame_index, frame in enumerate(point_frames, start=1):
            frame_time = v0.parse_frame_time(frame)
            raw = v0.frame_measurements(frame)
            anchor_times = v0.frame_anchor_times(frame)
            corrected = {a: z - calibrations[a].offset_m for a, z in raw.items()}
            reference_before = reference
            trusted_before = trusted_reference
            raw_attribution = assess_attribution(
                corrected, calibrations, loo_thresholds, reference_before, health, config,
            )
            isolated_before = {a for a in v0.ANCHOR_IDS if health.states[a].state == ISOLATED}
            attribution = raw_attribution
            if (
                isolated_before
                and raw_attribution.status in IDENTIFIABLE
                and raw_attribution.excluded not in isolated_before
            ):
                if conflict_anchor == raw_attribution.excluded:
                    conflict_count += 1
                else:
                    conflict_anchor = raw_attribution.excluded
                    conflict_count = 1
                attribution = Attribution(
                    "AMBIGUOUS_CHAIN_CONFLICT",
                    "same_loo_chain_is_not_independent_replacement_evidence",
                    raw_attribution.candidates,
                    "",
                    raw_attribution.probes,
                    raw_attribution.evidence,
                )
            else:
                conflict_anchor = ""
                conflict_count = 0
            bootstrap_active = not has_formal_output
            bootstrap_mode = "NOT_APPLICABLE"
            state_evidence = {a: None for a in corrected}
            if bootstrap_active:
                bootstrap_xy, bootstrap_mode, state_evidence = bootstrap_reference(
                    corrected, calibrations, attribution, reference_before, config,
                )
                if bootstrap_xy is not None:
                    reference = bootstrap_xy
            elif attribution.status in IDENTIFIABLE and attribution.excluded in isolated_before:
                state_evidence = {
                    a: (0.0 if a == attribution.excluded else 1.0) for a in corrected
                }

            predicted = {a: geometric_range(reference[0], reference[1], a, tag_z) for a in v0.ANCHOR_IDS}
            previews = {
                a: health.preview(a, anchor_times[a], raw[a], predicted[a]) for a in raw
            }
            target = attribution.excluded if attribution.status in IDENTIFIABLE else ""
            # A Health-only residual can be contaminated by the current position.
            # A new hard isolation therefore always needs the causal attribution gate.
            permitted_new = target

            observations = {}
            unavailable = {}
            for anchor in v0.ANCHOR_IDS:
                if anchor in previews:
                    allow = anchor in isolated_before or anchor == permitted_new
                    observations[anchor] = health.commit(
                        previews[anchor],
                        state_health_override=state_evidence.get(anchor),
                        allow_hard_isolation=allow,
                        evidence_label="BOOTSTRAP_LOO_EVIDENCE" if bootstrap_active else "CONFIRMED_LOO_EVIDENCE",
                    )
                else:
                    unavailable[anchor] = health.mark_missing(anchor, frame_time, stale_factor)

            used = {a: corrected[a] for a in corrected if health.states[a].state == NORMAL}
            variances = {a: observations[a].r_eff_m2 for a in used}
            result = v1.solve(used, variances, reference, config) if len(used) >= 3 else None
            if result is not None and result.valid:
                output_type = "MEASUREMENT_UPDATE"
                reason_code = "TRUSTED_NORMAL_ANCHORS"
                has_formal_output = True
                reference = (result.x_m, result.y_m)
                trusted_reference = reference
                x_m, y_m = result.x_m, result.y_m
                error = math.hypot(x_m - tx, y_m - ty)
                rank, condition, failure_reason = result.jacobian_rank, result.jacobian_condition, result.reason
            else:
                output_type = "NO_TRUSTED_SOLUTION"
                if bootstrap_active and attribution.status == "AMBIGUOUS":
                    reason_code = "AMBIGUOUS_LOO"
                elif bootstrap_active and attribution.status == "INSUFFICIENT_DATA":
                    reason_code = "INSUFFICIENT_ATTRIBUTION_DATA"
                elif not has_formal_output:
                    reason_code = "WARMUP_RECOVERY"
                elif len(used) < 3:
                    reason_code = "INSUFFICIENT_NORMAL_ANCHORS"
                else:
                    reason_code = "SOLVER_FAILURE"
                x_m = y_m = error = ""
                rank = result.jacobian_rank if result is not None else 0
                condition = result.jacobian_condition if result is not None else math.inf
                failure_reason = result.reason if result is not None else reason_code.lower()

            isolated_after = {a for a in v0.ANCHOR_IDS if health.states[a].state == ISOLATED}
            blocked = sum(
                "HARD_ISOLATION_BLOCKED_AMBIGUOUS_CHAIN" in observations[a].state_update.reset_reason
                for a in observations
            )
            per_frame.append({
                "point_id": point,
                "split": "CALIBRATION_DEVELOPMENT" if point in v0.CALIBRATION_POINTS else "DEVELOPMENT_HOLDOUT_NOT_BLIND",
                "point_frame_index": frame_index,
                "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                "frame_time": frame["frame_time"],
                "strict_complete": frame["strict_complete"],
                "boundary_evidence": frame["boundary_evidence"],
                "method": M5,
                "valid": int(output_type == "MEASUREMENT_UPDATE"),
                "output_type": output_type,
                "reason_code": reason_code,
                "x_m": x_m,
                "y_m": y_m,
                "error_m": error,
                "anchors_observed": ";".join(sorted(corrected)),
                "anchors_used": ";".join(sorted(used)),
                "anchor_count_used": len(used),
                "anchors_isolated_before": ";".join(sorted(isolated_before)),
                "anchors_isolated_after": ";".join(sorted(isolated_after)),
                "hard_isolation_blocked_count": blocked,
                "conflict_anchor": conflict_anchor,
                "conflict_count": conflict_count,
                "jacobian_rank": rank,
                "jacobian_condition": condition,
                "failure_reason": failure_reason,
                "bootstrap_mode": bootstrap_mode,
                "attribution_status": attribution.status,
                "attribution_reason": attribution.reason,
                "raw_attribution_status": raw_attribution.status,
                "raw_loo_excluded": raw_attribution.excluded,
                "loo_candidates": ";".join(attribution.candidates),
                "loo_excluded": attribution.excluded,
                "reference_before_x_m": reference_before[0],
                "reference_before_y_m": reference_before[1],
                "reference_after_x_m": reference[0],
                "reference_after_y_m": reference[1],
                "trusted_reference_before_x_m": "" if trusted_before is None else trusted_before[0],
                "trusted_reference_before_y_m": "" if trusted_before is None else trusted_before[1],
                "trusted_reference_after_x_m": "" if trusted_reference is None else trusted_reference[0],
                "trusted_reference_after_y_m": "" if trusted_reference is None else trusted_reference[1],
                "reference_kind": "TRUSTED_FORMAL" if trusted_reference is not None else "BOOTSTRAP_REFERENCE_ONLY",
            })

            for anchor in v0.ANCHOR_IDS:
                if anchor in observations:
                    obs = observations[anchor]
                    update = obs.state_update
                    index = v0.ANCHOR_IDS.index(anchor) + 1
                    availability, age = "AVAILABLE", 0.0
                    values = {
                        "source_row": frame[f"bs{index}_source_row"],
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
                        "history_count_before": obs.history_count_before,
                    }
                else:
                    availability, age, update = unavailable[anchor]
                    values = {key: "" for key in (
                        "source_row", "raw_range_m", "corrected_range_m", "innovation_abs_m",
                        "mad_score", "jump_abs_m", "r_innov", "r_mad", "r_jump", "health",
                        "r_eff_m2", "r_multiplier", "history_count_before",
                    )}
                ev = raw_attribution.evidence.get(anchor, {})
                diagnostics.append({
                    "point_id": point,
                    "point_frame_index": frame_index,
                    "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                    "frame_time": frame["frame_time"],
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
                    "state_evidence": (
                        "BOOTSTRAP_LOO" if bootstrap_active and state_evidence.get(anchor) is not None
                        else "CONFIRMED_LOO" if state_evidence.get(anchor) is not None
                        else "HEALTH"
                    ),
                    "hard_isolation_permitted": int(anchor in isolated_before or anchor == permitted_new),
                    "participated": int(anchor in used),
                    "actual_anchor_set": ";".join(sorted(used)),
                    "output_type": output_type,
                    "reason_code": reason_code,
                    "position_error_m": error,
                    "attribution_status": attribution.status,
                    "attribution_reason": attribution.reason,
                    "raw_attribution_status": raw_attribution.status,
                    "raw_loo_excluded": raw_attribution.excluded,
                    "loo_candidates": ";".join(attribution.candidates),
                    "loo_excluded": attribution.excluded,
                    "loo_candidate": int(bool(ev.get("candidate", False))),
                    "loo_internal_ratio": ev.get("internal_ratio", ""),
                    "loo_heldout_ratio": ev.get("heldout_ratio", ""),
                    "temporal_risk": ev.get("temporal_risk", ""),
                })
    return per_frame, diagnostics


def normalize_saved_v01(rows):
    return [dict(row) for row in rows]


def metrics(values: list[float]) -> dict[str, float]:
    if not values:
        return {k: math.nan for k in ("rmse_m", "median_m", "p95_m", "p99_m", "max_m")}
    return {
        "rmse_m": math.sqrt(statistics.fmean(x * x for x in values)),
        "median_m": statistics.median(values),
        "p95_m": float(np.quantile(values, 0.95)),
        "p99_m": float(np.quantile(values, 0.99)),
        "max_m": max(values),
    }


def summarize(rows):
    output = []
    for point in (*v0.EVALUATION_POINTS, "ALL"):
        selected = rows if point == "ALL" else [r for r in rows if r["point_id"] == point]
        opportunities = {(r["point_id"], str(r["candidate_cycle_id"])) for r in selected}
        valid_sets = {
            method: {(r["point_id"], str(r["candidate_cycle_id"])) for r in selected if r["method"] == method and int(r["valid"]) == 1}
            for method in METHODS
        }
        common = set.intersection(*(valid_sets[m] for m in METHODS)) if opportunities else set()
        for method in METHODS:
            method_rows = [r for r in selected if r["method"] == method]
            valid = [r for r in method_rows if int(r["valid"]) == 1]
            common_errors = [float(r["error_m"]) for r in valid if (r["point_id"], str(r["candidate_cycle_id"])) in common]
            base = {
                "point_id": point,
                "method": method,
                "total_expected_opportunities": len(opportunities),
                "measurement_updates": len(valid),
                "measurement_success_rate": len(valid) / len(opportunities) if opportunities else math.nan,
                "no_trusted_solution_count": sum(r.get("output_type") == "NO_TRUSTED_SOLUTION" for r in method_rows),
                "no_trusted_solution_rate": sum(r.get("output_type") == "NO_TRUSTED_SOLUTION" for r in method_rows) / len(opportunities) if opportunities else math.nan,
                "prediction_only_count": sum(r.get("output_type") == "PREDICTION_ONLY" for r in method_rows),
                "prediction_only_rate": sum(r.get("output_type") == "PREDICTION_ONLY" for r in method_rows) / len(opportunities) if opportunities else math.nan,
                "common_valid_frames": len(common),
                "site_a_status": "DEVELOPMENT_NOT_BLIND",
            }
            output.append({**base, "metric_scope": "method_valid", **metrics([float(r["error_m"]) for r in valid])})
            output.append({**base, "metric_scope": "common_valid", **metrics(common_errors)})
    return output


def risk_coverage(rows):
    output = []
    for point in (*v0.EVALUATION_POINTS, "ALL"):
        selected = rows if point == "ALL" else [r for r in rows if r["point_id"] == point]
        opportunities = len({(r["point_id"], str(r["candidate_cycle_id"])) for r in selected})
        for method in METHODS:
            method_rows = [r for r in selected if r["method"] == method]
            errors = [float(r["error_m"]) for r in method_rows if int(r["valid"]) == 1]
            output.append({
                "point_id": point,
                "method": method,
                "total_opportunities": opportunities,
                "measurement_update_count": len(errors),
                "measurement_update_rate": len(errors) / opportunities if opportunities else math.nan,
                "no_trusted_solution_count": sum(r.get("output_type") == "NO_TRUSTED_SOLUTION" for r in method_rows),
                "rejected_rate": 1.0 - len(errors) / opportunities if opportunities else math.nan,
                "error_gt_0_1m_count": sum(e > 0.1 for e in errors),
                "error_gt_0_1m_opportunity_rate": sum(e > 0.1 for e in errors) / opportunities if opportunities else math.nan,
                "error_gt_0_5m_count": sum(e > 0.5 for e in errors),
                "error_gt_0_5m_opportunity_rate": sum(e > 0.5 for e in errors) / opportunities if opportunities else math.nan,
                "error_gt_1m_count": sum(e > 1.0 for e in errors),
                "error_gt_1m_opportunity_rate": sum(e > 1.0 for e in errors) / opportunities if opportunities else math.nan,
                "development_truth_used_for_evaluation_only": 1,
            })
    return output


def verify_saved_m4(replayed, saved_rows):
    saved = {(r["point_id"], r["point_frame_index"]): r for r in saved_rows if r["method"] == v1.M4}
    if len(saved) != len(replayed):
        raise AssertionError("M4 saved/replay row count mismatch")
    max_delta = 0.0
    for row in replayed:
        target = saved[(row["point_id"], str(row["point_frame_index"]))]
        if int(row["valid"]) != int(target["valid"]):
            raise AssertionError("M4 validity changed")
        for field in ("x_m", "y_m", "error_m"):
            if row[field] != "" and target[field] != "":
                max_delta = max(max_delta, abs(float(row[field]) - float(target[field])))
    if max_delta > 1e-12:
        raise AssertionError(f"M4 numeric reproduction changed: {max_delta}")
    return {"rows": len(replayed), "max_abs_numeric_delta": max_delta, "status": "PASS"}


def build_p8_loo_trace(frames, calibrations, thresholds, config, saved_v01, saved_m4_diag):
    frame_rows = {
        int(r["point_frame_index"]): r for r in saved_v01
        if r["point_id"] == "P8" and r["method"] == v1.M4
    }
    anchor_rows = {
        (int(r["point_frame_index"]), r["anchor_id"]): r for r in saved_m4_diag
        if r["point_id"] == "P8"
    }
    p8_frames = sorted(
        [f for f in frames if f["point_id"] == "P8" and v0.eligible_evaluation_frame(f)],
        key=v0.parse_frame_time,
    )[:38]
    tx, ty = GROUND_TRUTH["P8"]
    tag_z = float(config["measurement_model"]["tag_z_m"])
    output = []
    for index, frame in enumerate(p8_frames, start=1):
        original = frame_rows[index]
        reference = (float(original["reference_before_x_m"]), float(original["reference_before_y_m"]))
        raw = v0.frame_measurements(frame)
        corrected = {a: z - calibrations[a].offset_m for a, z in raw.items()}
        probes = v1.loo_metrics(corrected, calibrations, reference, config)
        margins = {
            a: min(
                1.0 - item["internal_weighted_rms"] / thresholds[a].internal_weighted_rms_q995,
                item["heldout_abs_residual_m"] / thresholds[a].heldout_abs_residual_m_q995 - 1.0,
            )
            for a, item in probes.items()
        }
        ordered_margins = sorted(margins.values(), reverse=True)
        solutions = {a: (item["result"].x_m, item["result"].y_m) for a, item in probes.items()}
        for excluded in v0.ANCHOR_IDS:
            if excluded not in probes:
                output.append({
                    "point_id": "P8",
                    "point_frame_index": index,
                    "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                    "frame_time": frame["frame_time"],
                    "strict_complete": frame["strict_complete"],
                    "boundary_evidence": frame["boundary_evidence"],
                    "source_rows": frame["source_rows"],
                    "excluded_anchor": excluded,
                    "included_anchors": ";".join(a for a in v0.ANCHOR_IDS if a != excluded),
                    "candidate_available": 0,
                    "unavailable_reason": "fewer_than_four_fresh_ranges",
                    "original_scalar_score_defined": 0,
                    "original_bootstrap_mode": original["bootstrap_mode"],
                    "original_loo_candidates": original["loo_candidates"],
                    "original_loo_excluded": original["loo_excluded"],
                    "original_reason_code": original["reason_code"],
                })
                continue
            item = probes[excluded]
            result = item["result"]
            included = [a for a in v0.ANCHOR_IDS if a != excluded]
            distances = [
                math.hypot(result.x_m - solutions[a][0], result.y_m - solutions[a][1])
                for a in v0.ANCHOR_IDS if a != excluded
            ]
            predicted_heldout = geometric_range(result.x_m, result.y_m, excluded, tag_z)
            history = anchor_rows[(index, excluded)]
            row = {
                "point_id": "P8",
                "point_frame_index": index,
                "candidate_cycle_id": frame["reconstructed_candidate_cycle_id"],
                "frame_time": frame["frame_time"],
                "strict_complete": frame["strict_complete"],
                "boundary_evidence": frame["boundary_evidence"],
                "source_rows": frame["source_rows"],
                "excluded_anchor": excluded,
                "included_anchors": ";".join(included),
                "candidate_available": 1,
                "unavailable_reason": "",
                "solution_x_m": result.x_m,
                "solution_y_m": result.y_m,
                "solution_offline_truth_error_m_not_used": math.hypot(result.x_m - tx, result.y_m - ty),
                "jacobian_rank": result.jacobian_rank,
                "jacobian_condition": result.jacobian_condition,
                "internal_weighted_rms": item["internal_weighted_rms"],
                "internal_q995": thresholds[excluded].internal_weighted_rms_q995,
                "internal_ratio": item["internal_weighted_rms"] / thresholds[excluded].internal_weighted_rms_q995,
                "heldout_predicted_range_m": predicted_heldout,
                "heldout_observed_corrected_range_m": corrected[excluded],
                "heldout_signed_residual_m": predicted_heldout - corrected[excluded],
                "heldout_abs_residual_m": item["heldout_abs_residual_m"],
                "heldout_q995_m": thresholds[excluded].heldout_abs_residual_m_q995,
                "heldout_ratio": item["heldout_abs_residual_m"] / thresholds[excluded].heldout_abs_residual_m_q995,
                "v01_rule_candidate_pass_recomputed": int(
                    item["internal_weighted_rms"] <= thresholds[excluded].internal_weighted_rms_q995
                    and item["heldout_abs_residual_m"] > thresholds[excluded].heldout_abs_residual_m_q995
                ),
                "v01_logged_candidate_during_bootstrap": int(excluded in original["loo_candidates"].split(";")),
                "diagnostic_margin_not_original_score": margins[excluded],
                "diagnostic_margin_gap_to_next": margins[excluded] - max(m for a, m in margins.items() if a != excluded),
                "original_scalar_score_defined": 0,
                "candidate_solution_mean_distance_m": statistics.fmean(distances),
                "candidate_solution_max_distance_m": max(distances),
                "reference_before_x_m": reference[0],
                "reference_before_y_m": reference[1],
                "original_bootstrap_mode": original["bootstrap_mode"],
                "original_loo_candidates": original["loo_candidates"],
                "original_loo_excluded": original["loo_excluded"],
                "original_reason_code": original["reason_code"],
                "history_r_innov": history["r_innov"],
                "history_r_mad": history["r_mad"],
                "history_r_jump": history["r_jump"],
                "history_health": history["health"],
                "history_state_before": history["state_before"],
                "history_state_after": history["state_after"],
            }
            for anchor in v0.ANCHOR_IDS:
                pred = geometric_range(result.x_m, result.y_m, anchor, tag_z)
                row[f"{anchor.lower()}_raw_range_m"] = raw[anchor]
                row[f"{anchor.lower()}_corrected_range_m"] = corrected[anchor]
                row[f"{anchor.lower()}_solution_residual_m"] = pred - corrected[anchor]
                row[f"{anchor.lower()}_source_row"] = frame[f"bs{v0.ANCHOR_IDS.index(anchor) + 1}_source_row"]
            row["frame_best_diagnostic_margin"] = ordered_margins[0]
            row["frame_second_diagnostic_margin"] = ordered_margins[1]
            output.append(row)
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", type=Path, default=PARENT)
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args()
    config = yaml.safe_load((args.parent / "range_health_dev.yaml").read_text(encoding="utf-8"))
    frames = v0.load_frames(args.parent)
    calibrations = v0.fit_calibration(frames, config)
    thresholds = v1.fit_loo_thresholds(frames, calibrations, config)

    v0_rows, _ = v0.replay(frames, calibrations, config)
    v0_check = v1.verify_v0_reproduction(v0_rows, args.parent / "ablation_per_frame.csv")
    m4_rows, _ = v1.replay_m4(frames, calibrations, thresholds, config)
    saved_v01 = read_csv(args.parent / "v0_1" / "D_逐帧消融结果.csv")
    saved_m4_diag = read_csv(args.parent / "v0_1" / "M4_逐站诊断.csv")
    m4_check = verify_saved_m4(m4_rows, saved_v01)
    m5_rows, diagnostics = replay_m5(frames, calibrations, thresholds, config)

    combined = normalize_saved_v01(saved_v01) + m5_rows
    combined.sort(key=lambda r: (v0.parse_frame_time(r), str(r["point_id"]), METHODS.index(r["method"])))
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "E_六方法逐帧结果.csv", combined)
    write_csv(args.output / "E_六方法逐点消融.csv", summarize(combined))
    write_csv(args.output / "E_风险覆盖率明细.csv", risk_coverage(combined))
    write_csv(args.output / "M5_逐站诊断.csv", diagnostics)
    write_csv(
        args.output / "A_LOO逐帧候选评分.csv",
        build_p8_loo_trace(frames, calibrations, thresholds, config, saved_v01, saved_m4_diag),
    )
    (args.output / "复现一致性.json").write_text(
        json.dumps({"m0_m3": v0_check, "m4": m4_check, "m5_rows": len(m5_rows)}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"m0_m3": v0_check, "m4": m4_check, "m5_rows": len(m5_rows)}, indent=2))


if __name__ == "__main__":
    main()
