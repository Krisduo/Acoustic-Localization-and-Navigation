"""论文 B 专用离线评价。所有真值、事件及轮界在五组回放完成后才进入此模块。"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math

import numpy as np

from .evaluate import (
    NAN, _active, _boundary_windows, _corridor, _finite, _in_boundary,
    _mean, _number, _ratio, _rms,
)
from .event_csv import EVENT_TYPES

PAPER_METHODS = ("B0", "B1a", "H1", "H_hard", "H2")
_IDENTITY = ("session_id", "layout_id", "round_id", "trial_id", "condition", "method",
             "prior_mode", "mechanism_oracle_only", "schedule_scope", "policy_sha256",
             "source_input_hash", "trial_start_s", "trial_end_s")
EVENT_FIELDS = _IDENTITY + (
    "event_id", "anchor_id", "event_type", "start_s", "end_s", "aligned_time_uncert_ms",
    "phenomenon", "raw_sample_count", "usable_sample_count", "regular_recovery_s",
    "regular_recovery_status", "regular_recovery_censored", "error_recovery_s",
    "error_recovery_censored",
)
_METRICS = (
    "common_rmse_m", "along_abs_p95_m", "cross_abs_p95_m", "valid_rate",
    "pass_rate", "pass_rate_lower", "pass_rate_upper", "healthy_false_isolation_rate",
    "erroneous_valid_rate", "erroneous_valid_rate_lower", "erroneous_valid_rate_upper",
    "regular_recovery_s", "error_recovery_s", "watchdog_reset_count",
    "watchdog_reset_anchor_count", "regular_recovery_count", "frame_rejection_count",
)


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def _automatic(row):
    if str(row.get("mechanism_oracle_only", False)).lower() not in ("false", "0"):
        raise ValueError("mechanism_oracle_only results cannot enter paper comparisons")


def _validate(settings, events):
    _automatic(settings)
    if not all(_nonempty(settings.get(k)) for k in ("session_id", "layout_id")):
        raise ValueError("Required session_id and layout_id")
    if type(settings.get("events_exhaustive")) is not bool:
        raise ValueError("Declare events_exhaustive explicitly")
    for key in ("tolerance_m", "bias_threshold_m", "max_sample_gap_s", "min_dropout_s", "stale_s", "recovery_threshold_m"):
        if not _numeric(settings.get(key)) or settings[key] < 0 or (
                settings[key] == 0 and key not in ("tolerance_m", "recovery_threshold_m")):
            raise ValueError(f"Invalid {key}")
    for key, minimum in (("min_available_anchors", 0), ("min_bias_samples", 2), ("recovery_consecutive", 1)):
        if type(settings.get(key)) is not int or settings[key] < minimum:
            raise ValueError(f"Invalid {key}")
    kinds = settings.get("severe_event_types")
    if (settings["min_available_anchors"] > 4 or not isinstance(kinds, list)
            or not all(isinstance(k, str) and k.upper() in EVENT_TYPES for k in kinds)):
        raise ValueError("Invalid severe failure criteria")
    trials = settings.get("trials")
    if not isinstance(trials, list) or not trials:
        raise ValueError("Independent trials required")
    rounds, ids = {}, set()
    for trial in trials:
        if (not all(_nonempty(trial.get(k)) for k in ("round_id", "trial_id", "condition"))
                or trial["round_id"] in rounds or trial["trial_id"] in ids):
            raise ValueError("Missing or duplicate round/trial identity")
        rounds[trial["round_id"]] = trial
        ids.add(trial["trial_id"])
        if not all(_numeric(trial.get(k)) for k in ("start_s", "end_s")) or trial["end_s"] <= trial["start_s"]:
            raise ValueError("Invalid trial bounds")
        refs = trial.get("reference_ranges_m", {})
        if not isinstance(refs, dict) or any(not _numeric(v) or v <= 0 for v in refs.values()):
            raise ValueError("Invalid independent horizontal reference_ranges_m")
    ordered = sorted(trials, key=lambda t: t["start_s"])
    if any(a["end_s"] > b["start_s"] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("Overlapping independent trials")
    for e in events:
        trial = rounds.get(e["round_id"])
        if (e["session_id"] != settings["session_id"] or not trial or not _active(trial, e["start_s"])
                or (e["end_s"] is not None and not e["start_s"] <= e["end_s"] <= trial["end_s"])
                or any(e.get("round_" + k, trial[k]) != trial[k] for k in ("start_s", "end_s"))):
            raise ValueError("Event session, round or bounds disagree with trial manifest")
    return _corridor({"evaluation": settings})


def _schedule(settings, actual):
    """计划用 ID 对账，时间仅用于归轮与显示偏差。多余记录不进入计划分母。"""
    supplied = settings.get("schedule")
    planned = {}
    if supplied is None:
        planned = {k: a.timestamp_s for k, a in actual.items()}
    else:
        if not isinstance(supplied, list) or not supplied:
            raise ValueError("Explicit schedule cannot be empty")
        for entry in supplied:
            key = entry.get("attempt_id")
            if not _nonempty(key) or key in planned or not _numeric(entry.get("timestamp_s")):
                raise ValueError("Duplicate or invalid planned attempt")
            planned[key] = entry["timestamp_s"]
    audit = []
    for key in dict.fromkeys([*planned, *actual]):
        recorded = actual[key].timestamp_s if key in actual else NAN
        stamp = planned.get(key, recorded)
        trial = next((t for t in settings["trials"] if _active(t, stamp)), None)
        if supplied is not None and key in planned and not trial:
            raise ValueError("Planned epoch outside declared trials")
        if trial and key in actual and not _active(trial, recorded):
            raise ValueError("Planned and recorded epochs belong to different trials")
        audit.append(dict(session_id=settings["session_id"], trial_id=trial["trial_id"] if trial else "",
                          attempt_id=key, scheduled_s=planned.get(key, NAN), recorded_s=recorded,
                          in_denominator=key in planned and trial is not None,
                          status="unplanned" if key not in planned else "unrecorded" if key not in actual
                          else "recorded_only" if supplied is None else "matched"))
    audit.sort(key=lambda row: row["scheduled_s"] if row["in_denominator"] else math.inf)
    observed = [row["recorded_s"] for row in audit if row["status"] == "matched"]
    if any(a > b for a, b in zip(observed, observed[1:])):
        raise ValueError("Planned and recorded SOLVE orders disagree")
    return audit


def _usable(m):
    return (m.identity_valid and m.valid and m.boot_id > 0 and m.meas_id >= 0
            and math.isfinite(m.range_m) and m.range_m > 0)


def _classify(event, raw, trial, settings, windows):
    """按批前采集时间分类。仅同向、持续且有独立距离基准的偏差才归入有偏类。"""
    target = event["anchor_id"]
    selected = [m for m in raw if _active(event, m.timestamp_s) and _active(trial, m.timestamp_s)
                and not _in_boundary(m.timestamp_s, windows.get(target, ()))]
    samples = [m for m in selected if m.anchor_id == target]
    fresh = [m for m in samples if _usable(m)]
    counts = dict(raw_sample_count=len(samples), usable_sample_count=len(fresh))
    width = _number(event.get("aligned_time_uncert_ms")) / 1000
    start = event["start_s"] + width
    stop = (event["end_s"] - width if event["end_s"] is not None else trial["end_s"])
    gap = settings["max_sample_gap_s"]

    def continuous(items):
        stamps = [start, *sorted(m.timestamp_s for m in items), stop]
        return all(b - a <= gap for a, b in zip(stamps, stamps[1:]))

    category = "undetermined"
    if start < stop:
        if not fresh:
            # 只认观测到的全丢测。短窗、整段采集空洞都不能证明单站丢测。
            evidence = [m for m in selected if _usable(m) or m.anchor_id == target]
            if evidence and stop - start >= settings["min_dropout_s"] and continuous(evidence):
                category = "complete_dropout"
        elif len(samples) != len(fresh) or not continuous(fresh):
            category = "intermittent_mixed"
        elif target in trial.get("reference_ranges_m", {}) and len(fresh) >= settings["min_bias_samples"]:
            delta = [m.range_m - trial["reference_ranges_m"][target] for m in fresh]
            threshold = settings["bias_threshold_m"]
            if min(delta) >= threshold or max(delta) <= -threshold:
                category = "persistent_bias"
            elif any(abs(d) >= threshold for d in delta):
                category = "intermittent_mixed"
    return dict(event, phenomenon=category, **counts)


def _bound_rate(prefix, hits, total, unknown):
    return {prefix + "_count": hits, prefix + "_unknown_count": unknown,
            prefix + "_decidable_count": total - unknown,
            prefix + "_rate": _ratio(hits, total) if not unknown else NAN,
            prefix + "_rate_lower": _ratio(hits, total),
            prefix + "_rate_upper": _ratio(hits + unknown, total)}


def _summary(epochs, recoveries, settings):
    common = [e for e in epochs if e["common_valid"] and e["gt_eligible"]]
    severe = [e for e in epochs if e["severe_failure"]]
    exposures = sum(e["healthy_exposure_count"] for e in epochs)
    isolated = sum(e["healthy_isolated_count"] for e in epochs)
    valid = sum(e["valid"] for e in epochs)
    n = len(epochs)

    def p95(field):
        values = _finite(e[field] for e in common)
        return float(np.percentile(np.abs(values), 95)) if values.size else NAN

    def unknown(items):
        return sum(e["valid"] and not e["gt_eligible"] for e in items)

    summary = dict(
        scheduled_count=n, recorded_count=sum(e["recorded"] for e in epochs),
        missing_output_count=sum(e["missing_output"] for e in epochs),
        gt_available_count=sum(e["gt_eligible"] for e in epochs),
        valid_count=valid, valid_rate=_ratio(valid, n), gt_scored_count=valid - unknown(epochs),
        common_valid_count=sum(e["common_valid"] for e in epochs), common_scored_count=len(common),
        common_rmse_m=_rms(e["error_m"] for e in common),
        along_abs_p95_m=p95("along_error_m"), cross_abs_p95_m=p95("cross_error_m"),
        healthy_exposure_count=exposures, healthy_isolated_count=isolated,
        healthy_false_isolation_rate=(_ratio(isolated, exposures)
                                      if not any(e["diagnostic_missing_count"] for e in epochs) else NAN),
        severe_failure_count=len(severe),
        event_count=len(recoveries), tolerance_m=settings["tolerance_m"],
        **_bound_rate("pass", sum(e["error_m"] <= settings["tolerance_m"] for e in epochs), n, unknown(epochs)),
        **_bound_rate("erroneous_valid", sum(e["error_m"] > settings["tolerance_m"] for e in severe),
                      len(severe), unknown(severe)),
    )
    for field in ("regular_recovery", "error_recovery"):
        summary[field + "_s"] = _mean(r[field + "_s"] for r in recoveries)
        summary[field + "_censored_count"] = sum(r[field + "_censored"] for r in recoveries)
    for field in ("watchdog_reset_count", "watchdog_reset_anchor_count", "regular_recovery_count",
                  "frame_rejection_count", "diagnostic_missing_count"):
        summary[field] = sum(e[field] for e in epochs)
    return summary


def aggregate_trials(trial_rows):
    """跨会话合并 trial_metrics.csv。先逐轮得到一个值，再对有效轮等权计算描述统计。"""
    fields = ("layout_id", "condition", "phenomenon", "method", "prior_mode", "schedule_scope", "policy_sha256")
    groups, methods, modes = defaultdict(list), defaultdict(set), set()
    trials, intervals = {}, defaultdict(list)
    for row in trial_rows:
        _automatic(row)
        modes.add(row["prior_mode"])
        if len(modes) > 1 or row["method"] not in PAPER_METHODS:
            raise ValueError("Cannot pool prior modes or non-paper methods")
        trial = row["session_id"], row["trial_id"]
        label = tuple(row[k] for k in _IDENTITY if k != "method")
        if trial not in trials:
            trials[trial] = label
            if row["source_input_hash"]:
                start, end = _number(row["trial_start_s"]), _number(row["trial_end_s"])
                if not math.isfinite(start) or not math.isfinite(end) or not start < end:
                    raise ValueError("Invalid trial bounds")
                intervals[row["source_input_hash"]].append((start, end))
        elif label != trials[trial]:
            raise ValueError("Inconsistent independent trial identity")
        key = trial, row["phenomenon"]
        if row["method"] in methods[key]:
            raise ValueError("Duplicate independent trial")
        methods[key].add(row["method"])
        groups[tuple(row[k] for k in fields)].append(row)
    if not methods or any(group != set(PAPER_METHODS) for group in methods.values()):
        raise ValueError("Every trial and phenomenon requires exactly the five paper methods")
    for ranges in intervals.values():
        ranges.sort()
        if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
            raise ValueError("Duplicate or overlapping trials from one input")
    output = []
    for key, rows in groups.items():
        for metric in _METRICS:
            values = _finite(_number(row[metric]) for row in rows if int(row["scheduled_count"]) > 0)
            censored = (metric[:-2] + "_censored_count" if metric in
                        ("regular_recovery_s", "error_recovery_s") else None)
            counts = [int(r[censored]) for r in rows] if censored else []
            output.append(dict(zip(fields, key), metric=metric, trial_count=len(rows), mechanism_oracle_only=False,
                               valid_trial_count=len(values), missing_trial_count=len(rows) - len(values),
                               censored_trial_count=sum(c > 0 for c in counts), censored_event_count=sum(counts),
                               mean=float(values.mean()) if values.size else NAN,
                               median=float(np.median(values)) if values.size else NAN,
                               minimum=float(values.min()) if values.size else NAN,
                               maximum=float(values.max()) if values.size else NAN))
    return output


def _recover(event, events, records, diag, windows, settings, identity):
    """显式常规恢复信号和连续达标终点分列。重建后不得借下一次常规恢复充数。"""
    anchor, end = event["anchor_id"], event["end_s"]
    method = identity["method"]
    status = "not_isolated" if method in ("H_hard", "H2") else "not_applicable"
    regular = error = NAN
    run = 0
    # 同站下一次故障起点截断本次随访，轮界由传入 records 限定。
    stop = min((e["start_s"] for e in events if e["anchor_id"] == anchor
                and e["start_s"] > event["start_s"]), default=math.inf)
    for row in records:
        t = row["timestamp_s"]
        if t >= stop:
            break
        detail = diag.get((method, row["attempt_id"]), {}).get(anchor, {})
        if _active(event, t) and not _in_boundary(t, windows.get(anchor, ())):
            if detail.get("state") == "ISOLATED":
                status = "unobserved"
            if status == "unobserved" and detail.get("regular_recovery"):
                status = "recovered_before_end"
        if t >= event["start_s"] and status == "unobserved" and detail.get("watchdog_reset_anchor"):
            status = "watchdog_reset"
        if end is None or t < end:
            continue
        if status == "unobserved" and detail.get("regular_recovery"):
            if _in_boundary(t, windows.get(anchor, ())):
                status = "uncertain_boundary"
            else:
                regular, status = t - end, "observed"
        if not math.isfinite(error):
            if row["error_m"] <= settings["recovery_threshold_m"] and not row["boundary"]:
                run += 1
                if run == settings["recovery_consecutive"]:
                    error = t - end
            else:
                run = 0
    result = dict(identity, regular_recovery_s=regular, error_recovery_s=error,
                  regular_recovery_status=status, regular_recovery_censored=status in
                  ("unobserved", "watchdog_reset", "uncertain_boundary"),
                  error_recovery_censored=not math.isfinite(error))
    return {field: result.get(field, event.get(field)) for field in EVENT_FIELDS}


def _epoch(audit, attempt, truth, events, windows, settings, trial):
    """仅使用共同观测和独立标注确定故障集合、健康曝光及现象。"""
    key = audit["attempt_id"]
    t = attempt.timestamp_s if attempt is not None else audit["scheduled_s"]
    measurements = {m.anchor_id: m for m in attempt.measurements} if attempt else {}
    usable = {a: m for a, m in measurements.items()
              if _usable(m) and 0 <= t - m.timestamp_s <= settings["stale_s"]}
    active = [e for e in events if _active(e, t)]
    boundary = any(_in_boundary(t, intervals) for intervals in windows.values())
    kinds = {e["phenomenon"] for e in active}
    if boundary or not (active or settings["events_exhaustive"]):
        category = "undetermined"
    elif len(kinds) > 1:
        category = "intermittent_mixed"
    else:
        category = next(iter(kinds), "normal")
    failures = {k.upper() for k in settings["severe_event_types"]}
    severe_event = any(e["event_type"].upper() in failures and
                       not _in_boundary(t, windows.get(e["anchor_id"], ())) for e in active)
    # 没有批次释放的 SOLVE 不能提供单站故障证据。
    low_redundancy = bool(measurements) and len(usable) < settings["min_available_anchors"]
    healthy = set()
    if settings["events_exhaustive"]:
        for anchor, m in usable.items():
            # 在本轮释放的前轮旧量没有本轮独立健康标签。
            if not _active(trial, m.timestamp_s):
                continue
            if any(_in_boundary(x, windows.get(anchor, ())) or
                   any(e["anchor_id"] == anchor and _active(e, x) for e in events)
                   for x in (m.timestamp_s, t)):
                continue
            healthy.add(anchor)
    gt = truth.get(key, {})
    xy = (_number(gt.get("gt_x_m")), _number(gt.get("gt_y_m")))
    base = dict(attempt_id=key, timestamp_s=t, recorded=attempt is not None, boundary=boundary,
                gt_eligible=bool(gt.get("gt_eligible") and all(map(math.isfinite, xy))),
                phenomenon=category, available_anchor_count=len(usable), severe_event=severe_event,
                low_redundancy=low_redundancy, severe_failure=low_redundancy or severe_event)
    return base, xy, healthy


def _score_epoch(base, xy, healthy, identity, row, details, axis):
    missing = row is None
    row = row or {}
    x, y = _number(row.get("x_m")), _number(row.get("y_m"))
    valid = row.get("output_type") == "VALID_ABS" and math.isfinite(x) and math.isfinite(y)
    error = along = cross = NAN
    if valid and base["gt_eligible"]:
        dx, dy = x - xy[0], y - xy[1]
        error = math.hypot(dx, dy)
        if axis is not None:
            along, cross = float(dx * axis[0] + dy * axis[1]), float(dy * axis[0] - dx * axis[1])
    observed = healthy & details.keys()
    return dict(base, **identity, missing_output=missing, valid=valid, error_m=error,
                along_error_m=along, cross_error_m=cross,
                healthy_exposure_count=len(healthy), diagnostic_missing_count=len(healthy - observed),
                healthy_isolated_count=sum(details[a]["state"] == "ISOLATED" for a in observed),
                frame_rejection_count=int(not missing and not valid),
                regular_recovery_count=sum(bool(d.get("regular_recovery")) for d in details.values()),
                watchdog_reset_count=int(row.get("watchdog_status") == "reference_reset"),
                watchdog_reset_anchor_count=sum(bool(d.get("watchdog_reset_anchor")) for d in details.values()))


def evaluate_paper_b(attempts, raw_attempts, rows, diagnostics, truth, events, settings, *, prior_mode):
    """输入均为单次回放的内存数据。仅返回待写入新目录的表，不改动输入或写文件。"""
    settings = {"stale_s": 6.0, "recovery_threshold_m": 0.50, "recovery_consecutive": 3, **settings}
    axis = _validate(settings, events)
    policy = {k: v for k, v in settings.items() if k not in ("session_id", "trials", "schedule", "source_input_hash")}
    digest = hashlib.sha256(json.dumps(policy, sort_keys=True, allow_nan=False).encode()).hexdigest()
    actual = {str(a.attempt_id): a for a in attempts}
    if len(actual) != len(attempts) or any(not math.isfinite(a.timestamp_s) for a in attempts):
        raise ValueError("Duplicate or invalid SOLVE attempt")
    if [(a.attempt_id, a.timestamp_s) for a in attempts] != [(a.attempt_id, a.timestamp_s) for a in raw_attempts]:
        raise ValueError("Batching must preserve SOLVE identities and timestamps")
    if {r["method"] for r in rows} != set(PAPER_METHODS):
        raise ValueError("Exactly the five paper methods are required")
    lookup, diag = {}, defaultdict(dict)
    for data, is_diag in ((rows, False), (diagnostics, True)):
        for row in data:
            _automatic(row)
            key = row["method"], str(row["attempt_id"])
            if key[0] not in PAPER_METHODS or key[1] not in actual or row.get("prior_mode", prior_mode) != prior_mode:
                raise ValueError("Unknown paper method, attempt or mixed prior modes")
            if is_diag:
                if row["anchor_id"] in diag[key]:
                    raise ValueError("Duplicate diagnostic")
                diag[key][row["anchor_id"]] = row
            else:
                if key in lookup or row["output_type"] not in ("VALID_ABS", "INVALID", "PREDICTED_ONLY"):
                    raise ValueError("Duplicate or malformed method result")
                lookup[key] = row
    raw = [m for a in raw_attempts for m in a.measurements if m.identity_valid]
    audit = _schedule(settings, actual)
    metrics, epochs, recovery = [], [], []
    for trial in settings["trials"]:
        identity = dict(session_id=settings["session_id"], layout_id=settings["layout_id"],
                        trial_id=trial["trial_id"], round_id=trial["round_id"], condition=trial["condition"],
                        source_input_hash=settings.get("source_input_hash", ""),
                        trial_start_s=trial["start_s"], trial_end_s=trial["end_s"],
                        prior_mode=prior_mode, mechanism_oracle_only=False, policy_sha256=digest,
                        schedule_scope="recorded_only" if settings.get("schedule") is None else "external_plan")
        scope = [e for e in events if e["round_id"] == trial["round_id"]]
        windows = _boundary_windows(scope)
        classified = [_classify(e, raw, trial, settings, windows) for e in scope]
        records = defaultdict(list)
        for entry in audit:
            if not entry["in_denominator"] or entry["trial_id"] != trial["trial_id"]:
                continue
            key = entry["attempt_id"]
            base, xy, healthy = _epoch(entry, actual.get(key), truth, classified, windows, settings, trial)
            scored = [_score_epoch(base, xy, healthy, dict(identity, method=m),
                                   lookup.get((m, key)), diag.get((m, key), {}), axis) for m in PAPER_METHODS]
            common = all(row["valid"] for row in scored)
            for row in scored:
                row["common_valid"] = common
                records[row["method"]].append(row)
                epochs.append(row)
        for method in PAPER_METHODS:
            ids = dict(identity, method=method)
            items = records[method]
            delays = [_recover(e, classified, items, diag, windows, settings, ids) for e in classified]
            recovery.extend(delays)
            categories = {r["phenomenon"] for r in items + delays}
            for category in ["ALL", *sorted(categories)]:
                chosen = [r for r in items if category == "ALL" or r["phenomenon"] == category]
                selected = [r for r in delays if category == "ALL" or r["phenomenon"] == category]
                metrics.append(dict(ids, phenomenon=category, **_summary(chosen, selected, settings)))
    return {"trial_metrics.csv": metrics, "trial_summary.csv": aggregate_trials(metrics),
            "epoch_metrics.csv": epochs, "event_recovery.csv": recovery, "schedule_audit.csv": audit}
