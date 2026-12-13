"""只读诊断原历史回放证据，不重跑定位器、筛选 GT 或拟合参数。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
from statistics import median

import yaml

from .workspace_paths import BASELINE, DIAGNOSTICS, FORMAL_RESULTS, HISTORICAL_INPUT, WORKSPACE_ROOT

ROOT = Path(__file__).resolve().parent
METHODS = ("B0", "B1a", "B1b", "H1", "H2")
REASONS = ("cold_lt3", "tracked_eligible_lt2", "candidate_lambda_below_crit", "solver_or_final_geometry")
# 仅为描述长预测区间的报告口径，不是定位器/看门狗参数，不写回配置。
LONG_RUN_ATTEMPTS = 30
LONG_RUN_SECONDS = 60.0


def number(value):
    """解析数值；非数值保留 NaN，禁止把缺测伪装成零。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


def flag(value):
    """严格解析日志布尔值，避免 bool('False') 的隐蔽误计数。"""
    if value in (True, "True", "true", "1", 1):
        return True
    if value in (False, "False", "false", "0", 0):
        return False
    raise ValueError(f"Invalid boolean: {value!r}")


def read_csv(path, required):
    """读取证据，拒绝缺列、重复列和不完整记录，不修补原始数据。"""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        if not required.issubset(fields) or len(fields) != len(set(fields)):
            raise ValueError(f"Invalid CSV schema: {path}")
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"Malformed CSV record: {path}")
    return rows


def hashes(paths):
    """逐文件流式 SHA256；前后相同只证明本次审阅未改输入，不认证物理真值。"""
    result = {}
    for path in sorted(paths):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        result[str(path)] = digest.hexdigest()
    return result


def clean_json(value):
    """严格 JSON 不输出 NaN/Infinity；不可计算值统一用 null，物理事件显式 NA。"""
    if isinstance(value, dict):
        return {str(key): clean_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def quantile(values, probability):
    """对已排序数据作线性插值分位数（与默认 NumPy quantile 一致）。"""
    if not values:
        return None
    position = (len(values) - 1) * probability
    lo, hi = math.floor(position), math.ceil(position)
    return values[lo] + (values[hi] - values[lo]) * (position - lo)


def distribution(values):
    """只统计有限值；1.4826 MAD 是描述量，不称为无偏测量噪声估计。"""
    values = sorted(value for value in values if math.isfinite(value))
    center = median(values) if values else None
    mad = median(abs(value - center) for value in values) if values else None
    return dict(count=len(values), median=center, mad=mad,
                mad_times_1_4826=mad * 1.4826 if mad is not None else None,
                **{name: quantile(values, p) for name, p in (
                    ("q01", .01), ("q05", .05), ("q25", .25), ("q75", .75),
                    ("q95", .95), ("q99", .99))},
                minimum=values[0] if values else None, maximum=values[-1] if values else None)


def ratio_row(scope, unit, label, count, denominator):
    """每个比例都带单位和分母；多标签暴露不能相加当作互斥原因。"""
    return dict(scope=scope, unit=unit, label=label, count=count, denominator=denominator,
                percent=100 * count / denominator if denominator else None)


def histogram(values):
    """稳定排序的离散直方图，保证重复运行字节可复现。"""
    return dict(sorted(Counter(values).items()))


def historical_rows(paths, config):
    """独立还原距离投影和时钟；不使用 GT、标签筛选或定位器。"""
    records, times = {}, []
    for path in paths:
        for row in read_csv(path, {"reconstructed_candidate_cycle_id", "frame_time", "strict_complete"}):
            key = row["reconstructed_candidate_cycle_id"]
            if not key or key in records:
                raise ValueError(f"Duplicate/empty historical attempt: {key}")
            frame_time = datetime.fromisoformat(row["frame_time"]).replace(tzinfo=None)
            times.append(frame_time)
            readings = {}
            for anchor in config["anchors"]:
                prefix = anchor.lower()
                if not row[f"{prefix}_source_row"].strip():
                    continue
                observed = datetime.fromisoformat(row[f"{prefix}_timestamp"]).replace(tzinfo=None)
                times.append(observed)
                age = (frame_time - observed).total_seconds()
                if age < 0:
                    raise ValueError("Historical measurement follows attempt")
                slant = number(row[f"{prefix}_range_m"])
                height = config["anchors"][anchor]["z_m"] - config["measurement"]["legacy_tag_z_m"]
                radicand = slant * slant - height * height
                valid = math.isfinite(slant) and slant > 0 and math.isfinite(radicand) and radicand > 0
                readings[anchor] = dict(source_row=int(row[f"{prefix}_source_row"]), age_s=age,
                                        z_m=math.sqrt(radicand) if valid else math.nan,
                                        raw_available=valid and age <= config["measurement"]["stale_s"])
            records[key] = dict(frame_time=frame_time, readings=readings)
    origin = min(times)
    for record in records.values():
        record["timestamp_s"] = (record["frame_time"] - origin).total_seconds()
        record["wall_time"] = record["frame_time"].isoformat()
    return records, origin.isoformat()


def final_reason(row, config):
    """按 engine 243-260 行的最终门序分类，四个非有效原因互斥且穷尽。

    INVALID 表示尚无成功后验，PREDICTED_ONLY 表示已有后验。不能用
    n_submitted=0 推断候选少，因为候选几何失败也完全不提交。
    """
    if row["output_type"] == "VALID_ABS":
        return "VALID_ABS"
    eligible = int(row["n_eligible"])
    if row["output_type"] == "INVALID" and eligible < config["geometry"]["min_cold_anchors"]:
        return REASONS[0]
    if row["output_type"] == "PREDICTED_ONLY" and eligible < config["geometry"]["min_tracking_anchors"]:
        return REASONS[1]
    if number(row["lambda_candidate"]) < config["geometry"]["lambda_crit"]:
        return REASONS[2]
    return REASONS[3]


def entry_cause(previous, current, method, config):
    """只对相邻状态进入 ISOLATED 推断原因；继续隔离不产生新事件。

    原日志没有逐转移原因/内部决策快照，阈值满足不能冒充精确审计轨迹。
    H2 普通入口 CUSUM 与 consecutive-bad 可以同时满足，不能强行二选一。
    """
    if previous is None:
        return "left_censored_unknown"
    if method == "B1b":
        return "inferred_FDE_chi2" if number(current["nu_norm"]) ** 2 > config["fde"]["enter_chi2"] else "inferred_unknown"
    if previous["state"] == "PROBATION":
        return "inferred_probation_failure_or_staleness"
    cusum = max(number(current["c_plus"]), number(current["c_minus"])) > config["health"]["h_iso"]
    bad = int(current["n_bad"]) >= config["health"]["k_iso"]
    if method == "H2":
        if cusum and bad:
            return "inferred_CUSUM_and_consecutive_bad"
        if cusum:
            return "inferred_CUSUM_only"
        if bad:
            return "inferred_consecutive_bad_only"
    return "inferred_unknown"


def isolation_episodes(frames, diagnostics, config, raw):
    """按方法/站点扫描相邻日志；结束为首个非隔离行，日志末端右删失。

    PROBATION 仅表示退出隔离，并非恢复为 NORMAL；时长是已观测下界，
    不外推日志后的永久故障，也不把算法区间替代物理事件真值。
    """
    episodes = []
    for method in METHODS:
        for anchor in config["anchors"]:
            start, previous, count = None, None, 0
            sequence = frames[method]
            for index, frame in enumerate(sequence):
                current = diagnostics[(method, frame["attempt_id"], anchor)]
                isolated = current["state"] == "ISOLATED"
                if isolated and start is None:
                    start = dict(method=method, anchor_id=anchor, start_attempt_id=frame["attempt_id"],
                                 start_s=number(frame["timestamp_s"]), start_wall_time=raw[frame["attempt_id"]]["wall_time"],
                                 previous_state=previous["state"] if previous else "UNOBSERVED",
                                 cause=entry_cause(previous, current, method, config), cause_is_inferred=True,
                                 exact_transition_cause_logged=False, left_censored=previous is None,
                                 entry_c_plus=number(current["c_plus"]), entry_c_minus=number(current["c_minus"]),
                                 entry_n_bad=int(current["n_bad"]),
                                 entry_CUSUM_threshold_met=max(number(current["c_plus"]), number(current["c_minus"])) > config["health"]["h_iso"],
                                 entry_consecutive_bad_threshold_met=int(current["n_bad"]) >= config["health"]["k_iso"])
                    count = 0
                if isolated:
                    count += 1
                if start is not None and (not isolated or index == len(sequence) - 1):
                    last = sequence[index if isolated else index - 1]
                    start.update(last_isolated_attempt_id=last["attempt_id"], last_isolated_s=number(last["timestamp_s"]),
                                 end_observed_attempt_id=frame["attempt_id"], end_observed_s=number(frame["timestamp_s"]),
                                 end_wall_time=raw[frame["attempt_id"]]["wall_time"],
                                 duration_observed_s=number(frame["timestamp_s"]) - start["start_s"],
                                 isolated_anchor_rows=count, right_censored=isolated,
                                 exit_state="UNOBSERVED_AFTER_LOG" if isolated else current["state"])
                    episodes.append(start)
                    start = None
                previous = current
    return episodes


def prediction_episodes(attempts):
    """连续 PREDICTED_ONLY 区间，时长为末次减首次；不包含初始化 INVALID。"""
    episodes, start = [], None
    for index in range(len(attempts) + 1):
        active = index < len(attempts) and attempts[index]["output_type"] == "PREDICTED_ONLY"
        if active and start is None:
            start = index
        if not active and start is not None:
            rows = attempts[start:index]
            first, last = rows[0], rows[-1]
            duration = last["timestamp_s"] - first["timestamp_s"]
            episode = dict(episode_id=len(episodes) + 1, start_attempt_id=first["attempt_id"],
                           end_attempt_id=last["attempt_id"], start_s=first["timestamp_s"], end_s=last["timestamp_s"],
                           start_wall_time=first["wall_time"], end_wall_time=last["wall_time"],
                           duration_s=duration, attempts=len(rows), right_censored=index == len(attempts),
                           is_long=len(rows) >= LONG_RUN_ATTEMPTS and duration >= LONG_RUN_SECONDS)
            for field in ("raw_present_count", "raw_available_count", "fresh_count", "new_available_count",
                          "healthy_normal_count", "isolated_count"):
                values = [row[field] for row in rows]
                episode[field + "_min"] = min(values)
                episode[field + "_max"] = max(values)
                episode[field + "_sum"] = sum(values)
                episode[field + "_histogram"] = histogram(values)
            episode["new_available_ge3_frames"] = sum(row["new_available_count"] >= 3 for row in rows)
            episode["functional_signature_ge1_frames"] = sum(row["functional_signature_ge1"] for row in rows)
            episode["functional_signature_ge2_frames"] = sum(row["functional_signature_ge2"] for row in rows)
            for row in rows:
                row["prediction_episode_id"] = episode["episode_id"]
                row["in_long_prediction_run"] = episode["is_long"]
            episodes.append(episode)
            start = None
    return episodes


def h2_attempt_rows(frames, diagnostics, raw, config):
    """联合原始输入、B0 与 H2，分开输入稀疏、身份/年龄门、算法选择损失。

    恢复参考站数使用最终日志的 NORMAL/有效 h_eff 快照，只能是可审阅
    的结构性代理；不重演帧内恢复/隔离的先后顺序。新进入隔离的 NaN
    不视作已执行失败的恢复：必须上一帧已 ISOLATED/PROBATION 且本帧可用。
    """
    rows, previous = [], {}
    b0 = {row["attempt_id"]: row for row in frames["B0"]}
    for frame in frames["H2"]:
        key = frame["attempt_id"]
        ds = [diagnostics[("H2", key, anchor)] for anchor in config["anchors"]]
        bs = [diagnostics[("B0", key, anchor)] for anchor in config["anchors"]]
        current = {d["anchor_id"]: d for d in ds}
        available = [d for d in ds if flag(d["available"])]
        healthy = [d for d in available if d["state"] == "NORMAL" and number(d["h_eff"]) >= config["health"]["recovery_min_health"]]
        isolated = [d for d in ds if d["state"] == "ISOLATED"]
        recovery_targets = [d for d in available if d["anchor_id"] in previous and previous[d["anchor_id"]]["state"] in ("ISOLATED", "PROBATION")]
        continuing_iso = [d for d in recovery_targets if d["state"] == "ISOLATED"]
        nan_recovery = [d for d in continuing_iso if not math.isfinite(number(d["recovery_nu_norm"]))]
        new_available = sum(flag(d["fresh"]) and flag(d["available"]) for d in ds)
        signature = (frame["output_type"] == "PREDICTED_ONLY" and len(isolated) >= 1 and new_available >= 3
                     and len(healthy) < config["geometry"]["min_recovery_anchors"]
                     and bool(continuing_iso) and len(nan_recovery) == len(continuing_iso))
        row = dict(attempt_id=key, timestamp_s=number(frame["timestamp_s"]), wall_time=raw[key]["wall_time"],
                   output_type=frame["output_type"], b0_valid=b0[key]["output_type"] == "VALID_ABS",
                   final_reason=final_reason(frame, config), solver_reason=frame["solver_reason"],
                   n_eligible=int(frame["n_eligible"]), n_submitted=int(frame["n_submitted"]),
                   lambda_candidate=number(frame["lambda_candidate"]),
                   raw_present_count=len(raw[key]["readings"]),
                   raw_available_count=sum(m["raw_available"] for m in raw[key]["readings"].values()),
                   b0_available_count=sum(flag(d["available"]) for d in bs),
                   fresh_count=sum(flag(d["fresh"]) for d in ds), new_available_count=new_available,
                   isolated_count=len(isolated), healthy_normal_count=len(healthy),
                   all_four_isolated=len(isolated) == 4,
                   any_stale=any(d["availability"] == "STALE" for d in ds),
                   new_but_stale_count=sum(flag(d["fresh"]) and d["availability"] == "STALE" for d in ds),
                   stale_without_input_count=sum(int(d["input_measurements_count"]) == 0 and d["availability"] == "STALE" for d in ds),
                   geom_guard_decisions=sum(flag(d["geom_guarded"]) for d in ds),
                   recovery_candidate_count=len(recovery_targets), continuing_isolated_available_count=len(continuing_iso),
                   continuing_isolated_recovery_nan_count=len(nan_recovery),
                   functional_signature_ge1=signature, functional_signature_ge2=signature and len(isolated) >= 2,
                   prediction_episode_id=None, in_long_prediction_run=False)
        row["algorithm_excluded_available_count"] = new_available - row["n_eligible"]
        if row["algorithm_excluded_available_count"] < 0:
            raise ValueError("Eligible candidates exceed available measurements")
        # 状态/有效性来源于相同输入身份门；若不一致，不能把 B0 当原始输入代理。
        if any((d["fresh"], d["available"], d["availability"]) != (b["fresh"], b["available"], b["availability"]) for d, b in zip(ds, bs)):
            raise ValueError("B0/H2 availability diverged; review identity semantics first")
        rows.append(row)
        previous = current
    return rows


def exposure_tables(attempts, diagnostics, config):
    """H2 全部/非有效/条件失败的帧与站点分母分别输出，暴露允许重叠。"""
    exposures, state_counts, cohorts = [], [], {}
    for scope, chosen in (
        ("H2_ALL", attempts),
        ("H2_NONVALID", [r for r in attempts if r["output_type"] != "VALID_ABS"]),
        ("H2_NONVALID_B0_VALID", [r for r in attempts if r["output_type"] != "VALID_ABS" and r["b0_valid"]]),
    ):
        ds = [diagnostics[("H2", r["attempt_id"], a)] for r in chosen for a in config["anchors"]]
        counts = dict(attempt_denominator=len(chosen), anchor_slot_denominator=len(ds),
                      input_anchor_observation_denominator=sum(int(d["input_measurements_count"]) > 0 for d in ds),
                      input_measurements_denominator=sum(int(d["input_measurements_count"]) for d in ds),
                      fresh_anchor_observation_denominator=sum(flag(d["fresh"]) for d in ds),
                      available_anchor_observation_denominator=sum(flag(d["available"]) for d in ds))
        for field in ("raw_present_count", "raw_available_count", "b0_available_count", "new_available_count", "n_eligible", "isolated_count", "healthy_normal_count"):
            counts[field + "_histogram"] = histogram(r[field] for r in chosen)
        cohorts[scope] = counts
        for label, count in (
            ("any_STALE", sum(r["any_stale"] for r in chosen)),
            ("any_ISOLATED", sum(r["isolated_count"] > 0 for r in chosen)),
            ("any_geom_guard", sum(r["geom_guard_decisions"] > 0 for r in chosen)),
            ("new_but_stale", sum(r["new_but_stale_count"] > 0 for r in chosen)),
            ("STALE_without_input", sum(r["stale_without_input_count"] > 0 for r in chosen)),
            ("algorithm_excluded_available", sum(r["algorithm_excluded_available_count"] > 0 for r in chosen)),
        ):
            exposures.append(ratio_row(scope, "attempts_overlapping", label, count, len(chosen)))
        for label, count in (
            ("STALE_status", sum(d["availability"] == "STALE" for d in ds)),
            ("ISOLATED_state", sum(d["state"] == "ISOLATED" for d in ds)),
            ("geom_guard_decisions", sum(flag(d["geom_guarded"]) for d in ds)),
            ("fresh", sum(flag(d["fresh"]) for d in ds)),
            ("available", sum(flag(d["available"]) for d in ds)),
            ("new_but_stale_exclusion", sum(flag(d["fresh"]) and d["availability"] == "STALE" for d in ds)),
            ("STALE_without_input", sum(int(d["input_measurements_count"]) == 0 and d["availability"] == "STALE" for d in ds)),
            ("STALE_with_input_notfresh", sum(int(d["input_measurements_count"]) > 0 and not flag(d["fresh"]) and d["availability"] == "STALE" for d in ds)),
            ("MISSING_status", sum(d["availability"] == "MISSING" for d in ds)),
        ):
            exposures.append(ratio_row(scope, "anchor_slots_overlapping", label, count, len(ds)))
        new_stale = sum(flag(d["fresh"]) and d["availability"] == "STALE" for d in ds)
        exposures.append(ratio_row(scope, "fresh_anchor_observations", "new_but_stale_exclusion", new_stale, counts["fresh_anchor_observation_denominator"]))
        for dimension in ("state", "availability"):
            for label, count in sorted(Counter(d[dimension] for d in ds).items()):
                state_counts.append(ratio_row(scope, "anchor_slots", dimension + ":" + label, count, len(ds)))
        for label, count in sorted(Counter((d["state"], d["availability"]) for d in ds).items()):
            state_counts.append(ratio_row(scope, "anchor_slots", "state_availability:" + "/".join(label), count, len(ds)))
    return exposures, state_counts, cohorts


def residual_tables(frames, diagnostics, raw, config):
    """B0 有限有效解的已提交因子：r=z-||B0xy-anchor||，不借助 GT。

    通过 attempt_id/anchor/source_row 三重匹配。先验标准化创新直接使用
    日志 nu_norm，不用拟合后坐标冒充先验；包括非有效尝试中的有限创新。
    """
    residuals, innovations = defaultdict(list), defaultdict(list)
    accounting = Counter()
    for frame in frames["B0"]:
        key = frame["attempt_id"]
        valid = frame["output_type"] == "VALID_ABS"
        x, y = number(frame["x_m"]), number(frame["y_m"])
        if valid and not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("Nonfinite B0 VALID_ABS position")
        for anchor, geometry in config["anchors"].items():
            d = diagnostics[("B0", key, anchor)]
            innovation = number(d["nu_norm"])
            if flag(d["fresh"]) and flag(d["available"]) and math.isfinite(innovation):
                innovations[anchor].append(innovation)
            if not (valid and flag(d["submitted"])):
                continue
            accounting["valid_submitted_anchor_slots"] += 1
            measurement = raw[key]["readings"].get(anchor)
            if measurement is None or measurement["source_row"] != int(d["meas_id"]) or int(d["boot_id"]) != 1:
                raise ValueError(f"Cannot exactly match submitted factor: {key}/{anchor}")
            if not (flag(d["fresh"]) and flag(d["available"]) and measurement["raw_available"]):
                raise ValueError("Submitted B0 factor is not a usable new measurement")
            z = measurement["z_m"]
            residual = z - math.hypot(x - geometry["xy_m"][0], y - geometry["xy_m"][1])
            if math.isfinite(residual):
                residuals[anchor].append(residual)
                accounting["finite_matched_residual_count"] += 1
    def summaries(data, quantity, unit, selection):
        """每站与 pooled 同口径；汇总混合分布不是独立同分布噪声样本。"""
        return [dict(anchor_id=anchor, quantity=quantity, unit=unit, selection=selection,
                     **distribution([value for values in data.values() for value in values] if anchor == "POOLED" else data[anchor]))
                for anchor in (*config["anchors"], "POOLED")]
    return (summaries(residuals, "signed_postfit_residual", "m", "finite_B0_VALID_ABS_and_submitted"),
            summaries(innovations, "logged_prior_nu_norm", "dimensionless", "all_B0_fresh_available_finite_nu_norm"),
            dict(accounting))


def validate_evidence(frames, diagnostics, metrics, events, raw, config, metadata, before, engine_text):
    """拒绝重复/缺行/来源错配，确保分析的是同一次冻结历史回放。"""
    if metadata["adapter"] != "historical" or metadata["independent_events_available"]:
        raise ValueError("This diagnosis requires historical data without independent event truth")
    if any(flag(row["independent_truth"]) or row["status"] != "NA" for row in events):
        raise ValueError("Physical-event evidence differs; NA assumption is not valid")
    if {row["method"] for row in events} != set(METHODS):
        raise ValueError("Missing event method summary")
    if config["geometry"]["min_cold_anchors"] != 3 or config["geometry"]["min_tracking_anchors"] != 2 or len(config["anchors"]) != 4:
        raise ValueError("Diagnosis labels target the original four-anchor 3/2 geometry gates")
    if not engine_text.strip():
        raise ValueError("Empty engine source")
    for filename in ("engine.py", "adapters.py"):
        if before[str(BASELINE / filename)] != metadata["source_code_sha256"][filename]:
            raise ValueError(f"Preserved baseline {filename} differs from the recorded replay; do not infer old decisions")
    if before[str(ROOT / "config.yaml")] != metadata["config_hash"]:
        raise ValueError("Frozen configuration differs from replay")
    for filename, expected in metadata["input_sha256"].items():
        if before[str(HISTORICAL_INPUT / filename)] != expected:
            raise ValueError(f"Historical source hash mismatch: {filename}")
    for row in [*metrics, *events, *diagnostics.values(), *(r for method in METHODS for r in frames[method])]:
        if row["config_hash"] != metadata["config_hash"] or row["input_hash"] != metadata["input_hash"]:
            raise ValueError("Mixed replay/configuration hashes")
    expected_keys = set()
    for method in METHODS:
        rows = frames[method]
        ids = [r["attempt_id"] for r in rows]
        if len(ids) != len(set(ids)) or set(ids) != set(raw):
            raise ValueError(f"Missing/duplicate attempts for {method}")
        if any(number(b["timestamp_s"]) < number(a["timestamp_s"]) for a, b in zip(rows, rows[1:])):
            raise ValueError("Nonmonotonic replay timestamps")
        for frame in rows:
            key = frame["attempt_id"]
            if frame["output_type"] not in ("INVALID", "PREDICTED_ONLY", "VALID_ABS"):
                raise ValueError("Unknown output type")
            if not math.isclose(number(frame["timestamp_s"]), raw[key]["timestamp_s"], abs_tol=1e-8, rel_tol=0):
                raise ValueError("Historical timestamp origin mismatch")
            ds = []
            for anchor in config["anchors"]:
                diag_key = (method, key, anchor)
                expected_keys.add(diag_key)
                if diag_key not in diagnostics:
                    raise ValueError(f"Missing anchor slot: {diag_key}")
                d = diagnostics[diag_key]
                ds.append(d)
                if number(d["timestamp_s"]) != number(frame["timestamp_s"]):
                    raise ValueError("Diagnostic/frame timestamp mismatch")
                if int(d["input_measurements_count"]) != int(anchor in raw[key]["readings"]):
                    raise ValueError("Historical/raw observation count mismatch")
            if sum(flag(d["geom_guarded"]) for d in ds) != int(frame["geom_guard_cnt"]):
                raise ValueError("Guard decisions do not match frame total")
    if set(diagnostics) != expected_keys:
        raise ValueError("Unexpected diagnostic anchor rows")


def build_diagnosis():
    """读原始证据构造全部报告对象；无求解器调用，无写入，无 GT/phase 筛选。"""
    evidence = FORMAL_RESULTS / "historical_verified"
    source_paths = [HISTORICAL_INPUT / name for name in ("frames_complete.csv", "frames_incomplete.csv")]
    paths = [ROOT / "config.yaml", BASELINE / "engine.py", BASELINE / "adapters.py", evidence / "metadata.json",
             *(evidence / name for name in ("metrics.csv", "replay_frames.csv", "health_diagnostics.csv", "event_metrics.csv")), *source_paths]
    before = hashes(paths)
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    engine_text = (BASELINE / "engine.py").read_text(encoding="utf-8")
    metadata = json.loads((evidence / "metadata.json").read_text(encoding="utf-8"))
    metrics = read_csv(evidence / "metrics.csv", {"method", "cohort", "point_id", "method_valid_rate", "geom_guard_cnt"})
    events = read_csv(evidence / "event_metrics.csv", {"method", "independent_truth", "status"})
    all_frames = read_csv(evidence / "replay_frames.csv", {"method", "attempt_id", "output_type", "n_eligible", "lambda_candidate"})
    all_diagnostics = read_csv(evidence / "health_diagnostics.csv", {
        "method", "attempt_id", "anchor_id", "fresh", "available", "state", "availability", "submitted",
        "c_plus", "c_minus", "n_bad", "geom_guarded", "recovery_nu_norm", "nu_norm", "input_measurements_count", "h_eff"})
    frames = {method: [row for row in all_frames if row["method"] == method] for method in METHODS}
    if any(row["method"] not in METHODS for row in all_frames):
        raise ValueError("Unknown method")
    diagnostics = {(d["method"], d["attempt_id"], d["anchor_id"]): d for d in all_diagnostics}
    if len(diagnostics) != len(all_diagnostics):
        raise ValueError("Duplicate diagnostic rows")
    raw, origin = historical_rows(source_paths, config)
    validate_evidence(frames, diagnostics, metrics, events, raw, config, metadata, before, engine_text)
    episodes = isolation_episodes(frames, diagnostics, config, raw)
    methods = []
    for method in METHODS:
        selected = [r for r in metrics if r["method"] == method and r["cohort"] == "method_valid" and r["point_id"] == "ALL"]
        if len(selected) != 1:
            raise ValueError(f"Expected exactly one method_valid ALL row: {method}")
        metric = selected[0]
        valid = sum(r["output_type"] == "VALID_ABS" for r in frames[method])
        guards = sum(int(r["geom_guard_cnt"]) for r in frames[method])
        if valid != int(metric["total_valid_count"]) or len(raw) != int(metric["valid_rate_denominator"]) or guards != int(metric["geom_guard_cnt"]):
            raise ValueError("Original ALL metric disagrees with replay counts")
        method_episodes = [e for e in episodes if e["method"] == method]
        methods.append(dict(method=method, cohort="method_valid", point_id="ALL", attempts=len(raw), valid_count=valid,
                            predicted_only_count=sum(r["output_type"] == "PREDICTED_ONLY" for r in frames[method]),
                            invalid_count=sum(r["output_type"] == "INVALID" for r in frames[method]),
                            rate=number(metric["method_valid_rate"]), rate_denominator=int(metric["valid_rate_denominator"]),
                            rmse_m=number(metric["rmse_m"]), p95_m=number(metric["p95_m"]), p99_m=number(metric["p99_m"]),
                            mean_nees=number(metric["mean_nees"]), ellipse_coverage_95=number(metric["ellipse_coverage_95"]),
                            gt_scored_count=int(metric["GT_scored_count"]), nees_count=int(metric["nees_count"]),
                            unrecovered_physical_events="NA", observed_isolation_episodes=len(method_episodes),
                            right_censored_isolation_episodes=sum(e["right_censored"] for e in method_episodes),
                            geom_guard_anchor_decisions=guards, geom_guard_frames=sum(int(r["geom_guard_cnt"]) > 0 for r in frames[method])))
    attempts = h2_attempt_rows(frames, diagnostics, raw, config)
    predictions = prediction_episodes(attempts)
    exposures, state_counts, cohorts = exposure_tables(attempts, diagnostics, config)
    failures = []
    for scope, selected in (("H2_NONVALID", [r for r in attempts if r["output_type"] != "VALID_ABS"]),
                            ("H2_NONVALID_B0_VALID", [r for r in attempts if r["output_type"] != "VALID_ABS" and r["b0_valid"]])):
        counts = Counter(r["final_reason"] for r in selected)
        failures.extend(ratio_row(scope, "attempts_mutually_exclusive", reason, counts[reason], len(selected)) for reason in REASONS)
        if sum(counts[reason] for reason in REASONS) != len(selected):
            raise ValueError("Final reasons are not exhaustive")
    residuals, innovations, residual_accounting = residual_tables(frames, diagnostics, raw, config)
    cross = []
    for raw_n in range(5):
        for available_n in range(5):
            selected = [r for r in attempts if r["raw_available_count"] == raw_n and r["b0_available_count"] == available_n]
            if selected:
                cross.append(dict(raw_available_count=raw_n, b0_available_count=available_n, attempts=len(selected),
                                  h2_nonvalid=sum(r["output_type"] != "VALID_ABS" for r in selected),
                                  b0_valid=sum(r["b0_valid"] for r in selected),
                                  h2_nonvalid_b0_valid=sum(r["output_type"] != "VALID_ABS" and r["b0_valid"] for r in selected)))
    invalid = [r for r in attempts if r["output_type"] != "VALID_ABS"]
    conditional_count = sum(r["b0_valid"] for r in invalid)
    longest = max(predictions, key=lambda r: (r["duration_s"], r["attempts"]), default=None)
    summary = dict(
        scope="original_historical_verified_read_only_diagnosis_NOT_algorithm_change",
        source_timestamp_origin=origin, config_sha256=metadata["config_hash"], input_hash=metadata["input_hash"],
        engine_review=dict(entire_source_read=True, lines=len(engine_text.splitlines()),
                           original_source_hash_matched=True,
                           references=[f"{BASELINE.relative_to(WORKSPACE_ROOT).as_posix()}/engine.py:129-168 availability and freshness", f"{BASELINE.relative_to(WORKSPACE_ROOT).as_posix()}/engine.py:79-87 CUSUM and n_bad",
                                       f"{BASELINE.relative_to(WORKSPACE_ROOT).as_posix()}/engine.py:96-106 recovery reference", f"{BASELINE.relative_to(WORKSPACE_ROOT).as_posix()}/engine.py:189-237 recovery before isolation requests",
                                       f"{BASELINE.relative_to(WORKSPACE_ROOT).as_posix()}/engine.py:239-268 final cardinality/geometry/solver gates"]),
        methods=methods, h2_cohorts=cohorts, final_reasons=failures, overlapping_exposures=exposures,
        state_availability_counts=state_counts, raw_availability_comparison=cross,
        conditional_comparison=dict(h2_nonvalid_b0_valid=conditional_count,
                                    h2_nonvalid_denominator=len(invalid), fraction_of_h2_nonvalid=conditional_count / len(invalid) if invalid else None,
                                    b0_valid_denominator=sum(r["b0_valid"] for r in attempts),
                                    fraction_of_b0_valid=conditional_count / sum(r["b0_valid"] for r in attempts) if any(r["b0_valid"] for r in attempts) else None,
                                    h2_nonvalid_b0_nonvalid=len(invalid) - conditional_count,
                                    raw_vs_b0_available_mismatch_frames=sum(r["raw_available_count"] != r["b0_available_count"] for r in attempts)),
        functional_deadlock=dict(
            interpretation="Observed functional recovery bottleneck, not permanent deadlock beyond the log; final-state snapshot proxy, not exact intra-step cause.",
            criterion="PREDICTED_ONLY; isolated>=1 (and separately >=2); fresh+available>=3; available other NORMAL h_eff>=recovery_min_health < min_recovery_anchors; at least one continuing isolated available target; all such targets recovery_nu_norm nonfinite; long contiguous prediction run.",
            healthy_count_scope="Only currently available NORMAL factors; isolated target is excluded automatically. Final snapshot may differ from intra-step recovery reference.",
            long_run_min_attempts=LONG_RUN_ATTEMPTS, long_run_min_duration_s=LONG_RUN_SECONDS,
            all_four_isolated_frames=sum(r["all_four_isolated"] for r in attempts),
            isolated_ge1_frames=sum(r["isolated_count"] >= 1 for r in attempts),
            isolated_ge2_frames=sum(r["isolated_count"] >= 2 for r in attempts),
            structural_signature_ge1_frames=sum(r["functional_signature_ge1"] for r in attempts),
            structural_signature_ge2_frames=sum(r["functional_signature_ge2"] for r in attempts),
            in_long_run_ge1_frames=sum(r["functional_signature_ge1"] and r["in_long_prediction_run"] for r in attempts),
            in_long_run_ge2_frames=sum(r["functional_signature_ge2"] and r["in_long_prediction_run"] for r in attempts),
            all_attempt_denominator=len(attempts), prediction_episode_count=len(predictions), longest_prediction_episode=longest),
        isolation_entry_causes={method: histogram(e["cause"] for e in episodes if e["method"] == method) for method in METHODS},
        isolation_episodes=episodes, prediction_episodes=predictions, b0_residual_summary=residuals,
        b0_prior_innovation_summary=innovations, residual_join_accounting=residual_accounting,
        limitations=[
            "No independently annotated physical events: unrecovered_physical_events=NA for all methods, not zero. Algorithm isolation episodes are not physical events.",
            "Isolation causes are inferred only on adjacent-row entry; exact old per-transition causes were not logged. CUSUM and consecutive-bad may both qualify.",
            "Right-censored means still isolated/predicted at log end, not permanently unrecoverable. Exit to PROBATION is not full NORMAL recovery.",
            "Fresh means accepted surrogate boot=1/source-row identity, not authenticated device freshness. STALE without current input is historical status, not a new stale measurement exclusion.",
            "Stale/isolated/guard exposures overlap: do not add their percentages to 100. Guard frame counts differ from anchor-decision counts.",
            "raw_available_count checks positive projected range and age only; B0 available adds logged identity acceptance; H2 eligibility further removes isolation and uses health-weighted geometry.",
            "Recovery availability is a final-log-state structural proxy, not an exact reconstruction of the internal pre-recovery reference or an isolated causal experiment.",
            "Signed B0 postfit residuals use submitted finite VALID_ABS factors; fitted position absorbs measurement errors. Pooled data mixes bias, motion, and asynchrony and cannot directly estimate sensor baseline noise or unbiased sigma0.",
            "B0 prior innovations are existing finite nu_norm values across all fresh available inputs, including nonvalid attempts; no fabricated prior/raw innovation reconstruction.",
            "Original method_valid ALL errors use approximate static development GT annotations; validity, GT-scored and NEES denominators differ. No GT/phase filtering or parameter fitting/export here.",
            "NEES and ellipse coverage are model diagnostics, not guaranteed calibrated uncertainty. Historical schedule/capture completeness and physical heights remain unverified.",
        ])
    tables = dict(methods=methods, failure_reasons=failures, h2_attempts=attempts, exposures=exposures,
                  state_availability_counts=state_counts, raw_availability_comparison=cross,
                  isolation_episodes=episodes, prediction_episodes=predictions,
                  b0_residual_summary=residuals, b0_prior_innovation_summary=innovations)
    return summary, tables, paths, before


def markdown(summary):
    """生成独立诊断说明，包含全部关键分母与限制，不修改交付报告。"""
    lines = ["# 历史回放只读失败诊断", "", "不重跑算法、不调参、不导出参数。所有数值来自原始 historical_verified 证据。", "",
             "## 五方法 method_valid / ALL", "", "误差单位 m；有效率分母均为全部调度尝试。误差/覆盖率只对原报告 GT-scored 子集。", "",
             "|方法|有效/总尝试|有效率|RMSE|P95|P99|meanNEES|椭圆覆盖率|GT/NEES数|guard帧/站决策|隔离区间/右删失|未恢复物理事件|",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in summary["methods"]:
        lines.append(f"|{r['method']}|{r['valid_count']}/{r['attempts']}|{r['rate']:.4%}|{r['rmse_m']:.6f}|{r['p95_m']:.6f}|{r['p99_m']:.6f}|{r['mean_nees']:.6f}|{r['ellipse_coverage_95']:.4%}|{r['gt_scored_count']}/{r['nees_count']}|{r['geom_guard_frames']}/{r['geom_guard_anchor_decisions']}|{r['observed_isolation_episodes']}/{r['right_censored_isolation_episodes']}|NA|")
    lines += ["", "## H2 非有效与 B0 对照", "", "```json", json.dumps(summary["conditional_comparison"], ensure_ascii=False, indent=2), "```", "",
              "### 分母与原始站数分布", "", "```json", json.dumps(summary["h2_cohorts"], ensure_ascii=False, indent=2), "```", "",
              "### 互斥最终原因", "", "先判冷启动 <3；已跟踪候选 <2；数量足够但 lambda_candidate < lambda_crit；其余为求解/最终几何。不能用笼统 solver_reason 替代此门序。", "",
              "|范围|原因|次数/非有效尝试|比例|", "|---|---|---:|---:|"]
    for r in summary["final_reasons"]:
        lines.append(f"|{r['scope']}|{r['label']}|{r['count']}/{r['denominator']}|{r['percent']:.4f}%|")
    lines += ["", "### 多标签暴露（重叠，不相加）", "", "|范围|单位|标签|次数/分母|比例|", "|---|---|---|---:|---:|"]
    for r in summary["overlapping_exposures"]:
        percentage = f"{r['percent']:.4f}%" if r["percent"] is not None else "NA"
        lines.append(f"|{r['scope']}|{r['unit']}|{r['label']}|{r['count']}/{r['denominator']}|{percentage}|")
    lines += ["", "## 恢复瓶颈与最长连续预测", "", "```json", json.dumps(summary["functional_deadlock"], ensure_ascii=False, indent=2), "```", "",
              "## 相邻行推断的隔离入口", "", "```json", json.dumps(summary["isolation_entry_causes"], ensure_ascii=False, indent=2), "```", "",
              "逐区间起止、阈值、持续行数、退出状态及右删失见 isolation_episodes.csv；完整 H2 每帧证据见 h2_attempts.csv。", "",
              "## B0 残差及先验创新", "", "残差为 z − distance(B0xy)，只连接有效解中已提交且源行身份吻合的因子；创新直接取日志 nu_norm。", "",
              "|量|站点|有限样本|中位数|MAD|1.4826MAD|Q01|Q05|Q25|Q75|Q95|Q99|", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in summary["b0_residual_summary"] + summary["b0_prior_innovation_summary"]:
        values = [r[k] for k in ("median", "mad", "mad_times_1_4826", "q01", "q05", "q25", "q75", "q95", "q99")]
        lines.append(f"|{r['quantity']} ({r['unit']})|{r['anchor_id']}|{r['count']}|" + "|".join("NA" if v is None else f"{v:.6f}" for v in values) + "|")
    lines += ["", "## 边界与只读证明", ""]
    lines.extend("- " + item for item in summary["limitations"])
    lines += ["- evidence_sha256.json 记录所有输入审阅前后 SHA256；全部一致才成功退出。", "- diagnosis.json 与 CSV 为可复现机器可读结果；没有输入副本、配置或参数导出。", ""]
    return "\n".join(lines)


def check_output(path):
    """限制输出在 diagnostics 的子目录；先检查父目录，拒绝非空/符号链接。"""
    path = Path(path).absolute()
    allowed = DIAGNOSTICS
    if path.is_symlink() or allowed.is_symlink() or not path.resolve().is_relative_to(allowed.resolve()) or path.resolve() == allowed.resolve():
        raise ValueError("Output must be a real child directory of this project's diagnostics")
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise FileExistsError("Refusing existing nonempty output; original evidence is never overwritten")
    if not path.parent.is_dir():
        raise FileNotFoundError("Verify and create the output parent first: " + str(path.parent))
    return path


def write_outputs(output, summary, tables, paths, before):
    """只在已检查的新空目录写派生结果；每文件使用排他创建，防止覆盖。"""
    output = check_output(output)
    output.mkdir(exist_ok=True)  # 不使用 parents=True：父目录必须预先验证。
    for name, rows in tables.items():
        if not rows:
            continue
        with (output / (name + ".csv")).open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow({key: json.dumps(clean_json(value), sort_keys=True, ensure_ascii=False) if isinstance(value, (dict, list)) else clean_json(value) for key, value in row.items()})
    with (output / "diagnosis.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(clean_json(summary), ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")
    with (output / "report.md").open("x", encoding="utf-8") as stream:
        stream.write(markdown(summary))
    after = hashes(paths)
    proof = dict(before=before, after=after, all_unchanged=before == after,
                 changed=[path for path in before if before[path] != after.get(path)],
                 diagnosis_script_sha256=hashes([Path(__file__).resolve()])[str(Path(__file__).resolve())])
    with (output / "evidence_sha256.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(proof, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    if before != after:
        raise RuntimeError("Evidence changed during diagnosis: " + ", ".join(proof["changed"]))


def main(argv=None):
    """命令行只提供诊断输出位置，不提供调参/重跑或 GT/phase 筛选入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DIAGNOSTICS / "deadlock_review",
                        help="必须位于 diagnostics 下的新空目录；父目录须预先存在")
    args = parser.parse_args(argv)
    output = check_output(args.output)
    summary, tables, paths, before = build_diagnosis()
    if hashes(paths) != before:
        raise RuntimeError("Evidence changed while analyzing; no output written")
    write_outputs(output, summary, tables, paths, before)
    print(json.dumps(dict(output=str(output), inputs_unchanged=True, methods=len(summary["methods"]),
                          h2_nonvalid=summary["conditional_comparison"]["h2_nonvalid_denominator"],
                          h2_nonvalid_b0_valid=summary["conditional_comparison"]["h2_nonvalid_b0_valid"]), ensure_ascii=False))


if __name__ == "__main__":
    main()
