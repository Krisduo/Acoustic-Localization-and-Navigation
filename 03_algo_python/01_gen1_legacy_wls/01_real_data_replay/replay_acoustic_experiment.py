#!/usr/bin/env python3
"""Replay real acoustic range logs against total-station truth."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# replay 与动态小车仿真共享 RangeEKF、range-only LS 和统计口径。分类归档后
# 两条链路位于相邻目录；这里显式加入动态代码目录，使从仓库根目录直接执行
# 文件的旧用法仍然有效，同时避免复制估计器实现。
DYNAMIC_CART_CODE_DIR = (
    Path(__file__).resolve().parents[1] / "dynamic_cart_simulation"
)
if str(DYNAMIC_CART_CODE_DIR) not in sys.path:
    sys.path.insert(0, str(DYNAMIC_CART_CODE_DIR))

from dynamic_cart_estimators import RangeEKF, RangeOnlyLSLocalizer, empty_range_update_diag
from dynamic_cart_sim import finite_stats
from real_data_io import interpolate_truth, read_acoustic_log, read_anchor_config, read_total_station_truth


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser."""
    parser = argparse.ArgumentParser(description="Replay acoustic range logs with total-station truth")
    parser.add_argument("--anchor-config", required=True)
    parser.add_argument("--truth-csv", required=True)
    parser.add_argument("--acoustic-log", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--group-window-s", type=float, default=0.05)
    parser.add_argument("--max-anchor-time-span-warning-s", type=float, default=0.05)
    parser.add_argument("--range-sigma-m", type=float, default=0.01)
    parser.add_argument("--range-gate-m", type=float, default=0.5)
    parser.add_argument("--ekf-init-from-first-ls", action=argparse.BooleanOptionalAction, default=True)
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """Create output directory with overwrite protection."""
    # replay 结果与仿真结果分开存放，便于报告时明确证据来源。
    out = Path(path_text) if path_text else Path("results/real_data_replay/current/acoustic_replay") / datetime.now().strftime("%Y%m%d_%H%M%S")
    if (out / "results.csv").exists() and not overwrite:
        raise FileExistsError(f"{out}/results.csv exists; use --overwrite or choose another --out")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    return out


def compute_range_errors(log: pd.DataFrame, truth: pd.DataFrame, anchors: pd.DataFrame) -> pd.DataFrame:
    """Compute true range and range error for every raw acoustic row."""
    # replay 的第一步不是定位，而是先把全站仪 truth 插值到每条原始测距的 timestamp。
    interp = interpolate_truth(truth, log["timestamp"].to_numpy(dtype=float))
    anchor_map = anchors.set_index("id")
    rows = []
    for idx, r in log.iterrows():
        aid = int(r["anchor_id"])
        if aid not in anchor_map.index:
            raise ValueError(f"acoustic_log anchor_id={aid} not present in anchor_config")
        a = anchor_map.loc[aid]
        x, y, z = float(interp.loc[idx, "x_tag"]), float(interp.loc[idx, "y_tag"]), float(interp.loc[idx, "z_tag"])
        true_range = math.sqrt((x - float(a["x"])) ** 2 + (y - float(a["y"])) ** 2 + (z - float(a["z"])) ** 2)
        meas = float(r["range_meas"])
        row = dict(r)
        row.update({"range_true": true_range, "range_error": meas - true_range, "x_tag_ref": x, "y_tag_ref": y, "z_tag_ref": z})
        rows.append(row)
    return pd.DataFrame(rows)


def latest_measurements(log: pd.DataFrame, frame_t: float, anchor_ids: list[int], window_s: float) -> dict[int, pd.Series]:
    """Return latest valid measurement per anchor in [frame_t-window_s, frame_t]."""
    # 这里做的是“窗口聚合”，不是严格同步采样；因此 max_anchor_time_span_s 需要单独输出做诊断。
    selected = {}
    lo = frame_t - window_s
    sub = log[(log["timestamp"] <= frame_t) & (log["timestamp"] >= lo) & (log["range_valid"].astype(bool))]
    for aid in anchor_ids:
        g = sub[sub["anchor_id"] == aid]
        if not g.empty:
            selected[aid] = g.iloc[-1]
    return selected


def replay(args: argparse.Namespace) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Path]:
    """Run replay and write outputs."""
    out_dir = ensure_out_dir(args.out, args.overwrite)
    cfg = read_anchor_config(args.anchor_config)
    truth, truth_warnings = read_total_station_truth(args.truth_csv, cfg)
    log = read_acoustic_log(args.acoustic_log)
    raw_ranges = compute_range_errors(log, truth, cfg.anchors)
    raw_ranges.to_csv(out_dir / "raw_range_measurements_with_truth.csv", index=False, encoding="utf-8")

    anchor_ids = [int(x) for x in cfg.anchors["id"].tolist()]
    anchors_xy = cfg.anchors[["x", "y"]].to_numpy(dtype=float)
    first_truth = interpolate_truth(truth, np.array([float(log["timestamp"].min())])).iloc[0]
    init_xy = np.array([first_truth["x_tag"], first_truth["y_tag"]], dtype=float)
    ls = RangeOnlyLSLocalizer(init_xy)
    ekf = None if args.ekf_init_from_first_ls else RangeEKF(init_xy, np.array([0.0, 0.0]))
    ekf_initialized = ekf is not None
    ekf_init_source = "truth_first_sample" if ekf_initialized else "pending_first_ls"
    previous_ls_xy: np.ndarray | None = None
    previous_ls_t: float | None = None
    ekf_velocity_initialized = False
    rows = []
    last_t: float | None = None

    frame_times = np.sort(log["timestamp"].dropna().unique())
    # truth 只在 frame 输出时刻插值一次；后续每个 anchor 的原始 timestamp 仍单独保留。
    frame_truth = interpolate_truth(truth, frame_times)
    for frame_idx, frame_t in enumerate(frame_times):
        selected = latest_measurements(raw_ranges, float(frame_t), anchor_ids, args.group_window_s)
        ranges = np.full(len(anchor_ids), np.nan)
        valid = np.zeros(len(anchor_ids), dtype=bool)
        raw_ts = np.full(len(anchor_ids), np.nan)
        range_true = np.full(len(anchor_ids), np.nan)
        range_error = np.full(len(anchor_ids), np.nan)
        for local_i, aid in enumerate(anchor_ids):
            if aid in selected:
                s = selected[aid]
                ranges[local_i] = float(s["range_meas"])
                valid[local_i] = bool(s["range_valid"])
                raw_ts[local_i] = float(s["timestamp"])
                range_true[local_i] = float(s["range_true"])
                range_error[local_i] = float(s["range_error"])
        finite_raw_ts = raw_ts[np.isfinite(raw_ts)]
        max_anchor_time_span_s = float(np.max(finite_raw_ts) - np.min(finite_raw_ts)) if finite_raw_ts.size >= 2 else 0.0

        trow = frame_truth.iloc[frame_idx]
        true_xy = np.array([float(trow["x_tag"]), float(trow["y_tag"])])
        ls_result = ls.estimate(anchors_xy, ranges, valid, true_xy=true_xy)
        ls_xy = np.asarray(ls_result["xy"], dtype=float)
        if args.ekf_init_from_first_ls and not ekf_initialized and np.all(np.isfinite(ls_xy)):
            # 第一帧 LS 如果已经可用，就用它初始化 EKF；这通常比直接拿 truth 作为初值更公平，也更接近实测。
            ekf = RangeEKF(ls_xy, np.array([0.0, 0.0]))
            ekf_initialized = True
            ekf_init_source = "first_ls"

        diag = empty_range_update_diag("ekf_not_initialized", int(np.sum(valid)))
        if ekf is None:
            ekf_xy = np.array([np.nan, np.nan])
        else:
            if (
                args.ekf_init_from_first_ls
                and not ekf_velocity_initialized
                and previous_ls_xy is not None
                and previous_ls_t is not None
                and np.all(np.isfinite(ls_xy))
                and float(frame_t) > previous_ls_t
            ):
                # 第二帧 LS 差分给 EKF 一个速度初值；如果没有这一步，早期 prediction 往往会明显落后。
                dt_ls = float(frame_t) - previous_ls_t
                ekf.x[2:4] = (ls_xy - previous_ls_xy) / max(dt_ls, 1e-9)
                ekf_velocity_initialized = True
                ekf_init_source = "first_ls_plus_second_ls_velocity"
            if last_t is not None:
                ekf.predict(float(frame_t - last_t))
            if args.ekf_init_from_first_ls and frame_idx == 0 and ekf_init_source == "first_ls":
                diag = empty_range_update_diag("initialized_from_first_ls_no_update", 0)
                diag["accepted"] = True
                diag["accepted_count"] = int(np.sum(valid))
            else:
                diag = ekf.update_ranges(anchors_xy, ranges, valid, args.range_sigma_m, args.range_gate_m, prefit_consistency=True, allow_position_fallback=True)
            last_t = float(frame_t)
            ekf_xy = ekf.x[:2].copy()

        if np.all(np.isfinite(ls_xy)):
            previous_ls_xy = ls_xy.copy()
            previous_ls_t = float(frame_t)
        fallback_used = str(diag["reason"]) == "position_fallback_ls"
        ekf_error = float(np.linalg.norm(ekf_xy - true_xy)) if np.all(np.isfinite(ekf_xy)) else np.nan

        row: dict[str, object] = {
            "timestamp": float(frame_t),
            "frame_output_timestamp_s": float(frame_t),
            "x_true": float(trow["x_tag"]),
            "y_true": float(trow["y_tag"]),
            "z_true": float(trow["z_tag"]),
            "x_est_ls": ls_result["x"],
            "y_est_ls": ls_result["y"],
            "error_ls": ls_result["error"],
            "x_est_acoustic_ekf": float(ekf_xy[0]),
            "y_est_acoustic_ekf": float(ekf_xy[1]),
            "error_acoustic_ekf": ekf_error,
            "valid_anchor_count": int(np.sum(valid)),
            "ls_valid_anchor_count": int(np.sum(valid)),
            "ekf_used_anchor_count": diag["accepted_count"],
            "acoustic_accepted_count": diag["accepted_count"],
            "acoustic_rejected_count": diag["rejected_count"],
            "acoustic_rejected_anchor_ids": diag["rejected_anchor_ids"],
            "acoustic_reject_reasons": diag["reject_reasons"],
            "max_acoustic_innovation_m": diag["max_innovation"],
            "mean_acoustic_innovation_m": diag["mean_innovation"],
            "max_anchor_time_span_s": max_anchor_time_span_s,
            "anchor_time_span_warning": bool(max_anchor_time_span_s > args.max_anchor_time_span_warning_s),
            "fallback_used": fallback_used,
            "fallback_reason": diag["reason"] if fallback_used else "",
            "ekf_initialized": bool(ekf_initialized),
            "ekf_init_source": ekf_init_source,
            "group_window_s": args.group_window_s,
        }
        for local_i, aid in enumerate(anchor_ids):
            row[f"anchor_{aid}_range_true"] = range_true[local_i]
            row[f"anchor_{aid}_range_acoustic_meas"] = ranges[local_i]
            row[f"anchor_{aid}_range_error"] = range_error[local_i]
            row[f"anchor_{aid}_valid"] = bool(valid[local_i])
            row[f"anchor_{aid}_range_timestamp"] = raw_ts[local_i]
            row[f"anchor_{aid}_measurement_timestamp_s"] = raw_ts[local_i]
        rows.append(row)

    results = pd.DataFrame(rows)
    results.to_csv(out_dir / "results.csv", index=False, encoding="utf-8")
    write_debug_tables(out_dir, results)
    summary = write_summary(out_dir, results)
    range_summary = write_range_error_summary(out_dir, raw_ranges)
    write_config_and_readme(out_dir, args, cfg, truth_warnings)
    write_plots(out_dir, results, raw_ranges, cfg.anchors)
    return results, summary, range_summary, out_dir


def write_summary(out_dir: Path, results: pd.DataFrame) -> pd.DataFrame:
    """Write localization summary."""
    rows = []
    for method, col in {"ls": "error_ls", "acoustic_ekf": "error_acoustic_ekf"}.items():
        stats = finite_stats(results[col].to_numpy(dtype=float))
        valid_count = int(np.isfinite(results[col].to_numpy(dtype=float)).sum())
        stats["valid_frame_rate"] = valid_count / max(len(results), 1)
        stats["lost_frame_count"] = int(len(results) - valid_count)
        rows.append({"method": method, **stats})
    summary = pd.DataFrame(rows)
    summary.to_csv(out_dir / "summary.csv", index=False, encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def write_range_error_summary(out_dir: Path, raw_ranges: pd.DataFrame) -> pd.DataFrame:
    """Write per-anchor range error summary."""
    rows = []
    for aid, g in raw_ranges[raw_ranges["range_valid"].astype(bool)].groupby("anchor_id"):
        err = g["range_error"].to_numpy(dtype=float)
        rows.append(
            {
                "anchor_id": int(aid),
                "mean_range_error_m": float(np.mean(err)),
                "std_range_error_m": float(np.std(err)),
                "rmse_range_error_m": float(np.sqrt(np.mean(err * err))),
                "median_range_error_m": float(np.median(err)),
                "p95_abs_range_error_m": float(np.quantile(np.abs(err), 0.95)),
                "max_abs_range_error_m": float(np.max(np.abs(err))),
                "valid_count": int(len(err)),
            }
        )
    out = pd.DataFrame(rows)
    out.to_csv(out_dir / "range_error_by_anchor.csv", index=False, encoding="utf-8")
    return out


def write_debug_tables(out_dir: Path, results: pd.DataFrame) -> None:
    """Write replay-specific debug tables."""
    # replay_diagnostics.csv 侧重帧级质量和时间跨度；ekf_vs_ls_debug.csv 侧重对比 LS 与 EKF 的误差差值。
    diag_cols = [
        "timestamp",
        "ls_valid_anchor_count",
        "ekf_used_anchor_count",
        "acoustic_accepted_count",
        "acoustic_rejected_count",
        "max_anchor_time_span_s",
        "max_acoustic_innovation_m",
        "mean_acoustic_innovation_m",
        "fallback_used",
        "fallback_reason",
        "ekf_initialized",
        "ekf_init_source",
    ]
    results[[c for c in diag_cols if c in results.columns]].to_csv(out_dir / "replay_diagnostics.csv", index=False, encoding="utf-8")

    debug_cols = [
        "timestamp",
        "x_true",
        "y_true",
        "x_est_ls",
        "y_est_ls",
        "error_ls",
        "x_est_acoustic_ekf",
        "y_est_acoustic_ekf",
        "error_acoustic_ekf",
        "max_anchor_time_span_s",
        "acoustic_rejected_anchor_ids",
        "acoustic_reject_reasons",
    ]
    debug = results[[c for c in debug_cols if c in results.columns]].copy()
    debug["error_gap_ekf_minus_ls"] = debug["error_acoustic_ekf"] - debug["error_ls"]
    debug.to_csv(out_dir / "ekf_vs_ls_debug.csv", index=False, encoding="utf-8")


def write_config_and_readme(out_dir: Path, args: argparse.Namespace, cfg: object, truth_warnings: list[str]) -> None:
    """Write run config and README."""
    warnings = list(cfg.warnings) + list(truth_warnings)
    payload = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "command": " ".join(sys.argv),
        "anchor_config": args.anchor_config,
        "truth_csv": args.truth_csv,
        "acoustic_log": args.acoustic_log,
        "group_window_s": args.group_window_s,
        "max_anchor_time_span_warning_s": args.max_anchor_time_span_warning_s,
        "range_sigma_m": args.range_sigma_m,
        "range_gate_m": args.range_gate_m,
        "ekf_init_from_first_ls": args.ekf_init_from_first_ls,
        "warnings": warnings,
        "note": "Replay uses acoustic-only LS/EKF. First version groups latest per-anchor measurements within group_window_s.",
    }
    (out_dir / "run_config.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [
        "# acoustic replay result",
        "",
        "## 输入",
        "",
        f"- anchor_config: `{args.anchor_config}`",
        f"- total_station_truth: `{args.truth_csv}`",
        f"- acoustic_log: `{args.acoustic_log}`",
        "",
        "## 当前实现限制",
        "",
        f"- 第一版定位 replay 按每个 frame timestamp 聚合最近 `{args.group_window_s}` 秒内每个 anchor 的最新有效 range。",
        "- 每条 range 的原始 timestamp 已保留在 `anchor_<id>_range_timestamp` 和 `raw_range_measurements_with_truth.csv`。",
        "- `frame_output_timestamp_s` 是定位输出时刻；`anchor_<id>_measurement_timestamp_s` 是每条 range 的原始测量时刻。",
        "- `max_anchor_time_span_s` 用于诊断同一定位帧中不同 anchor 测量的最大时间跨度。",
        f"- EKF 初始化策略：`ekf_init_from_first_ls={args.ekf_init_from_first_ls}`。",
        "- EKF 是 acoustic-only 2D RangeEKF；z 用于真值 range error 计算，定位输出当前为 x/y。",
        "- 若 truth 缺 yaw，则 prism_to_tag_offset 只做平移补偿。",
        "",
        "## warnings",
        "",
        *(f"- {w}" for w in warnings),
    ]
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_plots(out_dir: Path, results: pd.DataFrame, raw_ranges: pd.DataFrame, anchors: pd.DataFrame) -> None:
    """Write replay diagnostic plots."""
    fig, ax = plt.subplots(figsize=(7, 5), dpi=160)
    ax.plot(results["x_true"], results["y_true"], "k-", label="truth")
    ax.plot(results["x_est_ls"], results["y_est_ls"], ".", label="LS", alpha=0.7)
    ax.plot(results["x_est_acoustic_ekf"], results["y_est_acoustic_ekf"], "-", label="acoustic EKF")
    ax.scatter(anchors["x"], anchors["y"], marker="^", color="tab:red", label="anchors")
    for _, a in anchors.iterrows():
        ax.text(a["x"], a["y"], f" A{int(a['id'])}")
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, alpha=0.3)
    ax.legend()
    ax.set_title("trajectory overlay")
    fig.tight_layout()
    fig.savefig(out_dir / "trajectory_overlay.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    ax.plot(results["timestamp"], results["error_ls"], label="LS")
    ax.plot(results["timestamp"], results["error_acoustic_ekf"], label="acoustic EKF")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("position error (m)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "error_vs_time.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    for aid, g in raw_ranges.groupby("anchor_id"):
        ax.plot(g["timestamp"], g["range_error"], ".", label=f"A{int(aid)}", alpha=0.7)
    ax.axhline(0, color="black", linewidth=1)
    ax.set_xlabel("measurement time (s)")
    ax.set_ylabel("range error (m)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "range_error_vs_time.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4), dpi=160)
    ax.hist(raw_ranges["range_error"].dropna(), bins=30, color="#5b8def", alpha=0.85)
    ax.set_xlabel("range error (m)")
    ax.set_ylabel("count")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "range_error_histogram.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
    for aid in anchors["id"].astype(int):
        col = f"anchor_{aid}_range_error"
        if col in results:
            ax.plot(results["timestamp"], results[col], ".", label=f"A{aid}", alpha=0.7)
    ax.axhline(0, color="black", linewidth=1)
    ax.set_xlabel("frame time (s)")
    ax.set_ylabel("selected range residual (m)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "anchor_residuals_vs_time.png")
    plt.close(fig)

    debug_path = out_dir / "ekf_vs_ls_debug.csv"
    if debug_path.exists():
        debug = pd.read_csv(debug_path)
        fig, ax = plt.subplots(figsize=(8, 4), dpi=160)
        ax.plot(debug["timestamp"], debug["error_gap_ekf_minus_ls"], marker="o")
        ax.axhline(0, color="black", linewidth=1)
        ax.set_xlabel("time (s)")
        ax.set_ylabel("EKF error - LS error (m)")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        fig.savefig(out_dir / "ekf_vs_ls_error_gap.png")
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
        ax.scatter(debug["max_anchor_time_span_s"], debug["error_gap_ekf_minus_ls"], alpha=0.8)
        ax.axhline(0, color="black", linewidth=1)
        ax.set_xlabel("max anchor time span (s)")
        ax.set_ylabel("EKF error - LS error (m)")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        fig.savefig(out_dir / "anchor_time_span_vs_error.png")
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.scatter(results["mean_acoustic_innovation_m"], results["error_acoustic_ekf"], alpha=0.8, label="mean innovation")
    ax.scatter(results["max_acoustic_innovation_m"], results["error_acoustic_ekf"], alpha=0.8, label="max innovation")
    ax.set_xlabel("innovation (m)")
    ax.set_ylabel("EKF position error (m)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "innovation_vs_error.png")
    plt.close(fig)


def main() -> None:
    """CLI entry point."""
    args = build_parser().parse_args()
    results, summary, range_summary, out_dir = replay(args)
    print(f"acoustic replay complete: {out_dir / 'results.csv'}")
    print(summary[["method", "mean_error_m", "p95_error_m", "valid_frame_rate"]].to_string(index=False))
    print(range_summary.to_string(index=False))


if __name__ == "__main__":
    main()
