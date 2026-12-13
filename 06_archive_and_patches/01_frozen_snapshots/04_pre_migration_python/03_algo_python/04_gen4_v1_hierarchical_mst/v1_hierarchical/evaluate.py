"""真值与物理事件只能在评价层读取，禁止向算法回流。"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np


METHOD_ORDER = ("B0", "B1a", "B1b", "H1", "H2")
STATIC_TRUTH = {
    "P1": (-8.12, 5.04), "P2": (-5.41, 5.04), "P3": (-1.80, 5.04),
    "P4": (-1.80, 3.36), "P5": (-5.41, 3.36), "P6": (-8.12, 3.36),
    "P7": (-8.12, 1.68), "P8": (-5.41, 1.68), "P9": (-1.80, 1.68),
}
CHI2_95 = 5.991
NAN = float("nan")
ROW_FIELDS = [
    "method", "attempt_id", "timestamp_s", "complete_attempt", "output_type",
    "x_m", "y_m", "p_xx", "p_xy", "p_yy", "n_submitted", "lambda_min",
    "geom_guard_cnt", "solver_reason", "config_hash", "input_hash", "dt_s",
    # 看门狗是参考重置 P0，不是各链路独立恢复；评分必须保留原始诊断列。
    "watchdog_status", "watchdog_predicted_run", "watchdog_n_fresh",
    "watchdog_n_inliers", "watchdog_lambda", "watchdog_epoch",
]
SCORE_FIELDS = ROW_FIELDS + [
    "point_id", "phase", "gt_source", "gt_x_m", "gt_y_m", "gt_eligible",
    "gt_exclusion_reason", "gt_scored", "common_valid", "error_x_m", "error_y_m",
    "error_m", "longitudinal_error_m", "transverse_error_m", "nees",
    "ellipse_covered_95", "radial_bound_95_m", "missing_output",
]
METRIC_FIELDS = [
    "method", "cohort", "point_id", "attempt_count", "complete_attempt_count",
    "total_valid_count", "predicted_only_count", "invalid_count", "missing_output_count",
    "method_valid_rate", "valid_rate_denominator", "common_valid_count",
    "common_valid_rate", "common_valid_denominator", "cohort_valid_count",
    "GT_available_count", "GT_scored_count", "rmse_m", "p95_m", "p99_m",
    "longitudinal_rmse_m", "transverse_rmse_m", "nees_count", "mean_nees",
    "ellipse_coverage_95", "nees_interpretation", "geom_guard_cnt", "config_hash", "input_hash",
]
EVENT_FIELDS = [
    "record_type", "method", "event_id", "anchor_id", "event_type", "start_s", "end_s",
    "independent_truth", "status", "reason", "normal_exposure_count",
    "normal_rejected_count", "normal_false_rejection_rate", "anomalous_exposure_count",
    "anomalous_submitted_count", "anomalous_admission_rate", "missing_sample_count",
    "stale_sample_count", "bias_occlusion_missing_sample_count", "dropout_missing_sample_count",
    "diagnostic_missing_rows", "dropout_miss_rate", "event_count", "unrecovered_event_count",
    "left_censored_count", "end_truncated_count", "isolation_censored_count",
    "readmission_censored_count", "error_recovery_censored_count", "left_censored",
    "recovery_left_censored", "end_truncated", "isolation_delay_s", "isolation_censored",
    "isolation_observed_followup_s", "readmission_delay_s", "readmission_censored",
    "readmission_observed_followup_s", "error_recovery_time_s", "error_recovery_censored",
    "error_recovery_observed_followup_s", "error_recovery_run_start_s",
    "error_recovery_confirmation_s", "config_hash", "input_hash",
]
NO_EVENTS_REASON = (
    "No independently annotated physical events; historical labels and missing ranges "
    "are not event truth. Detection rates and delays are NA."
)


def _number(value):
    """CSV 空字段和缺失浮点数统一为 NaN，不把缺失当作零。"""
    try:
        return float(value) if value not in (None, "") else NAN
    except (TypeError, ValueError):
        return NAN


def _boolean(value):
    """同时接受 Python bool 与 CSV 的 1/0、true/false，避免 bool('False')。"""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value) if value is not None and not (isinstance(value, float) and math.isnan(value)) else False


def _read_csv(path, required):
    """只在评价边界读取标注，并在缺列时明确失败。"""
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        missing = set(required) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        return list(reader)


def _truth(attempt_ids, historical_directory, truth_path):
    """按 attempt_id 精确关联真值；显式真值文件权威覆盖，缺行不插值也不回退。"""
    labels = {}
    if historical_directory is not None:
        for name in ("frames_complete.csv", "frames_incomplete.csv"):
            path = Path(historical_directory) / name
            for row in _read_csv(path, ("reconstructed_candidate_cycle_id", "point_id", "phase")):
                key = row["reconstructed_candidate_cycle_id"].strip()
                if key not in attempt_ids:
                    continue
                label = (row["point_id"].strip(), row["phase"].strip())
                if key in labels and labels[key] != label:
                    raise ValueError(f"Conflicting historical labels for {key}")
                labels[key] = label
    aligned = {}
    truth_source = "aligned_csv"
    if truth_path is not None and Path(truth_path).suffix.lower() == ".json":
        # JSON 严格按设备 Attempt ID 对齐，绝不从数组位置、时间或静态坐标猜配。
        # 重复对象键也必须报错，不能由 json 默认“最后一个值覆盖”掩盖坏标注。
        def unique_object(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError(f"Duplicate JSON truth field: {key}")
                value[key] = item
            return value

        def reject_constant(value):
            raise ValueError(f"Nonfinite JSON truth coordinate: {value}")

        with Path(truth_path).open(encoding="utf-8-sig") as stream:
            payload = json.load(stream, object_pairs_hook=unique_object, parse_constant=reject_constant)
        if isinstance(payload, dict):
            if set(payload) != {"samples"}:
                raise ValueError("JSON truth object requires exactly the samples field")
            payload = payload["samples"]
        if not isinstance(payload, list):
            raise ValueError("JSON truth requires a samples array")
        for index, row in enumerate(payload, 1):
            if not isinstance(row, dict) or set(row) != {"attempt_id", "x_m", "y_m"}:
                raise ValueError(f"Malformed JSON truth sample {index}: require attempt_id,x_m,y_m")
            key = row["attempt_id"]
            if not isinstance(key, str) or not key or key != key.strip():
                raise ValueError(f"Malformed JSON truth attempt_id in sample {index}")
            if key not in attempt_ids:
                raise ValueError(f"Unknown JSON truth attempt_id: {key}")
            if key in aligned:
                raise ValueError(f"Duplicate aligned truth attempt_id: {key}")
            coordinates = (row["x_m"], row["y_m"])
            try:
                finite = all(type(value) in (int, float) and math.isfinite(value) for value in coordinates)
            except OverflowError:
                finite = False
            if not finite:
                raise ValueError(f"Nonfinite or nonnumeric JSON truth coordinates for {key}")
            aligned[key] = tuple(float(value) for value in coordinates)
        truth_source = "aligned_json"
    elif truth_path is not None:
        for row in _read_csv(truth_path, ("attempt_id", "x_m", "y_m")):
            key = row["attempt_id"].strip()
            if key in aligned:
                raise ValueError(f"Duplicate aligned truth attempt_id: {key}")
            aligned[key] = (_number(row["x_m"]), _number(row["y_m"]))
    result = {}
    for key in attempt_ids:
        point, phase = labels.get(key, ("", ""))
        source, reason = "none", "no_truth"
        xy = (NAN, NAN)
        if truth_path is not None:
            source = truth_source
            xy = aligned.get(key, (NAN, NAN))
            reason = "" if key in aligned else "no_aligned_truth"
        elif key in labels:
            source = "approximate_static_development_annotation"
            xy = STATIC_TRUTH.get(point, (NAN, NAN))
            reason = "" if point in STATIC_TRUTH else "unknown_historical_point"
        # 阶段过滤仅影响评价，不删调度、不删算法结果；外部真值没有阶段字段则不推断阶段。
        tokens = set(re.split(r"[\s,;/|+]+", phase.casefold()))
        if key in labels and (not phase or tokens & {"settling", "mixed", "transition", "initialization", "empty"}):
            reason = "uncertain_historical_phase"
        if not reason and not np.isfinite(xy).all():
            reason = "nonfinite_truth"
        result[key] = {
            "point_id": point, "phase": phase, "gt_source": source,
            "gt_x_m": xy[0], "gt_y_m": xy[1], "gt_eligible": not reason,
            "gt_exclusion_reason": reason,
        }
    return result


def _events(events_path):
    """独立性必须整份事件文件逐行成立；任何一行非 1 则全局禁止检测评价。"""
    if events_path is None:
        return [], NO_EVENTS_REASON
    rows = _read_csv(events_path, ("anchor_id", "event_type", "start_s", "end_s", "independent_truth"))
    if not rows:
        return [], NO_EVENTS_REASON
    if any(row["independent_truth"].strip() != "1" for row in rows):
        return [], "Event metrics disabled: independent_truth must be 1 for EVERY row."
    result = []
    for index, row in enumerate(rows, 1):
        kind, anchor = row["event_type"].strip().lower(), row["anchor_id"].strip()
        start = _number(row["start_s"])
        end = None if not row["end_s"].strip() else _number(row["end_s"])
        if kind not in {"bias", "occlusion", "dropout"} or not anchor or not math.isfinite(start):
            raise ValueError(f"Invalid independent event row {index}")
        if end is not None and (not math.isfinite(end) or end < start):
            raise ValueError(f"Invalid independent event end in row {index}")
        result.append({"event_id": index, "anchor_id": anchor, "event_type": kind, "start_s": start, "end_s": end})
    return result, ""


def _corridor(config):
    """走廊方向仅定义误差投影坐标系，归一化后单位仍为米，绝不用于校准。"""
    direction = config.get("evaluation", {}).get("corridor_direction_xy")
    if direction is None:
        return None
    vector = np.asarray(direction, dtype=float)
    if vector.shape != (2,) or not np.isfinite(vector).all() or np.linalg.norm(vector) == 0:
        raise ValueError("evaluation.corridor_direction_xy must be a finite nonzero 2-vector")
    return vector / np.linalg.norm(vector)


def _score(row, truth, corridor):
    """仅有限 GT 的 VALID_ABS 计误差；NEES 还要求协方差严格正定。"""
    out = dict(row)
    out.update(truth)
    for key in ("error_x_m", "error_y_m", "error_m", "longitudinal_error_m", "transverse_error_m", "nees", "ellipse_covered_95", "radial_bound_95_m"):
        out[key] = NAN
    xy = np.array([_number(row.get("x_m")), _number(row.get("y_m"))])
    valid = row["output_type"] == "VALID_ABS" and np.isfinite(xy).all()
    out["gt_scored"] = bool(valid and truth["gt_eligible"])
    error = xy - np.array([truth["gt_x_m"], truth["gt_y_m"]])
    if out["gt_scored"]:
        out["error_x_m"], out["error_y_m"] = error.tolist()
        out["error_m"] = float(np.linalg.norm(error))
        if corridor is not None:
            out["longitudinal_error_m"] = float(error @ corridor)
            out["transverse_error_m"] = float(error @ np.array([-corridor[1], corridor[0]]))
    covariance = np.array([[_number(row.get("p_xx")), _number(row.get("p_xy"))],
                           [_number(row.get("p_xy")), _number(row.get("p_yy"))]])
    if valid and np.isfinite(covariance).all():
        try:
            cholesky = np.linalg.cholesky(covariance)
            # 这是 95% 二维椭圆外接圆半径，不是某个分量的 sigma，也不是 NEES 阈值的平方根。
            out["radial_bound_95_m"] = float(np.sqrt(CHI2_95 * np.linalg.eigvalsh(covariance)[-1]))
            if out["gt_scored"]:
                whitened = np.linalg.solve(cholesky, error)
                out["nees"] = float(whitened @ whitened)
                out["ellipse_covered_95"] = bool(out["nees"] <= CHI2_95)
        except np.linalg.LinAlgError:
            pass
    return out


def _finite(values):
    """汇总时剔除 NA；空集合保持 NA，不制造零误差。"""
    array = np.asarray(list(values), dtype=float)
    return array[np.isfinite(array)]


def _mean(values):
    array = _finite(values)
    return float(array.mean()) if array.size else NAN


def _rms(values):
    array = _finite(values)
    return float(np.sqrt(np.mean(array ** 2))) if array.size else NAN


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else NAN


def _summaries(methods, schedule, scored, truth, common):
    """method_valid 与 common_valid 共用原始调度分母，按点切片亦保留不确定阶段。"""
    points = sorted({item["point_id"] for item in truth.values() if item["point_id"] in STATIC_TRUTH})
    result = []
    for method in methods:
        for point in ["ALL"] + points:
            ids = {str(a.attempt_id) for a in schedule if point == "ALL" or truth[str(a.attempt_id)]["point_id"] == point}
            items = [scored[(method, str(a.attempt_id))] for a in schedule if str(a.attempt_id) in ids]
            valid_count = sum(r["output_type"] == "VALID_ABS" for r in items)
            shared_count = len(ids & common)
            for cohort in ("method_valid", "common_valid"):
                selected = [r for r in items if r["output_type"] == "VALID_ABS" and (cohort == "method_valid" or r["attempt_id"] in common)]
                gt = [r for r in selected if r["gt_scored"]]
                errors = _finite(r["error_m"] for r in gt)
                nees = _finite(r["nees"] for r in gt)
                result.append({
                    "method": method, "cohort": cohort, "point_id": point,
                    "attempt_count": len(ids), "complete_attempt_count": sum(bool(a.complete) for a in schedule if str(a.attempt_id) in ids),
                    "total_valid_count": valid_count, "predicted_only_count": sum(r["output_type"] == "PREDICTED_ONLY" for r in items),
                    "invalid_count": sum(r["output_type"] == "INVALID" for r in items),
                    "missing_output_count": sum(r["missing_output"] for r in items),
                    "method_valid_rate": _ratio(valid_count, len(ids)), "valid_rate_denominator": len(ids),
                    "common_valid_count": shared_count, "common_valid_rate": _ratio(shared_count, len(ids)),
                    "common_valid_denominator": len(ids), "cohort_valid_count": len(selected),
                    "GT_available_count": sum(truth[key]["gt_eligible"] for key in ids), "GT_scored_count": len(gt),
                    "rmse_m": _rms(errors), "p95_m": float(np.percentile(errors, 95)) if errors.size else NAN,
                    "p99_m": float(np.percentile(errors, 99)) if errors.size else NAN,
                    "longitudinal_rmse_m": _rms(r["longitudinal_error_m"] for r in gt),
                    "transverse_rmse_m": _rms(r["transverse_error_m"] for r in gt),
                    "geom_guard_cnt": sum(int(_number(r.get('geom_guard_cnt', 0))) for r in items),
                    "nees_count": int(nees.size), "mean_nees": _mean(nees),
                    "ellipse_coverage_95": _mean(r["ellipse_covered_95"] for r in gt),
                    "nees_interpretation": "model diagnostic only; H1/H2/Huber data-dependent weights are not guaranteed calibrated",
                })
    return result


def _active(event, timestamp):
    """物理事件采用 [start, end)；空 end 表示尚未恢复，不从观测自行补 end。"""
    return event["start_s"] <= timestamp and (event["end_s"] is None or timestamp < event["end_s"])


def _latency(origin, stop, log_start, log_end, hits):
    """返回延迟、右删失、已观察随访秒数；日志前起点左删失，不报告起病延迟。"""
    if origin is None or not math.isfinite(log_start):
        return NAN, True, 0.0
    begin, finish = max(origin, log_start), min(stop, log_end)
    observed = [t for t in hits if begin <= t <= finish]
    hit = min(observed) if observed else None
    followup = max(0.0, (hit if hit is not None else finish) - begin)
    delay = hit - origin if hit is not None and origin >= log_start else NAN
    return delay, hit is None, followup


def _event_metrics(methods, schedule, scored, diagnostics, anchors, events, unavailable_reason, config):
    """在独立事件时钟上计算曝光率和删失延迟；绝不把没有样本当 dropout 检测成功。"""
    settings = config.get("evaluation", {})
    threshold = _number(settings.get("error_recovery_threshold_m", 0.50))
    consecutive = settings.get("error_recovery_consecutive", 3)
    if not math.isfinite(threshold) or threshold < 0 or isinstance(consecutive, bool) or not isinstance(consecutive, int) or consecutive < 1:
        raise ValueError("Invalid evaluation error-recovery threshold or consecutive frame count")
    log_start = schedule[0].timestamp_s if schedule else NAN
    log_end = schedule[-1].timestamp_s if schedule else NAN
    result = []
    for method in methods:
        diag = [r for r in diagnostics if r["method"] == method]
        summary = dict.fromkeys(EVENT_FIELDS, NAN)
        summary.update(record_type="summary", method=method, event_id="", anchor_id="ALL", event_type="ALL",
                       independent_truth=bool(events), status="available" if events else "NA", reason=unavailable_reason,
                       diagnostic_missing_rows=len(schedule) * len(anchors) - len(diag))
        if not events:
            result.append(summary)
            continue
        for field in ("normal_exposure_count", "normal_rejected_count", "anomalous_exposure_count", "anomalous_submitted_count", "missing_sample_count", "stale_sample_count", "bias_occlusion_missing_sample_count", "dropout_missing_sample_count"):
            summary[field] = 0
        # 正常曝光是外部完整事件清单的补集，不是健康机自己的 NORMAL 状态。
        for row in diag:
            active = [e for e in events if e["anchor_id"] == row["anchor_id"] and _active(e, row["timestamp_s"])]
            kinds = {e["event_type"] for e in active}
            available, fresh = _boolean(row.get("available")), _boolean(row.get("fresh"))
            if not available:
                summary["missing_sample_count"] += 1
                summary["bias_occlusion_missing_sample_count"] += bool(kinds & {"bias", "occlusion"})
                summary["dropout_missing_sample_count"] += "dropout" in kinds
            if row.get('availability') == 'STALE' or (available and not fresh):
                summary["stale_sample_count"] += 1
            if fresh and available:
                submitted = _boolean(row.get("submitted"))
                if not active:
                    summary["normal_exposure_count"] += 1
                    summary["normal_rejected_count"] += not submitted
                elif kinds & {"bias", "occlusion"}:
                    summary["anomalous_exposure_count"] += 1
                    summary["anomalous_submitted_count"] += submitted
        summary["normal_false_rejection_rate"] = _ratio(summary["normal_rejected_count"], summary["normal_exposure_count"])
        summary["anomalous_admission_rate"] = _ratio(summary["anomalous_submitted_count"], summary["anomalous_exposure_count"])
        event_rows = []
        for event in events:
            start, end = event["start_s"], event["end_s"]
            anchor_diag = [r for r in diag if r["anchor_id"] == event["anchor_id"]]
            entry = dict.fromkeys(EVENT_FIELDS, NAN)
            entry.update(event, record_type="event", method=method, independent_truth=True, status="available", reason="",
                         end_s=end if end is not None else NAN, left_censored=bool(start < log_start),
                         recovery_left_censored=bool(end is not None and end < log_start),
                         end_truncated=bool(end is not None and end > log_end), unrecovered_event_count=int(end is None))
            if end is None:
                entry["reason"] = "Physical event unrecovered: no end annotation; post-end recovery is right-censored."
            elif end > log_end:
                entry["reason"] = "Observation truncated before the annotated physical event end."
            isolated = [r["timestamp_s"] for r in anchor_diag if r.get("state") == "ISOLATED" and _active(event, r["timestamp_s"])]
            stop = end if end is not None else log_end
            iso = _latency(start, stop, log_start, log_end, isolated)
            entry.update(zip(("isolation_delay_s", "isolation_censored", "isolation_observed_followup_s"), iso))
            readmitted = [r["timestamp_s"] for r in anchor_diag if _boolean(r.get("submitted")) and r.get("state") in {"PROBATION", "NORMAL"}]
            readmission = _latency(end, log_end, log_start, log_end, readmitted)
            entry.update(zip(("readmission_delay_s", "readmission_censored", "readmission_observed_followup_s"), readmission))
            run, run_start, confirmation = 0, NAN, NAN
            if end is not None:
                # 遍历完整调度，而非只遍历有效帧；预测、无效、缺 GT 和缺输出均打断连续恢复。
                for attempt in schedule:
                    if attempt.timestamp_s < end:
                        continue
                    row = scored[(method, str(attempt.attempt_id))]
                    if row["gt_scored"] and row["error_m"] <= threshold:
                        if run == 0:
                            run_start = attempt.timestamp_s
                        run += 1
                        if run == consecutive:
                            confirmation = attempt.timestamp_s
                            break
                    else:
                        run, run_start = 0, NAN
            recovery = _latency(end, log_end, log_start, log_end, [confirmation] if math.isfinite(confirmation) else [])
            entry.update(zip(("error_recovery_time_s", "error_recovery_censored", "error_recovery_observed_followup_s"), recovery))
            entry["error_recovery_confirmation_s"] = confirmation
            entry["error_recovery_run_start_s"] = run_start if math.isfinite(confirmation) else NAN
            event_rows.append(entry)
        summary["event_count"] = len(events)
        summary["unrecovered_event_count"] = sum(e["end_s"] is None for e in events)
        for flag in ("left_censored", "end_truncated", "isolation_censored", "readmission_censored", "error_recovery_censored"):
            summary[flag + "_count"] = sum(e[flag] for e in event_rows)
        # 均值仅描述观察到且非左删失的延迟；报告同时展示删失数，不做生存分析或显著性宣称。
        for field in ("isolation_delay_s", "readmission_delay_s", "error_recovery_time_s"):
            summary[field] = _mean(e[field] for e in event_rows)
        result.extend([summary] + event_rows)
    return result


def _write_csv(path, fields, rows):
    """固定表头即使无有效真值/事件也保留；数值 NaN 表示 NA。"""
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_timeline(path, methods, schedule, scored, diagnostics, anchors, events, config):
    """共享真实秒时轴的四联图；NaN 留空，不跨缺 GT / INVALID 连线。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    figure, axes = plt.subplots(4, 1, figsize=(15, 12), sharex=True, constrained_layout=True)
    origin = schedule[0].timestamp_s if schedule else 0.0
    times = np.asarray([a.timestamp_s - origin for a in schedule], dtype=float)
    ids = [str(a.attempt_id) for a in schedule]
    diag = {(r["method"], r["attempt_id"], r["anchor_id"]): r for r in diagnostics}
    palette = plt.get_cmap("tab10")
    state_colors = {"NORMAL": "#69b578", "DEGRADED": "#f4c45e", "ISOLATED": "#d95f59", "PROBATION": "#708dd1"}
    state_axis = axes[0].inset_axes([0, 0.01, 1, 0.22], transform=axes[0].transAxes)
    state_axis.set_facecolor("none")
    inflation_axis = axes[1].twinx()
    nominal_variance = _number(config.get("measurement", {}).get("sigma0_m")) ** 2
    for index, anchor in enumerate(anchors):
        values = [diag.get(("H2", key, anchor), {}) for key in ids]
        color = palette(index % 10)
        axes[0].plot(times, [_number(v.get("health")) for v in values], color=color, lw=1, label=anchor)
        axes[1].plot(times, [_number(v.get("weight")) for v in values], color=color, lw=1, label=anchor)
        inflation = np.asarray([_number(v.get("r_eff_m2")) for v in values])
        inflation[~np.isfinite(inflation)] = NAN
        if math.isfinite(nominal_variance) and nominal_variance > 0:
            inflation_axis.plot(times, inflation / nominal_variance, color=color, lw=0.7, ls=":", alpha=0.7)
        # 紧凑状态带以每次实际调度为一个色块；不把缺诊断补成 NORMAL。
        for state, state_color in state_colors.items():
            mask = np.array([v.get("state") == state for v in values], dtype=bool)
            state_axis.scatter(times[mask], np.full(mask.sum(), index), marker="s", s=8, linewidths=0, color=state_color)
    axes[0].set_ylim(-0.38, 1.08)
    axes[0].set_yticks([0, 0.25, 0.5, 0.75, 1])
    axes[0].set_ylabel("H2 anchor health H")
    axes[0].set_title("Causal replay diagnostics — confidence bounds are model-conditional", fontsize=11)
    if anchors:
        axes[0].legend(ncol=min(len(anchors), 6), loc="upper left", fontsize=8)
    state_axis.set_yticks(range(len(anchors)), anchors, fontsize=6)
    state_axis.set_xticks([])
    state_axis.set_ylim(-0.6, max(len(anchors) - 0.4, 0.6))
    state_axis.spines[:].set_visible(False)
    axes[0].add_artist(axes[0].legend(handles=[Patch(color=c, label=s) for s, c in state_colors.items()], loc="upper right", ncol=4, fontsize=6))
    if anchors:
        axes[0].legend(ncol=min(len(anchors), 6), loc="upper left", fontsize=8)
    axes[1].set_ylabel("H2 actual weight")
    inflation_axis.set_ylabel("R_eff / sigma0² (dotted)")
    axes[1].set_title("Excluded infinite R omitted (not clipped); missing diagnostics remain gaps", fontsize=9)
    for index, method in enumerate(methods):
        values = [scored[(method, key)] for key in ids]
        color = palette(index % 10)
        geometry = np.asarray([_number(v.get("lambda_min")) for v in values])
        axes[2].plot(times, geometry, color=color, lw=0.85, label=method)
        guarded = np.array([_number(v.get("geom_guard_cnt")) > 0 for v in values], dtype=bool)
        axes[2].scatter(times[guarded], geometry[guarded], marker="x", s=16, color=color)
        error = np.asarray([v["error_m"] for v in values])
        bound = np.asarray([v["radial_bound_95_m"] if v["gt_scored"] else NAN for v in values])
        axes[3].plot(times, error, color=color, lw=1, label=method, marker=".", markersize=2)
        axes[3].plot(times, bound, color=color, lw=0.75, ls="--", alpha=0.65)
    critical = _number(config.get("geometry", {}).get("lambda_crit"))
    if math.isfinite(critical):
        axes[2].axhline(critical, color="black", ls="--", lw=0.8, label="lambda_crit")
    axes[2].set_ylabel("lambda_min (x = guard)")
    axes[2].legend(ncol=6, fontsize=8)
    axes[3].set_ylabel("Horizontal error / bound (m)")
    axes[3].set_xlabel("Seconds since first scheduled attempt")
    handles, labels = axes[3].get_legend_handles_labels()
    axes[3].legend(handles + [Line2D([], [], color="gray", ls="--")], labels + ["sqrt(5.991 × max eigenvalue(P))"], ncol=6, fontsize=7)
    end = schedule[-1].timestamp_s if schedule else origin
    # 只用独立清单着色；历史 phase、缺测、健康状态均不是物理事件真值。
    event_colors = {"bias": "#ebbf58", "occlusion": "#cf7aa3", "dropout": "#9f9f9f"}
    for event in events:
        start = max(origin, event["start_s"])
        stop = min(end, event["end_s"] if event["end_s"] is not None else end)
        if stop > start:
            axes[0].axvspan(start - origin, stop - origin, color=event_colors[event["event_type"]], alpha=0.12)
    if events:
        axes[0].text(0.5, 0.98, "Shading: independently supplied bias / occlusion / dropout events", transform=axes[0].transAxes, va="top", ha="center", fontsize=6)
    else:
        axes[0].text(0.5, 0.98, "No independent operation events available: no event shading", transform=axes[0].transAxes, va="top", ha="center", fontsize=6)
    for axis in axes:
        axis.grid(alpha=0.2)
    left, right = (-0.5, 0.5) if not times.size or times[-1] == 0 else (0.0, times[-1])
    axes[-1].set_xlim(left, right)
    state_axis.set_xlim(left, right)
    figure.savefig(path, dpi=150)
    plt.close(figure)


def _json_safe(value):
    """标准 JSON 不写 NaN/Infinity；元数据的路径和 numpy 标量也转为可移植值。"""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, np.ndarray)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Path):
        return str(value)
    return value


def _source_record(path):
    """标注文件另记摘要，不能冒充算法输入散列或修改既有配置散列。"""
    if path is None:
        return None
    source = Path(path).resolve()
    return {"path": str(source), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}


def _write_report(path, summaries, event_rows, event_reason, methods, config, metadata):
    """说明可复现的分母、删失与 schema；只报告开发性描述统计，不宣称改进或显著性。"""
    def text(value):
        if isinstance(value, (float, np.floating)):
            return f"{value:.4g}" if math.isfinite(value) else "NA"
        return str(value)

    lines = [
        "# Causal horizontal range replay — evaluation", "",
        'Dataset evidence: **' + str(metadata.get('evidence', 'HISTORICAL_DEVELOPMENT_ONLY')) + '**.',
        'Configuration SHA256: `' + str(metadata.get('config_hash', 'NA')) + '`',
        'Input SHA256: `' + str(metadata.get('input_hash', 'NA')) + '`',
        'Schedule scope: **' + str(metadata.get('schedule_scope', 'explicit supplied replay schedule')) + '**. Actual device planned-schedule completeness: **' + str(metadata.get('actual_planned_schedule_completeness', 'not asserted')) + '**.',
        'Engine freshness uses only newly identified factors, never cached ranges. Historical identities are surrogate row IDs, with unverified height and no GT-derived offsets. Parameters are engineering-frozen, not statistically validated.',
        'Recovery reference is a prior-free solve from at least three other NORMAL healthy anchors. Insufficient reference never certifies recovery. Multiple measurements of one anchor in an attempt all update Level 1; recovery advances once per fresh attempt only if all its new readings pass. Probation failures resolve before new isolation; simultaneous isolation requests are guarded using their final H_min fallback weights. Factor submission and geometry eligibility are logged separately.',
        'Stage A ordering uses record_seq and proc_ts_us; freshness age uses isr_ts_us, an acquisition-ready proxy, not acoustic emission time. Unaligned multi-boot captures are rejected. An unseen boot cannot reset state using an older aligned acquisition timestamp. The common MAP/Huber solver rejects negative-curvature stationary points and tries deterministic anchor-derived restart seeds.',
        'The H2 watchdog addresses functional prediction-only deadlock using a reference reset P0. This is not per-link independently verified recovery, physical event truth, or board acceptance. Watchdog status, predicted-run length, fresh/inlier counts, geometry and epoch remain in scored_frames.csv.',
        'The watchdog uses 10 consecutive predictions, the existing stale window, tau_rec*sigma0 residual/mode-separation gates and existing lambda_crit. Competing local branches are retained rather than hidden by a best-start solver. Previously seen same-boot identities cannot be reused after counter rewind. With explicitly nonzero velocity, only contemporaneous factors may initialize: unavailable temporal alignment causes abstention. Without velocity, recent asynchronous factors retain the range-only random-walk assumption; no unlogged motion compensation is claimed.',
        'A successful bootstrap remains PREDICTED_ONLY with large P0, keeps the last accepted posterior unchanged, and consumes its initialization evidence. Ordinary-decision diagnostic state/weights remain intact; state_after_reference_reset and watchdog_epoch separately describe the next tracking epoch. Inlier NORMAL resets are not independent link-recovery certifications; the next VALID_ABS requires newly identified factors.',
        'run_session buffers unconsumed Stage A arrivals until all configured anchors, a new identity of an already-seen anchor, or the frozen stale timeout closes a batch. It preserves every SOLVE, original sample ages, complete=False, and an explicitly counted unreleased EOF tail. Four 200 ms slots and >=100 ms SOLVE scheduling naturally produce empty attempts; release counts are not validity denominators. No cycle_id exists to verify hardware cycles.',
        'Capture integrity: **' + str(metadata.get('acquisition_integrity', 'not asserted')) + '**. Raw re-decode acceptance applies only to observed records; capture boundaries and queue drain remain unknown. CSV-only evidence is UNVERIFIED. Synthetic software tests are not board acceptance.', '',
        "## Evidence boundary / 证据边界",
        "Historical GTs are **approximate static development annotations, not blind continuous truth**. "
        "No GT calibration is performed. This report makes no claim of historical improvement or statistical significance.",
        "Only this evaluator reads historical point/phase labels, aligned truth and independent physical events. "
        "No labels are supplied to the replay algorithm. Attempts and algorithm outputs are not modified.", "",
        "## Scoring and denominators / 评价口径",
        "- ALL denominator is always len(attempts), including empty, incomplete, INVALID and PREDICTED_ONLY attempts. "
        "Complete, total VALID_ABS, predicted, invalid, GT-available and GT-scored counts are separate. Missing method output becomes an explicitly marked INVALID row.",
        "- method_valid scores each method's finite VALID_ABS positions. common_valid uses the finite VALID_ABS intersection across: " + ", ".join(methods) + ". "
        "The common count is NOT the rate denominator; both rates retain the original schedule denominator. Per-point denominators include all attempts bearing that point label.",
        "- Only the evaluator excludes settling, MIXED, transition, initialization and empty historical phases from GT scoring. "
        "These attempts still count in all scheduling/validity denominators. External truth is an exact attempt_id lookup; absent IDs are not interpolated or filled from static points.",
        "- RMSE/P95/P99 use Euclidean horizontal errors in metres; percentiles use NumPy's linear convention. "
        "Optional longitudinal/transverse errors use the normalized evaluation.corridor_direction_xy and its left perpendicular.",
        "- NEES = error.T @ inv(P) @ error only for finite GT VALID_ABS and SPD covariance. Ellipse coverage uses NEES <= 5.991. "
        "The plotted 95% radial bound is sqrt(5.991 * largest_eigenvalue(P)), not component sigma. "
        "NEES is only a model diagnostic: H1/H2/Huber data-dependent weights are not guaranteed calibrated.", "",
        "## Full aggregate table / ALL 汇总",
    ]
    columns = ["method", "cohort", "attempt_count", "complete_attempt_count", "total_valid_count", "predicted_only_count", "invalid_count", "method_valid_rate", "common_valid_count", "common_valid_denominator", "GT_available_count", "GT_scored_count", "rmse_m", "p95_m", "p99_m", "longitudinal_rmse_m", "transverse_rmse_m", "nees_count", "mean_nees", "ellipse_coverage_95", "geom_guard_cnt"]
    lines += ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for row in summaries:
        if row["point_id"] == "ALL":
            lines.append("| " + " | ".join(text(row[k]) for k in columns) + " |")
    lines += ["", "## Independent event metrics / 独立事件评价", event_reason or "Independent events supplied; every independent_truth field was verified to equal 1.",
              "- Historical data supplies no independently established physical events. Missing ranges or historical labels never create events. "
              "If any input event row lacks independent_truth=1, the entire event evaluation is disabled, with NA rates/delays and retained CSV headers.",
              "- Exposure is a fresh AND available diagnostic sample. Normal exposure is outside all annotated event intervals for its anchor "
              "(assumes the supplied independent event inventory is exhaustive). Normal false rejection = not submitted / normal exposure, "
              "irrespective of algorithm state. Anomalous admission = submitted / bias-or-occlusion exposure only. Overlaps count each sample once. "
              "Missing and stale samples are reported separately, not used as detection misses. Dropout miss rate is always NA; absent samples cannot establish it.",
              "- Events occupy [start_s, end_s) on the same absolute timestamp_s clock as attempts, without inferred offsets. "
              "Empty end is a physically unrecovered event. Isolation latency ends at the first ISOLATED during the event. "
              "Readmission ends at the first submitted PROBATION/NORMAL at or after the physical end.",
              "- Error recovery requires evaluation.error_recovery_consecutive successive scheduled GT-scored VALID_ABS frames "
              "with error <= evaluation.error_recovery_threshold_m. The reported time is the confirming frame timestamp minus end_s; "
              "run-start and confirmation timestamps are also retained. INVALID, prediction-only, missing output and missing GT break the run.",
              "- Missing detections/recoveries are right-censored: delay is NaN, never zero; *_observed_followup_s is observed seconds "
              "until a hit or observation/event end. Event ends beyond the log are truncated. Empty ends have no post-end observation "
              "(followup 0, delay NA); unrecovered_event_count counts such physical events. *_censored_count counts unresolved algorithm endpoints. "
              "Events beginning before the log are left-censored and have no reported onset latency; ends before the log similarly have no recovery latency. "
              "Summary delays average observed non-left-censored endpoints only, not a survival estimate.", ""]
    event_columns = ["method", "normal_exposure_count", "normal_false_rejection_rate", "anomalous_exposure_count", "anomalous_admission_rate", "missing_sample_count", "event_count", "unrecovered_event_count", "isolation_censored_count", "readmission_censored_count", "error_recovery_censored_count"]
    lines += ["| " + " | ".join(event_columns) + " |", "| " + " | ".join(["---"] * len(event_columns)) + " |"]
    for row in event_rows:
        if row["record_type"] == "summary":
            lines.append("| " + " | ".join(text(row[k]) for k in event_columns) + " |")
    lines += ["", "## Usage and schema / 使用与文件定义",
              "Call evaluate_and_write(output_dir, attempts, rows, diagnostics, config, metadata, *, historical_directory=None, truth_path=None, events_path=None) after replay. "
              "It returns the same summary dictionaries written to metrics.csv. No annotation file is auto-discovered.",
              "- historical_directory: original frames_complete.csv plus frames_incomplete.csv; only reconstructed_candidate_cycle_id, point_id, phase are consumed.",
              '- truth_path / --gt: CSV attempt_id,x_m,y_m or .json {"samples":[{"attempt_id":"7:1","x_m":-5.0,"y_m":3.0}]} (also a plain sample array). JSON requires exactly these sample fields, known unique string IDs and finite numeric coordinates; malformed/unknown IDs are rejected. Missing known IDs have no aligned truth, without interpolation. Historical uncertain-phase exclusions still apply when historical labels are supplied.',
              "- events_path / --events: CSV anchor_id,event_type,start_s,end_s,independent_truth; types bias/occlusion/dropout; empty end allowed; independence must be literal 1 on every row. Stage A times are seconds relative to metadata.timestamp_origin_us, not a guessed host-clock transform.",
              "- scored_frames.csv: original row columns + point/phase, GT source/eligibility, errors, NEES/ellipse coverage, radial bound, common_valid and missing_output. Predictions are not scored.",
              "- metrics.csv: one row per method × method_valid/common_valid × ALL/historical point; explicit schedule denominators, separate validity/GT/NEES counts and error statistics.",
              "- event_metrics.csv: record_type summary/event; exposure numerators/denominators, rates, physical-event counts, "
              "per-endpoint delay/censored/observed_followup_s, left_censored/end_truncated flags. Inapplicable numerical cells are NaN (NA), not zeros.",
              "- timeline.png: four shared seconds-since-start axes: H2 health/state and independent-event shading; actual weights/R inflation; geometry and guards; method errors and ellipse radial bounds. "
              "Truth gaps remain gaps. Infinite excluded R is not plotted as finite inflation.",
              "- metadata.json: caller metadata plus evaluation policy, source paths/SHA256, effective recovery settings and schema; nonfinite JSON numbers are null.",
              "", "Recovery settings: " + json.dumps(_json_safe(config.get("evaluation", {})), sort_keys=True), "",
              '## Reproduction / 复现',
              'Run from PaperB_RH0_Development. Choose a new output directory; existing nonempty results are never overwritten.',
              '```bash',
              'python -m pytest v1_hierarchical/tests -q',
              'python -m v1_hierarchical.run_session --log_dir /path/to/capture --events /path/to/events.csv --gt /path/to/gt.json --output /path/to/new_result',
              'python -m v1_hierarchical.replay --source . --format historical --output v1_hierarchical/results/new_historical_run',
              '```',
              'Stage A: --output defaults to a unique UTC timestamp directory under v1_hierarchical/results, outside --log_dir. Optional --config selects a configuration without modifying the frozen original. raw.bin takes priority and is decoded afresh with the protected capture tool; regenerated acceptance failures remain warnings/rejected evidence and never filter SOLVE. Without raw.bin, meas.csv and solve.csv remain runnable but UNVERIFIED. input_evidence contains copied inputs with hashes in metadata. Optional --gt and --events are read only after replay by the evaluator; omitted events yield NA event metrics.', '']
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def evaluate_and_write(output_dir, attempts, rows, diagnostics, config, metadata, *, historical_directory=None, truth_path=None, events_path=None) -> list[dict]:
    """GT 与事件只做回放后的 ID 对齐，不校准或修改算法输入。"""
    schedule = sorted(attempts, key=lambda a: a.timestamp_s)
    by_id = {str(a.attempt_id): a for a in schedule}
    if len(by_id) != len(schedule) or any(not math.isfinite(a.timestamp_s) for a in schedule):
        raise ValueError("Attempts require unique IDs and finite timestamp_s")
    observed_methods = {str(r["method"]) for r in rows} | {str(r["method"]) for r in diagnostics}
    methods = [m for m in METHOD_ORDER if m in observed_methods] + sorted(observed_methods - set(METHOD_ORDER))
    if not methods:
        methods = list(METHOD_ORDER)
    lookup = {}
    for row in rows:
        key = (str(row["method"]), str(row["attempt_id"]))
        if key[1] not in by_id or key in lookup:
            raise ValueError(f"Unknown or duplicate result key: {key}")
        if row.get("output_type") not in {"VALID_ABS", "PREDICTED_ONLY", "INVALID"}:
            raise ValueError(f"Invalid output_type for {key}")
        lookup[key] = dict(row)
    clean_diagnostics, diagnostic_keys = [], set()
    for row in diagnostics:
        key = (str(row["method"]), str(row["attempt_id"]), str(row["anchor_id"]))
        if key[1] not in by_id or key in diagnostic_keys:
            raise ValueError(f"Unknown or duplicate diagnostic key: {key}")
        diagnostic_keys.add(key)
        item = dict(row)
        item.update(method=key[0], attempt_id=key[1], anchor_id=key[2], timestamp_s=by_id[key[1]].timestamp_s)
        clean_diagnostics.append(item)
    anchors = sorted(set(config.get("anchors", {})) | {r["anchor_id"] for r in clean_diagnostics})
    truth = _truth(set(by_id), historical_directory, truth_path)
    events, event_reason = _events(events_path)
    if any(event['anchor_id'] not in anchors for event in events):
        raise ValueError('Unknown anchor in independent event annotations')
    corridor = _corridor(config)
    scored = {}
    for method in methods:
        for attempt in schedule:
            key = (method, str(attempt.attempt_id))
            row = dict.fromkeys(ROW_FIELDS, NAN)
            row.update(lookup.get(key, {}))
            if key not in lookup:
                row.update(output_type="INVALID", solver_reason="missing_method_output", n_submitted=0, geom_guard_cnt=0,
                           config_hash=metadata.get("config_hash", ""), input_hash=metadata.get("input_hash", ""))
            row.update(method=method, attempt_id=key[1], timestamp_s=attempt.timestamp_s,
                       complete_attempt=bool(attempt.complete), missing_output=key not in lookup)
            scored[key] = _score(row, truth[key[1]], corridor)
    valid_sets = [{key for key in by_id if scored[(method, key)]["output_type"] == "VALID_ABS" and
                   np.isfinite([_number(scored[(method, key)].get("x_m")), _number(scored[(method, key)].get("y_m"))]).all()} for method in methods]
    common = set.intersection(*valid_sets)
    for (_, key), row in scored.items():
        row["common_valid"] = key in common
    summaries = _summaries(methods, schedule, scored, truth, common)
    event_rows = _event_metrics(methods, schedule, scored, clean_diagnostics, anchors, events, event_reason, config)
    for row in summaries + event_rows:
        row.update(config_hash=metadata.get('config_hash', ''), input_hash=metadata.get('input_hash', ''))
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    _write_csv(output / "scored_frames.csv", SCORE_FIELDS, scored.values())
    _write_csv(output / "metrics.csv", METRIC_FIELDS, summaries)
    _write_csv(output / "event_metrics.csv", EVENT_FIELDS, event_rows)
    _write_timeline(output / "timeline.png", methods, schedule, scored, clean_diagnostics, anchors, events, config)
    _write_report(output / "report.md", summaries, event_rows, event_reason, methods, config, metadata)
    evaluation_metadata = {
        "methods": methods, "attempt_count": len(schedule), "common_valid_count": len(common),
        "all_denominator": "len(attempts), including empty, incomplete, prediction-only and invalid attempts",
        "historical_truth_status": "approximate static development annotations, not blind continuous truth",
        "truth_alignment": "exact attempt_id lookup; no interpolation or GT calibration",
        "truth_file": _source_record(truth_path), "events_file": _source_record(events_path),
        "historical_files": [_source_record(Path(historical_directory) / name) for name in ("frames_complete.csv", "frames_incomplete.csv")] if historical_directory is not None else [],
        "independent_events_enabled": bool(events), "event_metrics_reason": event_reason,
        "physical_event_count": len(events), "physically_unrecovered_count": sum(e["end_s"] is None for e in events),
        "normal_exposure_assumption": "complement of exhaustive independent event inventory; fresh and available only",
        "ellipse_chi2_95": CHI2_95, "nees_interpretation": "model diagnostic only; H1/H2/Huber data-dependent weights are not guaranteed calibrated",
        "error_recovery_threshold_m": config.get("evaluation", {}).get("error_recovery_threshold_m", 0.50),
        "error_recovery_consecutive": config.get("evaluation", {}).get("error_recovery_consecutive", 3),
        "corridor_direction_xy": corridor.tolist() if corridor is not None else None,
        "schemas": {"scored_frames.csv": SCORE_FIELDS, "metrics.csv": METRIC_FIELDS, "event_metrics.csv": EVENT_FIELDS},
    }
    payload = dict(metadata)
    payload["evaluation"] = evaluation_metadata
    (output / "metadata.json").write_text(json.dumps(_json_safe(payload), indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    return summaries
