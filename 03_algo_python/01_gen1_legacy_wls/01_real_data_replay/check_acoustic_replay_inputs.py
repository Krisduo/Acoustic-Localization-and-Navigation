#!/usr/bin/env python3
"""Preflight checks for acoustic replay input files.

This script validates anchor_config.yaml, total_station_truth.csv, and
acoustic_log.csv before running replay_acoustic_experiment.py. It does not run
localization; it only catches input format, timestamp, mapping, and basic range
quality problems early.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from real_data_io import interpolate_truth, read_acoustic_log, read_anchor_config, read_total_station_truth


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser."""
    parser = argparse.ArgumentParser(description="Check acoustic replay input files")
    parser.add_argument("--anchor-config", required=True)
    parser.add_argument("--truth-csv", required=True)
    parser.add_argument("--acoustic-log", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--group-window-s", type=float, default=0.05)
    parser.add_argument("--low-valid-ratio-threshold", type=float, default=0.8)
    parser.add_argument("--large-range-bias-m", type=float, default=0.10)
    parser.add_argument("--large-range-limit-m", type=float, default=50.0)
    parser.add_argument("--min-truth-rate-hz", type=float, default=2.0)
    parser.add_argument("--low-frame-anchor-ratio-threshold", type=float, default=0.2)
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """Create output directory with overwrite protection."""
    out = Path(path_text)
    if (out / "input_check_report.md").exists() and not overwrite:
        raise FileExistsError(f"{out}/input_check_report.md exists; use --overwrite or choose another --out")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    return out


def add_issue(issues: list[dict[str, str]], level: str, item: str, detail: str) -> None:
    """Append a structured issue."""
    issues.append({"level": level, "item": item, "detail": detail})


def estimate_rate_hz(timestamps: pd.Series) -> float:
    """Estimate sampling rate from timestamp differences."""
    ts = np.sort(pd.to_numeric(timestamps, errors="coerce").dropna().to_numpy(dtype=float))
    if ts.size < 2:
        return float("nan")
    diffs = np.diff(ts)
    diffs = diffs[diffs > 0]
    if diffs.size == 0:
        return float("nan")
    return float(1.0 / np.median(diffs))


def compute_range_errors(log: pd.DataFrame, truth: pd.DataFrame, anchors: pd.DataFrame) -> pd.DataFrame:
    """计算每条声学记录相对三维真值斜距的误差。

    当前真实数据包中 ``range_meas`` 来自 TOF×声速，等同于 ``range_slant_m``。这里的
    ``range_true`` 也是三维几何真值斜距；保留旧列名是为了兼容既有输出，同时新增
    带 ``_slant_m`` 后缀的明确字段，避免被误读成二维水平距离误差。
    """
    # 预检阶段也先把 truth 插值到每条 acoustic 记录的 timestamp，再看每个 anchor 的原始斜距误差分布。
    interp = interpolate_truth(truth, log["timestamp"].to_numpy(dtype=float))
    anchor_map = anchors.set_index("id")
    rows = []
    for idx, r in log.iterrows():
        row = dict(r)
        aid = int(r["anchor_id"]) if np.isfinite(r["anchor_id"]) else None
        if aid is None or aid not in anchor_map.index:
            row.update({"range_true": np.nan, "range_error": np.nan, "range_true_slant_m": np.nan, "range_error_slant_m": np.nan})
            rows.append(row)
            continue
        a = anchor_map.loc[aid]
        x, y, z = float(interp.loc[idx, "x_tag"]), float(interp.loc[idx, "y_tag"]), float(interp.loc[idx, "z_tag"])
        true_range = math.sqrt((x - float(a["x"])) ** 2 + (y - float(a["y"])) ** 2 + (z - float(a["z"])) ** 2)
        measured_slant = float(r["range_slant_m"] if "range_slant_m" in r else r["range_meas"])
        row.update(
            {
                "range_true": true_range,
                "range_error": measured_slant - true_range,
                "range_true_slant_m": true_range,
                "range_error_slant_m": measured_slant - true_range,
            }
        )
        rows.append(row)
    return pd.DataFrame(rows)


def frame_anchor_counts(log: pd.DataFrame, group_window_s: float) -> pd.DataFrame:
    """Estimate usable anchor count per acoustic output timestamp."""
    # 这个统计用于提前发现 replay 会不会因为时间窗太窄导致同一帧凑不出足够 anchor。
    times = np.sort(log["timestamp"].dropna().unique())
    rows = []
    valid_log = log[log["range_valid"].astype(bool)].copy()
    for t in times:
        sub = valid_log[(valid_log["timestamp"] <= t) & (valid_log["timestamp"] >= t - group_window_s)]
        by_anchor = sub.sort_values("timestamp").drop_duplicates("anchor_id", keep="last")
        ts = by_anchor["timestamp"].to_numpy(dtype=float)
        rows.append(
            {
                "timestamp": float(t),
                "usable_anchor_count": int(len(by_anchor)),
                "max_anchor_time_span_s": float(np.max(ts) - np.min(ts)) if ts.size >= 2 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def check_inputs(args: argparse.Namespace) -> tuple[str, list[dict[str, str]], dict[str, object], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run all checks and return status plus output tables."""
    issues: list[dict[str, str]] = []

    try:
        cfg = read_anchor_config(args.anchor_config)
    except Exception as exc:
        add_issue(issues, "FAIL", "anchor_config", str(exc))
        raise
    for warning in cfg.warnings:
        add_issue(issues, "WARN", "anchor_config", warning)

    anchors = cfg.anchors.copy()
    if len(anchors) < 4:
        add_issue(issues, "FAIL", "anchor_config", f"anchor count < 4: {len(anchors)}")
    if anchors["id"].duplicated().any():
        add_issue(issues, "FAIL", "anchor_config", "anchor id is not unique")
    if cfg.unit.lower() not in {"m", "meter", "meters"}:
        add_issue(issues, "FAIL", "anchor_config", f"unit is not meter: {cfg.unit}")
    if cfg.prism_to_tag_offset is None:
        add_issue(issues, "WARN", "anchor_config", "prism_to_tag_offset missing; default offset may be used")

    try:
        truth, truth_warnings = read_total_station_truth(args.truth_csv, cfg)
    except Exception as exc:
        add_issue(issues, "FAIL", "truth_csv", str(exc))
        raise
    for warning in truth_warnings:
        add_issue(issues, "WARN", "truth_csv", warning)

    truth_raw = pd.read_csv(args.truth_csv)
    if "timestamp" not in truth_raw:
        add_issue(issues, "FAIL", "truth_csv", "missing timestamp")
    if "valid" not in truth_raw:
        add_issue(issues, "WARN", "truth_csv", "valid field missing")
        valid_ratio = 1.0
    else:
        valid_ratio = float(truth_raw["valid"].astype(bool).mean())
    truth_ts = pd.to_numeric(truth_raw.get("timestamp", pd.Series(dtype=float)), errors="coerce")
    if truth_ts.duplicated().any():
        add_issue(issues, "FAIL", "truth_csv", "duplicate timestamp exists")
    if not truth_ts.dropna().is_monotonic_increasing:
        add_issue(issues, "FAIL", "truth_csv", "timestamp is not monotonically increasing")
    truth_nan_count = int(truth_raw.isna().sum().sum())
    if truth_nan_count:
        add_issue(issues, "WARN", "truth_csv", f"NaN cells found: {truth_nan_count}")
    truth_rate_hz = estimate_rate_hz(truth_ts)
    if np.isfinite(truth_rate_hz) and truth_rate_hz < args.min_truth_rate_hz:
        add_issue(issues, "WARN", "truth_csv", f"estimated truth rate is low: {truth_rate_hz:.3g} Hz")

    try:
        log = read_acoustic_log(args.acoustic_log)
    except Exception as exc:
        add_issue(issues, "FAIL", "acoustic_log", str(exc))
        raise
    log_raw = pd.read_csv(args.acoustic_log)
    for col in ["timestamp", "anchor_id", "range_meas", "range_valid"]:
        if col not in log_raw:
            add_issue(issues, "FAIL", "acoustic_log", f"missing {col}")

    known_ids = set(anchors["id"].astype(int).tolist())
    log_ids = set(log["anchor_id"].dropna().astype(int).tolist())
    unknown_ids = sorted(log_ids - known_ids)
    if unknown_ids:
        add_issue(issues, "FAIL", "acoustic_log", f"anchor_id not in config: {unknown_ids}")
    acoustic_ts = log["timestamp"]
    if not acoustic_ts.dropna().is_monotonic_increasing:
        add_issue(issues, "WARN", "acoustic_log", "timestamp is not globally monotonic; async logs may still be usable if sorted")
    acoustic_nan_count = int(log_raw.isna().sum().sum())
    if acoustic_nan_count:
        add_issue(issues, "WARN", "acoustic_log", f"NaN cells found: {acoustic_nan_count}")

    invalid_range = (~np.isfinite(log["range_meas"])) | (log["range_meas"] <= 0) | (log["range_meas"] > args.large_range_limit_m)
    invalid_range_ratio = float(invalid_range.mean()) if len(log) else 1.0
    if invalid_range.any():
        level = "FAIL" if invalid_range_ratio > 0.05 else "WARN"
        add_issue(issues, level, "acoustic_log", f"invalid range_meas ratio={invalid_range_ratio:.3g}")

    truth_min, truth_max = float(truth["timestamp"].min()), float(truth["timestamp"].max())
    acoustic_min, acoustic_max = float(log["timestamp"].min()), float(log["timestamp"].max())
    # 先检查 truth / acoustic 时间区间是否重叠，否则后面的 range_error 只是外推，不适合拿来解释定位误差。
    overlap_min = max(truth_min, acoustic_min)
    overlap_max = min(truth_max, acoustic_max)
    overlap_s = max(0.0, overlap_max - overlap_min)
    if overlap_s <= 0:
        add_issue(issues, "FAIL", "timestamp", "truth and acoustic time ranges do not overlap")
    if acoustic_min < truth_min or acoustic_max > truth_max:
        add_issue(issues, "WARN", "timestamp", "acoustic time range extends outside truth time range")
    max_extrapolation_risk_s = max(max(0.0, truth_min - acoustic_min), max(0.0, acoustic_max - truth_max))

    frame_counts = frame_anchor_counts(log, args.group_window_s)
    low_anchor_ratio = float((frame_counts["usable_anchor_count"] < 3).mean()) if len(frame_counts) else 1.0
    if low_anchor_ratio > args.low_frame_anchor_ratio_threshold:
        add_issue(issues, "FAIL", "acoustic_log", f"frames with usable anchors < 3 ratio={low_anchor_ratio:.3g}")
    elif low_anchor_ratio > 0:
        add_issue(issues, "WARN", "acoustic_log", f"some frames have usable anchors < 3 ratio={low_anchor_ratio:.3g}")
    if frame_counts["max_anchor_time_span_s"].max() > args.group_window_s:
        add_issue(issues, "WARN", "timestamp", "max_anchor_time_span_s exceeds group_window_s")

    checked_log = log[(log["timestamp"] >= truth_min) & (log["timestamp"] <= truth_max)].copy()
    range_errors = compute_range_errors(checked_log, truth, anchors) if not checked_log.empty else pd.DataFrame()
    anchor_rows = []
    for aid in sorted(known_ids):
        g_all = log[log["anchor_id"].astype(int) == aid]
        g_valid = g_all[g_all["range_valid"].astype(bool)]
        ge = range_errors[(range_errors["anchor_id"].astype(int) == aid) & (range_errors["range_valid"].astype(bool))] if not range_errors.empty else pd.DataFrame()
        err = ge["range_error"].dropna().to_numpy(dtype=float) if not ge.empty else np.array([], dtype=float)
        valid_ratio_anchor = float(g_all["range_valid"].astype(bool).mean()) if len(g_all) else 0.0
        if len(g_all) == 0:
            add_issue(issues, "FAIL", "acoustic_log", f"anchor {aid} has no measurements")
        elif valid_ratio_anchor < args.low_valid_ratio_threshold:
            add_issue(issues, "WARN", "acoustic_log", f"anchor {aid} valid ratio is low: {valid_ratio_anchor:.3g}")
        mean_bias = float(np.mean(err)) if err.size else np.nan
        if np.isfinite(mean_bias) and abs(mean_bias) > args.large_range_bias_m:
            add_issue(issues, "WARN", "range_sanity", f"anchor {aid} mean range bias={mean_bias:.3g} m")
        anchor_rows.append(
            {
                "anchor_id": aid,
                "measurement_count": int(len(g_all)),
                "valid_count": int(len(g_valid)),
                "valid_ratio": valid_ratio_anchor,
                "mean_range_error_m": mean_bias,
                "std_range_error_m": float(np.std(err)) if err.size else np.nan,
                "median_range_error_m": float(np.median(err)) if err.size else np.nan,
                "p95_abs_range_error_m": float(np.quantile(np.abs(err), 0.95)) if err.size else np.nan,
                "max_abs_range_error_m": float(np.max(np.abs(err))) if err.size else np.nan,
            }
        )
    anchor_quality = pd.DataFrame(anchor_rows)

    timestamp_quality = pd.DataFrame(
        [
            {"metric": "truth_start_s", "value": truth_min},
            {"metric": "truth_end_s", "value": truth_max},
            {"metric": "acoustic_start_s", "value": acoustic_min},
            {"metric": "acoustic_end_s", "value": acoustic_max},
            {"metric": "overlap_start_s", "value": overlap_min},
            {"metric": "overlap_end_s", "value": overlap_max},
            {"metric": "overlap_duration_s", "value": overlap_s},
            {"metric": "truth_valid_ratio", "value": valid_ratio},
            {"metric": "truth_rate_hz_est", "value": truth_rate_hz},
            {"metric": "acoustic_rate_hz_est", "value": estimate_rate_hz(acoustic_ts)},
            {"metric": "max_extrapolation_risk_s", "value": max_extrapolation_risk_s},
            {"metric": "low_usable_anchor_frame_ratio", "value": low_anchor_ratio},
            {"metric": "max_anchor_time_span_s", "value": float(frame_counts["max_anchor_time_span_s"].max()) if len(frame_counts) else np.nan},
        ]
    )

    has_fail = any(i["level"] == "FAIL" for i in issues)
    has_warn = any(i["level"] == "WARN" for i in issues)
    status = "FAIL" if has_fail else "WARN" if has_warn else "PASS"
    summary = {
        "status": status,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "anchor_count": int(len(anchors)),
        "truth_rows": int(len(truth_raw)),
        "acoustic_rows": int(len(log_raw)),
        "truth_time_range": [truth_min, truth_max],
        "acoustic_time_range": [acoustic_min, acoustic_max],
        "overlap_time_range": [overlap_min, overlap_max],
        "overlap_duration_s": overlap_s,
        "max_extrapolation_risk_s": max_extrapolation_risk_s,
        "low_usable_anchor_frame_ratio": low_anchor_ratio,
        "issues": issues,
    }
    preliminary_range = anchor_quality[
        [
            "anchor_id",
            "mean_range_error_m",
            "std_range_error_m",
            "median_range_error_m",
            "p95_abs_range_error_m",
            "max_abs_range_error_m",
            "valid_count",
        ]
    ].copy()
    return status, issues, summary, anchor_quality, timestamp_quality, preliminary_range


def write_report(out_dir: Path, args: argparse.Namespace, summary: dict[str, object], issues: list[dict[str, str]], anchor_quality: pd.DataFrame, timestamp_quality: pd.DataFrame) -> None:
    """Write markdown report."""
    def md_table(df: pd.DataFrame) -> str:
        if df.empty:
            return "_无数据_"
        cols = list(df.columns)
        lines = ["| " + " | ".join(cols) + " |", "| " + " | ".join(["---"] * len(cols)) + " |"]
        for _, row in df.iterrows():
            vals = []
            for col in cols:
                val = row[col]
                if isinstance(val, float):
                    vals.append("" if not np.isfinite(val) else f"{val:.6g}")
                else:
                    vals.append(str(val))
            lines.append("| " + " | ".join(vals) + " |")
        return "\n".join(lines)

    issue_df = pd.DataFrame(issues)
    lines = [
        "# acoustic replay input check report",
        "",
        f"生成时间：{summary['created_at']}",
        "",
        f"总体判定：**{summary['status']}**",
        "",
        "## 输入文件",
        "",
        f"- anchor_config: `{args.anchor_config}`",
        f"- truth_csv: `{args.truth_csv}`",
        f"- acoustic_log: `{args.acoustic_log}`",
        "",
        "## 时间范围",
        "",
        md_table(timestamp_quality),
        "",
        "## anchor 质量",
        "",
        md_table(anchor_quality),
        "",
        "## issues",
        "",
        md_table(issue_df) if not issue_df.empty else "_无 FAIL/WARN_",
        "",
        "## 是否可以运行 replay_acoustic_experiment.py",
        "",
        "可以。" if summary["status"] != "FAIL" else "不建议。请先修复 FAIL 项。",
    ]
    (out_dir / "input_check_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """CLI entry point."""
    args = build_parser().parse_args()
    out_dir = ensure_out_dir(args.out, args.overwrite)
    status, issues, summary, anchor_quality, timestamp_quality, preliminary_range = check_inputs(args)
    anchor_quality.to_csv(out_dir / "anchor_quality.csv", index=False, encoding="utf-8")
    timestamp_quality.to_csv(out_dir / "timestamp_quality.csv", index=False, encoding="utf-8")
    preliminary_range.to_csv(out_dir / "preliminary_range_error_by_anchor.csv", index=False, encoding="utf-8")
    (out_dir / "input_check_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(out_dir, args, summary, issues, anchor_quality, timestamp_quality)
    print(f"input check complete: {out_dir / 'input_check_report.md'}")
    print(f"status: {status}")
    if issues:
        print(pd.DataFrame(issues).to_string(index=False))


if __name__ == "__main__":
    main()
