#!/usr/bin/env python3
"""Analyze dynamic_cart_sim outputs.

The analyzer is intentionally read-only for experiment results. It scans batch
and single-case outputs, writes derived CSV tables, figures, and a markdown
sanity-check report into a new analysis directory.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
from datetime import datetime
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


MAIN_METHODS = ["ls", "acoustic_ekf"]
OPTIONAL_METHODS = ["uwb_ekf", "fusion_ekf"]
METHODS = MAIN_METHODS + OPTIONAL_METHODS
ERROR_COLS = ["mean_error_m", "rmse_m", "median_error_m", "p90_error_m", "p95_error_m", "p99_error_m", "max_error_m"]


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="Analyze dynamic_cart_sim results")
    parser.add_argument(
        "inputs",
        nargs="*",
        help="Optional additional dynamic_cart single or batch result directories",
    )
    parser.add_argument(
        "--out-root",
        # 分析产物继续归入动态小车结果区，避免分析图表散落到代码目录。
        default="results/dynamic_cart_simulation/current/dynamic_cart_analysis",
        help="analysis output root",
    )
    parser.add_argument(
        "--out-dir",
        default="",
        help="exact analysis output directory; overrides --out-root timestamp directory",
    )
    parser.add_argument(
        "--no-default-inputs",
        action="store_true",
        help="only analyze explicitly provided input directories",
    )
    parser.add_argument(
        "--overwrite-output",
        action="store_true",
        help="replace an existing analysis output directory",
    )
    return parser.parse_args()


def require_dir(path: Path) -> None:
    """Raise a clear error if an input directory is missing."""
    if not path.exists():
        raise FileNotFoundError(f"input directory does not exist: {path}")
    if not path.is_dir():
        raise NotADirectoryError(f"input path is not a directory: {path}")


def is_under(path: Path, parent: Path) -> bool:
    """Return true if path is under parent."""
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def read_csv_checked(path: Path) -> pd.DataFrame:
    """Read CSV with a clear error message."""
    if not path.exists():
        raise FileNotFoundError(f"required file missing: {path}")
    try:
        return pd.read_csv(path)
    except Exception as exc:
        raise RuntimeError(f"failed to read CSV: {path}: {exc}") from exc


def discover_inputs(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """Discover batch_summary.csv files and non-batch single case directories."""
    for p in paths:
        require_dir(p)
    batch_files = sorted({p for root in paths for p in root.rglob("batch_summary.csv")})
    batch_dirs = [p.parent for p in batch_files]
    single_dirs: set[Path] = set()
    for root in paths:
        if (root / "summary.csv").exists() and (root / "results.csv").exists() and not any(is_under(root, b) for b in batch_dirs):
            single_dirs.add(root)
        for summary in root.rglob("summary.csv"):
            case_dir = summary.parent
            if (case_dir / "results.csv").exists() and not any(is_under(case_dir, b) for b in batch_dirs):
                single_dirs.add(case_dir)
    if not batch_files and not single_dirs:
        raise FileNotFoundError(f"no batch_summary.csv or single case summary.csv/results.csv found in: {paths}")
    return batch_files, sorted(single_dirs)


def normalize_summary(df: pd.DataFrame, source_path: Path, source_kind: str) -> pd.DataFrame:
    """Normalize a summary table and add source columns."""
    out = df.copy()
    required = {"trajectory_type", "speed_mps", "measurement_mode", "poll_interval_s", "method", "mean_error_m", "p95_error_m", "valid_frame_rate"}
    missing = required - set(out.columns)
    if missing:
        raise ValueError(f"{source_path} missing required summary columns: {sorted(missing)}")
    out["source_path"] = str(source_path)
    out["source_kind"] = source_kind
    if "error_source_config" not in out.columns:
        out["error_source_config"] = "unknown"
    for col in ERROR_COLS + ["valid_frame_rate", "lost_frame_count", "speed_mps", "poll_interval_s"]:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def load_all(paths: list[Path]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load batch summaries and single case summaries/results."""
    batch_files, single_dirs = discover_inputs(paths)
    summary_parts = []
    result_parts = []
    for path in batch_files:
        summary_parts.append(normalize_summary(read_csv_checked(path), path, "batch"))
    for case_dir in single_dirs:
        summary = normalize_summary(read_csv_checked(case_dir / "summary.csv"), case_dir / "summary.csv", "single")
        results = read_csv_checked(case_dir / "results.csv")
        results["source_path"] = str(case_dir / "results.csv")
        result_parts.append(results)
        summary["case_dir"] = str(case_dir)
        if not results.empty:
            summary["nlos_frame_rate"] = float((results.get("nlos_anchor_count", pd.Series(dtype=float)).fillna(0) > 0).mean())
            summary["dropout_frame_rate"] = float((results.get("dropout_anchor_count", pd.Series(dtype=float)).fillna(0) > 0).mean())
            summary["mean_valid_anchor_count"] = float(results.get("valid_anchor_count", pd.Series(dtype=float)).mean())
        summary_parts.append(summary)
    summary_df = pd.concat(summary_parts, ignore_index=True)
    results_df = pd.concat(result_parts, ignore_index=True) if result_parts else pd.DataFrame()
    return summary_df, results_df


def mode_label(df: pd.DataFrame) -> pd.Series:
    """Build sync/polling label."""
    return np.where(
        df["measurement_mode"].astype(str) == "sync",
        "sync",
        "polling_" + (df["poll_interval_s"].fillna(0) * 1000).round().astype(int).astype(str) + "ms",
    )


def method_comparison(summary: pd.DataFrame) -> pd.DataFrame:
    """Aggregate metrics by method."""
    return (
        summary.groupby("method", as_index=False)
        .agg(
            mean_error_m=("mean_error_m", "mean"),
            median_mean_error_m=("mean_error_m", "median"),
            p95_error_m=("p95_error_m", "mean"),
            max_error_m=("max_error_m", "mean"),
            valid_frame_rate=("valid_frame_rate", "mean"),
            case_count=("method", "size"),
        )
        .sort_values("mean_error_m")
    )


def primary_tracking_method(summary: pd.DataFrame) -> str:
    """Use optional fusion when present; otherwise use acoustic EKF as main tracking method.

    这只是分析侧的主方法选择，不会改变原始 CSV；它的作用是让 sanity check 优先看当前批次真正存在的主线方法。
    """
    methods = set(summary["method"].dropna().astype(str))
    return "fusion_ekf" if "fusion_ekf" in methods else "acoustic_ekf"


def speed_sweep(summary: pd.DataFrame) -> pd.DataFrame:
    """Aggregate by speed and method."""
    return (
        summary.groupby(["speed_mps", "method"], as_index=False)
        .agg(mean_error_m=("mean_error_m", "mean"), p95_error_m=("p95_error_m", "mean"), valid_frame_rate=("valid_frame_rate", "mean"), case_count=("method", "size"))
        .sort_values(["speed_mps", "method"])
    )


def polling_sweep(summary: pd.DataFrame) -> pd.DataFrame:
    """Aggregate by measurement mode and method."""
    df = summary.copy()
    df["mode_label"] = mode_label(df)
    return (
        df.groupby(["mode_label", "measurement_mode", "poll_interval_s", "method"], as_index=False)
        .agg(mean_error_m=("mean_error_m", "mean"), p95_error_m=("p95_error_m", "mean"), valid_frame_rate=("valid_frame_rate", "mean"), case_count=("method", "size"))
        .sort_values(["measurement_mode", "poll_interval_s", "method"])
    )


def delay_sweep(results: pd.DataFrame) -> pd.DataFrame:
    """Aggregate delay-related metrics if results are available."""
    if results.empty or "measurement_delay_s" not in results:
        return pd.DataFrame()
    rows = []
    for delay, g in results.groupby("measurement_delay_s"):
        rows.append(
            {
                "measurement_delay_s": delay,
                "position_error_without_delay_compensation_mean": pd.to_numeric(g.get("position_error_without_delay_compensation"), errors="coerce").mean(),
                "frame_count": len(g),
            }
        )
    return pd.DataFrame(rows).sort_values("measurement_delay_s")


def nlos_dropout_table(summary: pd.DataFrame, results: pd.DataFrame) -> pd.DataFrame:
    """Aggregate NLOS/dropout diagnostics."""
    rows = []
    if not results.empty and {"nlos_anchor_count", "dropout_anchor_count"}.issubset(results.columns):
        rows.append(
            {
                "source": "single_results",
                "frame_count": len(results),
                "nlos_frame_rate": float((pd.to_numeric(results["nlos_anchor_count"], errors="coerce").fillna(0) > 0).mean()),
                "dropout_frame_rate": float((pd.to_numeric(results["dropout_anchor_count"], errors="coerce").fillna(0) > 0).mean()),
                "mean_valid_anchor_count": float(pd.to_numeric(results.get("valid_anchor_count"), errors="coerce").mean()),
                "ls_mean_error_m": float(pd.to_numeric(results.get("error_ls"), errors="coerce").mean()),
                "acoustic_ekf_mean_error_m": float(pd.to_numeric(results.get("error_acoustic_ekf"), errors="coerce").mean()),
                "fusion_ekf_mean_error_m": float(pd.to_numeric(results.get("error_fusion_ekf"), errors="coerce").mean()),
            }
        )
    if "error_source_config" in summary:
        cfg = summary[summary["error_source_config"].astype(str).str.contains("nlos|drop", case=False, na=False)]
        if not cfg.empty:
            for method, g in cfg.groupby("method"):
                rows.append(
                    {
                        "source": "summary_error_source_config",
                        "method": method,
                        "case_count": len(g),
                        "mean_error_m": g["mean_error_m"].mean(),
                        "p95_error_m": g["p95_error_m"].mean(),
                        "valid_frame_rate": g["valid_frame_rate"].mean(),
                    }
                )
    return pd.DataFrame(rows)


def monotonic_non_decreasing(values: list[float], tolerance: float = 1e-9) -> bool:
    """Check non-decreasing sequence with tolerance."""
    vals = [v for v in values if np.isfinite(v)]
    return len(vals) >= 2 and all(b + tolerance >= a for a, b in zip(vals, vals[1:]))


def build_sanity(summary: pd.DataFrame, results: pd.DataFrame) -> pd.DataFrame:
    """Build sanity check table."""
    rows = []

    def add(check: str, status: str, metric: str, value: object, expected: str, note: str) -> None:
        rows.append({"check": check, "status": status, "metric": metric, "value": value, "expected": expected, "note": note})

    ideal_mask = summary["source_path"].astype(str).str.contains("sanity_ideal", na=False)
    if "experiment_group" in summary:
        ideal_mask = ideal_mask | (summary["experiment_group"].astype(str) == "clean_baseline")
    ideal = summary[ideal_mask]
    if ideal.empty:
        add("ideal case near zero", "NEEDS_DATA", "best_mean_error_m", "", "near 0 with zero noise/offset/dropout/NLOS/delay", "未发现 sanity_ideal case，建议补跑。")
    else:
        best = ideal["mean_error_m"].min()
        add("ideal case near zero", "PASS" if best < 1e-4 else "WARN", "best_mean_error_m", best, "< 1e-4 m", "ideal case 应接近 0；若不接近，需检查模型或滤波初始化。")

    # 当前主线默认是 acoustic-only；如果 batch 里出现 fusion_ekf，只把它当 optional multimodal 对照。
    tracking_method = primary_tracking_method(summary)
    poll = polling_sweep(summary)
    tracking_poll = poll[poll["method"] == tracking_method].sort_values("poll_interval_s")
    sync_mean = tracking_poll[tracking_poll["measurement_mode"] == "sync"]["mean_error_m"].mean()
    polling_mean = tracking_poll[tracking_poll["measurement_mode"] == "polling"]["mean_error_m"].mean()
    add(
        "sync vs polling",
        "PASS" if np.isfinite(sync_mean) and np.isfinite(polling_mean) and polling_mean >= sync_mean * 0.95 else "WARN",
        f"{tracking_method}_mean_sync_vs_polling",
        f"sync={sync_mean:.6g}, polling={polling_mean:.6g}",
        "polling usually >= sync under motion, but noise can mask effect",
        "当前批次中随机 NLOS/dropout 可能掩盖轮询误差。",
    )

    speed = speed_sweep(summary)
    tracking_speed = speed[speed["method"] == tracking_method].sort_values("speed_mps")
    speed_values = tracking_speed["mean_error_m"].tolist()
    add(
        "speed higher increases error",
        "PASS" if monotonic_non_decreasing(speed_values, tolerance=0.01) else "WARN",
        f"{tracking_method}_mean_by_speed",
        "; ".join(f"{r.speed_mps:g}:{r.mean_error_m:.6g}" for r in tracking_speed.itertuples()),
        "non-decreasing trend or at least no strong contradiction",
        "速度趋势用于 sanity 和实验设计，真实结论仍需全站仪实测验证。",
    )

    polling_only = tracking_poll[tracking_poll["measurement_mode"] == "polling"].sort_values("poll_interval_s")
    poll_values = polling_only["mean_error_m"].tolist()
    add(
        "poll interval increases error",
        "PASS" if monotonic_non_decreasing(poll_values, tolerance=0.01) else "WARN",
        f"{tracking_method}_mean_by_poll_interval",
        "; ".join(f"{r.poll_interval_s:g}:{r.mean_error_m:.6g}" for r in polling_only.itertuples()),
        "larger poll interval should not systematically improve error",
        "随机误差可能比 polling 动态误差更大。",
    )

    comp = method_comparison(summary)
    ls = comp.loc[comp["method"] == "ls", "p95_error_m"].mean()
    aekf = comp.loc[comp["method"] == "acoustic_ekf", "p95_error_m"].mean()
    add(
        "EKF improves stability over LS",
        "PASS" if np.isfinite(ls) and np.isfinite(aekf) and aekf <= ls else "WARN",
        "p95_error_ls_vs_acoustic_ekf",
        f"ls={ls:.6g}, acoustic_ekf={aekf:.6g}",
        "acoustic EKF p95 <= LS p95",
        "EKF 是否提升稳定性看 p95/max，比 mean 更敏感。",
    )

    fusion = comp.loc[comp["method"] == "fusion_ekf", "mean_error_m"].mean()
    acoustic = comp.loc[comp["method"] == "acoustic_ekf", "mean_error_m"].mean()
    uwb = comp.loc[comp["method"] == "uwb_ekf", "mean_error_m"].mean()
    if np.isfinite(fusion) and np.isfinite(uwb):
        add(
            "optional fusion beats acoustic and UWB",
            "PASS" if fusion <= min(acoustic, uwb) else "WARN",
            "mean_error_fusion_vs_single_sensor",
            f"fusion={fusion:.6g}, acoustic={acoustic:.6g}, uwb={uwb:.6g}",
            "fusion mean <= both acoustic and UWB",
            "这是 optional multimodal extension，不属于 acoustic-only main result。",
        )
    else:
        add(
            "optional fusion beats acoustic and UWB",
            "OPTIONAL_DISABLED",
            "mean_error_fusion_vs_single_sensor",
            "uwb_ekf/fusion_ekf not present",
            "optional methods are absent in acoustic-only runs",
            "当前报告只分析 acoustic-only main results。",
        )

    # PASS / WARN / FAIL 只做轻量 sanity，不替代人工审查；目的是快速发现明显反常或输入污染。
    nlos = nlos_dropout_table(summary, results)
    if nlos.empty:
        add("NLOS/dropout degrades LS", "NEEDS_DATA", "nlos_dropout", "", "paired clean vs NLOS/dropout cases", "缺少可配对 clean/NLOS sweep。")
    else:
        ls_summary = comp.loc[comp["method"] == "ls", "mean_error_m"].mean()
        tracking_summary = comp.loc[comp["method"] == tracking_method, "mean_error_m"].mean()
        add(
            "NLOS/dropout degrades LS",
            "WARN" if np.isfinite(ls_summary) and np.isfinite(tracking_summary) and ls_summary > tracking_summary else "NEEDS_DATA",
            f"ls_vs_{tracking_method}_under_error_sources",
            f"ls={ls_summary:.6g}, {tracking_method}={tracking_summary:.6g}",
            "LS should be more sensitive than gated EKF under NLOS/dropout",
            "当前默认 batch 全部含 nlos/dropout，仍需补 paired clean baseline。",
        )

    return pd.DataFrame(rows)


def save_plot_method(out_dir: Path, table: pd.DataFrame) -> None:
    """Plot method comparison."""
    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.bar(table["method"], table["mean_error_m"], color=["#5b8def", "#24a148", "#ff9f1c", "#7c3aed"][: len(table)])
    ax.set_ylabel("mean error (m)")
    ax.set_title("method comparison")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "method_comparison_bar.png")
    plt.close(fig)


def save_line_plot(out_dir: Path, table: pd.DataFrame, x: str, y: str, name: str, title: str, xlabel: str) -> None:
    """Plot method-wise line chart."""
    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=160)
    for method, g in table.groupby("method"):
        g = g.sort_values(x)
        ax.plot(g[x], g[y], marker="o", label=method)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(y)
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / name)
    plt.close(fig)


def save_bar_by_category(out_dir: Path, summary: pd.DataFrame, category: str, name: str, title: str) -> None:
    """Plot mean error by categorical field and method."""
    table = summary.groupby([category, "method"], as_index=False)["mean_error_m"].mean()
    categories = list(table[category].dropna().unique())
    methods = [m for m in METHODS if m in set(table["method"])]
    x = np.arange(len(categories))
    width = 0.18
    fig, ax = plt.subplots(figsize=(8, 4.4), dpi=160)
    for i, method in enumerate(methods):
        vals = []
        for cat in categories:
            v = table[(table[category] == cat) & (table["method"] == method)]["mean_error_m"]
            vals.append(float(v.mean()) if len(v) else np.nan)
        ax.bar(x + (i - (len(methods) - 1) / 2) * width, vals, width, label=method)
    ax.set_xticks(x)
    ax.set_xticklabels(categories)
    ax.set_ylabel("mean error (m)")
    ax.set_title(title)
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / name)
    plt.close(fig)


def save_gain_plot(out_dir: Path, summary: pd.DataFrame, baseline_method: str, filename: str, title: str) -> None:
    """Plot fusion gain over a baseline method."""
    keys = ["trajectory_type", "speed_mps", "measurement_mode", "poll_interval_s", "error_source_config"]
    pivot = summary.pivot_table(index=keys, columns="method", values="mean_error_m", aggfunc="mean").reset_index()
    if baseline_method not in pivot or "fusion_ekf" not in pivot:
        pd.DataFrame().to_csv(out_dir / filename.replace(".png", ".csv"), index=False)
        return
    pivot["gain_m"] = pivot[baseline_method] - pivot["fusion_ekf"]
    table = pivot.groupby("speed_mps", as_index=False)["gain_m"].mean()
    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.axhline(0, color="black", linewidth=1)
    ax.bar(table["speed_mps"].astype(str), table["gain_m"], color=np.where(table["gain_m"] >= 0, "#24a148", "#e76f51"))
    ax.set_xlabel("speed (m/s)")
    ax.set_ylabel("baseline mean error - fusion mean error (m)")
    ax.set_title(title)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / filename)
    plt.close(fig)
    pivot.to_csv(out_dir / filename.replace(".png", ".csv"), index=False)


def save_valid_rate(out_dir: Path, table: pd.DataFrame) -> None:
    """Plot valid frame rate by method."""
    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.bar(table["method"], table["valid_frame_rate"], color="#0077b6")
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("valid frame rate")
    ax.set_title("valid frame rate summary")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "valid_frame_rate_summary.png")
    plt.close(fig)


def write_report(
    out_dir: Path,
    summary: pd.DataFrame,
    sanity: pd.DataFrame,
    method_table: pd.DataFrame,
    speed_table: pd.DataFrame,
    polling_table: pd.DataFrame,
    delay_table: pd.DataFrame,
    nlos_table: pd.DataFrame,
    inputs: list[Path],
) -> None:
    """Write markdown analysis report."""
    def markdown_table(df: pd.DataFrame, max_rows: int = 20) -> str:
        if df.empty:
            return "_无数据_"
        show = df.head(max_rows).copy()
        cols = list(show.columns)
        lines = ["| " + " | ".join(cols) + " |", "| " + " | ".join(["---"] * len(cols)) + " |"]
        for _, row in show.iterrows():
            vals = []
            for col in cols:
                val = row[col]
                if isinstance(val, float):
                    vals.append("" if not np.isfinite(val) else f"{val:.6g}")
                else:
                    vals.append(str(val))
            lines.append("| " + " | ".join(vals) + " |")
        return "\n".join(lines)

    def status_line(check: str) -> str:
        row = sanity[sanity["check"] == check]
        if row.empty:
            return "未检查"
        r = row.iloc[0]
        return f"{r['status']}，{r['metric']}={r['value']}。{r['note']}"

    main_table = method_table[method_table["method"].isin(MAIN_METHODS)].copy()
    optional_table = method_table[method_table["method"].isin(OPTIONAL_METHODS)].copy()
    best_method = main_table.iloc[0]["method"] if not main_table.empty else "N/A"
    summary_methods = set(summary["method"].dropna().astype(str))
    lines = [
        "# dynamic_cart 结果分析报告",
        "",
        f"生成时间：{datetime.now().isoformat(timespec='seconds')}",
        "",
        "## 输入目录",
        "",
        *[f"- `{p}`" for p in inputs],
        "",
        "## 总体概况",
        "",
        f"- 汇总行数：{len(summary)}",
        f"- 覆盖方法：{', '.join(sorted(summary['method'].dropna().unique()))}",
        f"- acoustic-only main methods：{', '.join([m for m in MAIN_METHODS if m in summary_methods])}",
        f"- optional multimodal methods：{', '.join([m for m in OPTIONAL_METHODS if m in summary_methods]) or '未启用'}",
        f"- 当前 acoustic-only 主结果平均误差最小的方法：`{best_method}`",
        "",
        "## sanity check 结论",
        "",
        f"- ideal case 是否接近 0 误差：{status_line('ideal case near zero')}",
        f"- sync 和 polling 是否有符合预期的差异：{status_line('sync vs polling')}",
        f"- 速度升高是否导致误差升高：{status_line('speed higher increases error')}",
        f"- polling interval 增大是否导致误差升高：{status_line('poll interval increases error')}",
        f"- NLOS/dropout 是否使 LS 明显变差：{status_line('NLOS/dropout degrades LS')}",
        f"- EKF 是否真正提升稳定性：{status_line('EKF improves stability over LS')}",
        f"- optional fusion EKF 是否稳定优于 acoustic EKF 和 UWB EKF：{status_line('optional fusion beats acoustic and UWB')}",
        "",
        "## acoustic-only main results",
        "",
        markdown_table(main_table),
        "",
        "## optional multimodal extension",
        "",
        markdown_table(optional_table),
        "",
        "## 结果边界",
        "",
        "- 该仿真是轻量级动态误差注入仿真，不是完整声场仿真。",
        "- 不能用该结果宣称真实声学模组精度。",
        "- 当前主要价值是指导全站仪实测实验设计：速度、轮询测距、时间延迟、NLOS 假峰和 anchor dropout 应如何配置和记录。",
        "- UWB/IMU/fusion 是 optional future extension；默认 acoustic-only 报告不应把它们作为当前主结果。",
        "- 如果 optional fusion 不是最优，应优先检查 measurement covariance、innovation gate、异步更新逻辑和错误源配对实验，不应强行美化。",
        "",
        "## 下一步建议补跑",
        "",
        "- paired ideal/clean baseline：`sigma=0, offset=0, delay=0, dropout=0, nlos=0`，用于确认几何和滤波下限。",
        "- 单因素 delay sweep：`measurement_delay_s = 0 / 0.05 / 0.10 / 0.20`。",
        "- 单因素 NLOS/dropout sweep：分别只开 NLOS、只开 dropout、二者都开。",
        "- 全站仪实测前可继续补更长时长 batch，用于检查长时间漂移和失效恢复。",
        "- 全站仪对接前增加真实 anchor 坐标配置和 truth CSV 重放。",
    ]
    (out_dir / "dynamic_cart_analysis_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """CLI entry point."""
    args = parse_args()
    # 默认只读取同一实验类型的结果，防止误把波形级 tracking5 结果纳入公平对照。
    default_inputs = [] if args.no_default_inputs else [
        Path("results/dynamic_cart_simulation/current/dynamic_cart_sim"),
        Path("results/dynamic_cart_simulation/current/dynamic_cart_sim_batch_smoke"),
    ]
    inputs = default_inputs + [Path(p) for p in args.inputs]
    if not inputs:
        raise ValueError("no input directories provided; remove --no-default-inputs or pass at least one result directory")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir) if args.out_dir else Path(args.out_root) / timestamp
    if out_dir.exists() and args.overwrite_output:
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)

    summary, results = load_all(inputs)
    summary["mode_label"] = mode_label(summary)
    summary.to_csv(out_dir / "all_dynamic_cart_summary_rows.csv", index=False, encoding="utf-8")
    if not results.empty:
        results.to_csv(out_dir / "all_dynamic_cart_single_results_rows.csv", index=False, encoding="utf-8")

    sanity = build_sanity(summary, results)
    method_table = method_comparison(summary)
    speed_table = speed_sweep(summary)
    polling_table = polling_sweep(summary)
    delay_table = delay_sweep(results)
    nlos_table = nlos_dropout_table(summary, results)

    sanity.to_csv(out_dir / "sanity_check_table.csv", index=False, encoding="utf-8")
    method_table.to_csv(out_dir / "method_comparison_table.csv", index=False, encoding="utf-8")
    speed_table.to_csv(out_dir / "speed_sweep_table.csv", index=False, encoding="utf-8")
    polling_table.to_csv(out_dir / "polling_sweep_table.csv", index=False, encoding="utf-8")
    if not delay_table.empty:
        delay_table.to_csv(out_dir / "delay_sweep_table.csv", index=False, encoding="utf-8")
    if not nlos_table.empty:
        nlos_table.to_csv(out_dir / "nlos_dropout_table.csv", index=False, encoding="utf-8")

    save_plot_method(out_dir, method_table)
    save_line_plot(out_dir, speed_table, "speed_mps", "mean_error_m", "speed_vs_error.png", "speed vs error", "speed (m/s)")
    save_line_plot(out_dir, polling_table, "poll_interval_s", "mean_error_m", "polling_interval_vs_error.png", "polling interval vs error", "poll interval (s)")
    save_bar_by_category(out_dir, summary, "trajectory_type", "trajectory_type_vs_error.png", "trajectory type vs error")
    save_gain_plot(out_dir, summary, "acoustic_ekf", "fusion_gain_over_acoustic.png", "fusion gain over acoustic EKF")
    save_gain_plot(out_dir, summary, "uwb_ekf", "fusion_gain_over_uwb.png", "fusion gain over UWB EKF")
    save_valid_rate(out_dir, method_table)
    write_report(out_dir, summary, sanity, method_table, speed_table, polling_table, delay_table, nlos_table, inputs)

    metadata = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "inputs": [str(p) for p in inputs],
        "summary_rows": int(len(summary)),
        "single_result_rows": int(len(results)),
    }
    (out_dir / "analysis_config.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(out_dir)
    print(sanity[["check", "status", "metric", "value"]].to_string(index=False))


if __name__ == "__main__":
    main()
