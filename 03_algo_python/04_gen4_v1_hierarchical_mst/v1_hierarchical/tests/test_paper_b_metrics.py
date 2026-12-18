"""小型手算案例。标签只传入评价器，测量与结果是预先构造的独立输入。"""
import csv
import io
import math
from dataclasses import replace

import pytest

from v1_hierarchical.model import Attempt, Measurement
from v1_hierarchical.paper_b_metrics import PAPER_METHODS, aggregate_trials, evaluate_paper_b


def experiment(n=6):
    attempts = [
        Attempt(str(i), float(i), (Measurement("BS1", 1, 2*i, i, 3.5),
                                   Measurement("BS2", 1, 2*i+1, i, 4.0)))
        for i in range(n)
    ]
    rows = [dict(method=m, attempt_id=a.attempt_id, x_m=0, y_m=0, output_type="VALID_ABS",
                 n_submitted=0) for m in PAPER_METHODS for a in attempts]
    diagnostics = [dict(method=r["method"], attempt_id=r["attempt_id"], anchor_id=anchor,
                        state="NORMAL", submitted=False) for r in rows for anchor in ("BS1", "BS2")]
    truth = {a.attempt_id: dict(gt_eligible=True, gt_x_m=0, gt_y_m=0) for a in attempts}
    trial = dict(round_id="R1", trial_id="T1", condition="A", start_s=0, end_s=n,
                 reference_ranges_m={"BS1": 3})
    settings = dict(session_id="S1", layout_id="L", trials=[trial], tolerance_m=5,
                    min_available_anchors=2, severe_event_types=["STOP_TX"], events_exhaustive=True,
                    corridor_direction_xy=[0, 3], bias_threshold_m=.5, min_bias_samples=3,
                    max_sample_gap_s=1.5, min_dropout_s=2)
    return dict(attempts=attempts, raw_attempts=attempts[:], rows=rows, diagnostics=diagnostics,
                truth=truth, events=[], settings=settings, prior_mode="gen4_prior")


def event(**kw):
    return dict(dict(event_id="E", event_type="stop_tx", session_id="S1", round_id="R1",
                     anchor_id="BS1", start_s=0, end_s=3, aligned_time_uncert_ms=0), **kw)


def summary(data, method="B0", phenomenon="ALL"):
    return next(r for r in evaluate_paper_b(**data)["trial_metrics.csv"]
                if r["method"] == method and r["phenomenon"] == phenomenon)


def test_denominators_and_uncertainty():
    case = experiment(5)
    case["rows"][0].update(x_m=-3, y_m=-4)
    case["rows"][1].update(x_m=6, y_m=0)
    case["rows"][2].update(x_m=999)
    case["rows"][3].update(output_type="PREDICTED_ONLY")
    case["rows"][4].update(x_m=math.inf)
    del case["truth"]["2"]
    case["events"] = [event()]
    r = summary(case)
    assert (r["scheduled_count"], r["common_valid_count"], r["common_scored_count"]) == (5, 3, 2)
    assert (r["gt_available_count"], r["gt_scored_count"], r["valid_count"]) == (4, 2, 3)
    assert r["common_rmse_m"] == pytest.approx(math.sqrt(30.5))
    assert r["along_abs_p95_m"] == pytest.approx(3.8)
    assert r["cross_abs_p95_m"] == pytest.approx(5.85)
    assert r["valid_rate"] == .6 and math.isnan(r["pass_rate"])
    assert (r["pass_count"], r["pass_decidable_count"], r["pass_unknown_count"]) == (1, 4, 1)
    assert (r["pass_rate_lower"], r["pass_rate_upper"]) == (.2, .4)
    assert r["severe_failure_count"] == 3 and math.isnan(r["erroneous_valid_rate"])
    assert (r["erroneous_valid_rate_lower"], r["erroneous_valid_rate_upper"]) == (1/3, 2/3)
    case["truth"]["2"] = dict(gt_eligible=True, gt_x_m=999, gt_y_m=0)
    assert summary(case)["pass_rate"] == .4
    assert summary(case)["erroneous_valid_rate"] == 1/3


def test_scheduled_missing_unplanned_and_empty_intersection():
    case = experiment(3)
    case["settings"]["schedule"] = [dict(attempt_id=str(i), timestamp_s=t)
                                    for i, t in [(0, 0), (1, 1), (99, 2)]]
    case["rows"].pop(0)
    case["rows"][-2]["output_type"] = "INVALID"
    r = summary(case)
    assert r["recorded_count"] == 2 and r["missing_output_count"] == 2
    assert r["valid_rate"] == 1/3 and r["pass_rate"] == 1/3
    assert r["common_valid_count"] == 0 and math.isnan(r["common_rmse_m"])
    assert {r["status"] for r in evaluate_paper_b(**case)["schedule_audit.csv"]} == {
        "matched", "unrecorded", "unplanned"}
    case["settings"]["schedule"].append(dict(attempt_id="0", timestamp_s=0))
    with pytest.raises(ValueError, match="planned"):
        evaluate_paper_b(**case)


def test_healthy_exposure_uses_isolation_not_submission_and_f_is_common():
    case = experiment(3)
    case["rows"][0]["output_type"] = "INVALID"
    case["diagnostics"][1]["state"] = "ISOLATED"
    case["attempts"][1] = replace(case["attempts"][1], measurements=())
    case["attempts"][2] = replace(case["attempts"][2], measurements=case["attempts"][2].measurements[:1])
    r = summary(case)
    assert r["frame_rejection_count"] == 1
    assert (r["healthy_exposure_count"], r["healthy_isolated_count"]) == (3, 1)
    assert r["healthy_false_isolation_rate"] == 1/3
    assert r["severe_failure_count"] == 1
    case["rows"][-1]["n_submitted"] = 4
    assert summary(case, "H2")["severe_failure_count"] == 1
    case["settings"]["events_exhaustive"] = False
    assert math.isnan(summary(case)["healthy_false_isolation_rate"])


@pytest.mark.parametrize(("values", "expected"), [
    ([3.5, 3.5, 3.5], "persistent_bias"), ([2, 2, 2], "persistent_bias"),
    ([None, None, None], "complete_dropout"), ([3.5, None, 3.5], "intermittent_mixed"),
    ([2, 4, 4], "intermittent_mixed"), ([3, 3, 3], "undetermined"),
])
def test_phenomena_use_raw_acquisition_not_release_or_event_name(values, expected):
    case = experiment()
    case["events"] = [event()]
    for i, value in enumerate(values):
        a = case["raw_attempts"][i]
        sample, other = a.measurements
        readings = (other,) if value is None else (replace(sample, range_m=value), other)
        case["raw_attempts"][i] = replace(a, measurements=readings)
        case["attempts"][i] = replace(a, measurements=())
    assert summary(case, phenomenon=expected)["scheduled_count"] == 3
    assert evaluate_paper_b(**case)["event_recovery.csv"][0]["phenomenon"] == expected


def test_missing_capture_is_not_proof_of_dropout_and_unknown_reference_is_not_bias():
    case = experiment()
    case["events"] = [event()]
    del case["settings"]["trials"][0]["reference_ranges_m"]
    assert summary(case, phenomenon="undetermined")["scheduled_count"] == 3
    case["raw_attempts"] = [replace(a, measurements=()) for a in case["attempts"]]
    assert summary(case, phenomenon="undetermined")["scheduled_count"] == 3


def test_recovery_confirmation_censoring_and_reset_are_separate():
    case = experiment()
    case["events"] = [event()]
    states = [d for d in case["diagnostics"] if d["method"] == "H2" and d["anchor_id"] == "BS1"]
    states[2].update(state="ISOLATED")
    states[3].update(state="PROBATION")
    states[4].update(regular_recovery=True)
    r = summary(case, "H2")
    assert (r["regular_recovery_s"], r["error_recovery_s"]) == (1, 2)
    assert r["regular_recovery_count"] == 1 and r["watchdog_reset_count"] == 0
    states[3].update(watchdog_reset_anchor=True)
    case["rows"][-3].update(watchdog_status="reference_reset", output_type="PREDICTED_ONLY")
    r = summary(case, "H2")
    assert math.isnan(r["regular_recovery_s"]) and math.isnan(r["error_recovery_s"])
    assert r["regular_recovery_censored_count"] == 1 and r["error_recovery_censored_count"] == 1
    assert r["watchdog_reset_count"] == r["watchdog_reset_anchor_count"] == 1
    case["events"] = [event(end_s=None)]
    assert summary(case, "H2")["error_recovery_censored_count"] == 1


def test_boundary_breaks_consecutive_run_and_uncertain_health_is_excluded():
    case = experiment()
    case["events"] = [event(aligned_time_uncert_ms=100)]
    r = summary(case)
    assert r["healthy_exposure_count"] == 8
    assert r["severe_failure_count"] == 2
    assert r["error_recovery_censored_count"] == 1


def test_cross_session_equal_weight_and_duplicate_defense():
    short, long = experiment(1), experiment(8)
    short["rows"][0]["output_type"] = "INVALID"
    long["settings"]["session_id"] = "S2"
    rows = [r for run in (short, long) for r in evaluate_paper_b(**run)["trial_metrics.csv"]]
    a = next(r for r in aggregate_trials(rows) if r["metric"] == "valid_rate")
    assert (a["minimum"], a["maximum"], a["mean"], a["median"], a["valid_trial_count"]) == (0, 1, .5, .5, 2)
    with pytest.raises(ValueError, match="Duplicate"):
        aggregate_trials(rows + rows)
    with pytest.raises(ValueError, match="prior"):
        aggregate_trials([rows[0], dict(rows[1], prior_mode="pure_snapshot")])
    with pytest.raises(ValueError, match="mechanism_oracle_only"):
        aggregate_trials([dict(rows[0], mechanism_oracle_only="True")])


def test_csv_aggregation_rejects_incomplete_method_set_and_relabelled_input():
    case = experiment()
    case["settings"]["source_input_hash"] = "f"*64
    rows = evaluate_paper_b(**case)["trial_metrics.csv"]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    parsed = list(csv.DictReader(io.StringIO(stream.getvalue())))
    assert aggregate_trials(parsed)[0]["trial_count"] == 1
    with pytest.raises(ValueError, match="five"):
        aggregate_trials(parsed[:-1])
    with pytest.raises(ValueError, match="overlapping"):
        aggregate_trials(parsed + [dict(r, session_id="copy") for r in parsed])
    amended = [dict(r, session_id="other", source_input_hash="a"*64) for r in parsed]
    assert aggregate_trials(parsed + amended)[0]["trial_count"] == 2


def test_trial_boundary_does_not_borrow_measurements_or_recovery():
    case = experiment()
    first = case["settings"]["trials"][0]
    first["end_s"] = 3
    case["settings"]["trials"].append(dict(first, trial_id="T2", round_id="R2", start_s=3, end_s=6))
    case["events"] = [event(end_s=2)]
    # Fresh at decision time, but sampled before round 2. Do not count as a healthy exposure.
    case["attempts"][3] = replace(case["attempts"][3], measurements=case["attempts"][2].measurements)
    results = evaluate_paper_b(**case)
    rows = [r for r in results["trial_metrics.csv"] if r["method"] == "B0" and r["phenomenon"] == "ALL"]
    assert rows[0]["error_recovery_censored_count"] == 1
    assert rows[1]["healthy_exposure_count"] == 4
    rate = next(r for r in results["trial_summary.csv"] if r["metric"] == "error_recovery_s")
    assert (rate["valid_trial_count"], rate["censored_trial_count"], rate["censored_event_count"]) == (0, 1, 1)


def test_missing_diagnostic_does_not_shrink_healthy_denominator():
    case = experiment(1)
    case["diagnostics"].pop(0)
    row = summary(case)
    assert row["healthy_exposure_count"] == 2 and row["diagnostic_missing_count"] == 1
    assert math.isnan(row["healthy_false_isolation_rate"])


@pytest.mark.parametrize(("key", "value"), [
    ("corridor_direction_xy", [0, 0]), ("tolerance_m", -1), ("max_sample_gap_s", 0),
    ("events_exhaustive", 1), ("min_bias_samples", 1), ("min_dropout_s", 0),
    ("severe_event_types", ["made_up"]), ("min_available_anchors", 5),
])
def test_invalid_settings_rejected(key, value):
    case = experiment()
    case["settings"][key] = value
    with pytest.raises(ValueError):
        evaluate_paper_b(**case)


def test_no_method_inference_and_no_oracle():
    case = experiment()
    case["rows"][0]["mechanism_oracle_only"] = True
    with pytest.raises(ValueError, match="mechanism_oracle_only"):
        evaluate_paper_b(**case)
    case["rows"] = [r for r in case["rows"] if r["method"] != "B0"]
    with pytest.raises(ValueError, match="five"):
        evaluate_paper_b(**case)
