#!/usr/bin/env python3
"""留一点基站偏差校正 + Huber LS 的真实静态定位实验。

本脚本对应实验方案阶段 B 中的 ``LS_calibrated_robust``，把上一轮 EKF 大扫描里最有
价值的 LS 组合独立出来复现实验：

- 仍使用 P1--P5 静态真实测距和 2.5 秒聚合窗口，其中当前 ``range_meas`` 按
  ``TOF × 等效声速`` 理解为三维斜距；
- 每次留出一个点作为验证点，只用另外四个点估计 A1--A4 的固定偏差；
- 在验证点上比较 ``LS_raw``、``LS_Huber``、``LS_calibrated`` 和
  ``LS_calibrated_Huber``；
- Huber LS 只基于测距残差迭代重加权，不读取验证点真实 x/y；
- 真值只用于评分、训练折偏差估计和结果报告，避免验证点真值泄漏进估计器。

输出包括逐帧结果、逐点汇总、五点等权宏平均、校准表、输入哈希、图和中文报告。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

# Matplotlib 默认会尝试写用户 home 下的缓存；实验环境可能只允许写项目和 /tmp。
# 在导入 pyplot 前指定可写缓存目录，避免重复运行时出现权限警告。
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from analyze_real_static_ekf_robust import (
    huber_ls,
    load_inputs,
    macro_average,
    training_calibration,
)
from analyze_real_static_ls import finite_metrics, solve_height_aware_ls


METHODS = (
    ("LS_raw", False, False),
    ("LS_Huber", False, True),
    ("LS_calibrated", True, False),
    ("LS_calibrated_Huber", True, True),
)


def build_parser() -> argparse.ArgumentParser:
    """定义实验输入、聚合窗口、Huber 阈值倍率和输出目录。"""
    parser = argparse.ArgumentParser(description="留一点基站偏差校正 + Huber LS 静态实验")
    # 数据根目录显式指向真实回放输入，保证与仿真结果物理隔离。
    parser.add_argument("--data-root", default="experiments/real_data_replay/dataset", help="P1--P5 数据包根目录")
    parser.add_argument("--out", default="", help="输出目录；留空时自动命名")
    parser.add_argument("--group-window-s", type=float, default=2.5, help="异步测距聚合窗口，单位秒")
    parser.add_argument("--huber-sigma-multiplier", type=float, default=2.0, help="Huber 阈值相对训练折稳健 σ 的倍率")
    parser.add_argument("--huber-min-delta-m", type=float, default=0.05, help="Huber 阈值下限，单位米")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖指定结果目录")
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """创建结果目录，只有显式 ``--overwrite`` 才覆盖旧实验。"""
    out = Path(path_text) if path_text else Path("results/real_data_replay/current/real_static_range_study") / (
        datetime.now().strftime("%Y%m%d_%H%M%S") + "__calibrated_huber_ls"
    )
    if out.exists() and not overwrite:
        raise FileExistsError(f"结果目录已存在：{out}；如需覆盖请使用 --overwrite")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "figures").mkdir(exist_ok=True)
    return out


def frame_ranges(frame: pd.Series, anchor_ids: list[int], bias_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """从聚合帧提取四基站测距，并按训练折偏差做可选校正。"""
    ranges = np.array([frame[f"anchor_{anchor_id}_range_m"] for anchor_id in anchor_ids], dtype=float)
    valid = np.isfinite(ranges)
    # bias_m 的下标固定为 anchor_id-1；anchor ID 不改成 0--3，避免和数据包约定混淆。
    return ranges - bias_m, valid


def evaluate_point(
    point_id: str,
    payload: dict[str, object],
    bias_estimate_m: np.ndarray,
    sigma_m: float,
    huber_delta_m: float,
) -> pd.DataFrame:
    """在一个被留出的验证点上运行四种 LS 方法。

    偏差和 ``sigma_m`` 已由训练点估计；本函数不读取其它点数据，也不会用验证点真值初始化
    LS。真值只在求得 x/y 后用于计算二维欧氏误差。
    """
    frames: pd.DataFrame = payload["frames"]
    anchors_xyz: np.ndarray = payload["anchors_xyz"]
    anchor_ids: list[int] = payload["anchor_ids"]
    true_xyz: np.ndarray = payload["true_xyz"]
    rows: list[dict[str, object]] = []
    for frame_index, frame in frames.iterrows():
        for method, use_bias, use_huber in METHODS:
            bias = bias_estimate_m if use_bias else np.zeros(4, dtype=float)
            ranges, valid = frame_ranges(frame, anchor_ids, bias)
            if int(np.sum(valid)) < 3:
                xy = np.array([np.nan, np.nan])
                reason = "not_enough_valid_anchors"
            elif use_huber:
                xy, reason = huber_ls(anchors_xyz, ranges, valid, float(true_xyz[2]), huber_delta_m)
            else:
                xy, reason = solve_height_aware_ls(anchors_xyz, ranges, valid, float(true_xyz[2]))
            error_m = float(np.linalg.norm(xy - true_xyz[:2])) if reason == "ok" else np.nan
            rows.append(
                {
                    "point_id": point_id,
                    "frame_index": int(frame_index),
                    "timestamp": float(frame["timestamp"]),
                    "method": method,
                    "bias_calibrated": bool(use_bias),
                    "huber_enabled": bool(use_huber),
                    "huber_delta_m": float(huber_delta_m),
                    "range_sigma_m": float(sigma_m),
                    "available_anchor_count": int(frame["available_anchor_count"]),
                    "used_anchor_count": int(np.sum(valid)),
                    "x_est_m": float(xy[0]) if np.isfinite(xy[0]) else np.nan,
                    "y_est_m": float(xy[1]) if np.isfinite(xy[1]) else np.nan,
                    "x_true_m": float(true_xyz[0]),
                    "y_true_m": float(true_xyz[1]),
                    "z_true_m": float(true_xyz[2]),
                    "error_m": error_m,
                    "reason": reason,
                }
            )
    return pd.DataFrame(rows)


def summarize_by_point(frame_results: pd.DataFrame) -> pd.DataFrame:
    """按点位和方法汇总定位误差、有效率和异常率。"""
    rows: list[dict[str, object]] = []
    for (point_id, method), group in frame_results.groupby(["point_id", "method"], sort=True):
        metrics = finite_metrics(group["error_m"])
        rows.append(
            {
                "point_id": point_id,
                "method": method,
                "total_frame_count": int(len(group)),
                "valid_frame_rate": float(metrics["valid_count"] / len(group)) if len(group) else np.nan,
                **metrics,
            }
        )
    return pd.DataFrame(rows)


def write_plots(out_dir: Path, summary_by_point: pd.DataFrame, macro_summary: pd.DataFrame) -> None:
    """生成方法宏平均对比图和逐点 P95 对比图。"""
    ordered = macro_summary.sort_values("mae_m")
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=160)
    ax.barh(ordered["method"], ordered["mae_m"] * 100.0, color="#3274A1", edgecolor="#1F2933")
    ax.set(title="Leave-one-point calibrated Huber LS", xlabel="five-point macro MAE (cm)")
    ax.grid(True, axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / "figures/macro_mae_comparison.png")
    plt.close(fig)

    pivot = summary_by_point.pivot(index="point_id", columns="method", values="p95_m").loc[
        :, ["LS_raw", "LS_Huber", "LS_calibrated", "LS_calibrated_Huber"]
    ]
    fig, ax = plt.subplots(figsize=(9, 5), dpi=160)
    x = np.arange(len(pivot.index))
    width = 0.19
    colors = ["#4C78A8", "#F58518", "#54A24B", "#B279A2"]
    for offset, (method, color) in enumerate(zip(pivot.columns, colors)):
        ax.bar(x + (offset - 1.5) * width, pivot[method] * 100.0, width=width, label=method, color=color)
    ax.set(title="P1--P5 P95 error by LS method", xlabel="static point", ylabel="P95 error (cm)")
    ax.set_xticks(x)
    ax.set_xticklabels(pivot.index)
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "figures/point_p95_comparison.png")
    plt.close(fig)


def write_report(out_dir: Path, macro_summary: pd.DataFrame, summary_by_point: pd.DataFrame) -> None:
    """写出中文 Markdown 报告，明确实验结论和适用边界。"""
    raw = macro_summary[macro_summary["method"] == "LS_raw"].iloc[0]
    best = macro_summary[macro_summary["method"] == "LS_calibrated_Huber"].iloc[0]
    delta_mae_cm = (best["mae_m"] - raw["mae_m"]) * 100.0
    delta_p95_cm = (best["p95_m"] - raw["p95_m"]) * 100.0
    improved_points = int(
        (
            summary_by_point[summary_by_point["method"] == "LS_calibrated_Huber"].set_index("point_id")["p95_m"]
            < summary_by_point[summary_by_point["method"] == "LS_raw"].set_index("point_id")["p95_m"]
        ).sum()
    )
    lines = [
        "# 留一点基站偏差校正 + Huber LS 实验报告",
        "",
        "## 结论",
        "",
        (
            f"`LS_calibrated_Huber` 五点宏平均 MAE={best['mae_m']*100:.2f} cm、"
            f"P95={best['p95_m']*100:.2f} cm。相对 `LS_raw`，MAE 变化 {delta_mae_cm:+.2f} cm，"
            f"P95 变化 {delta_p95_cm:+.2f} cm，P95 改善点数为 {improved_points}/5。"
        ),
        "该实验严格按 leave-one-point-out 估计基站固定偏差，验证点没有参与自身偏差校正。",
        "",
        "## 方法",
        "",
        "- `LS_raw`：原始 TOF 斜距，height-aware 三维斜距 LS。",
        "- `LS_Huber`：原始测距 + Huber 迭代重加权。",
        "- `LS_calibrated`：减去训练折估计的基站固定偏差。",
        "- `LS_calibrated_Huber`：偏差校正 + Huber 迭代重加权。",
        "",
        "## 注意事项",
        "",
        "- 当前仍是静态点实验，结论只说明多边定位后端对真实静态测距的处理能力。",
        "- 本实验使用 height-aware 残差来匹配当前 replay 包中的斜距字段；它不证明生产算法此前遗漏高度补偿。",
        "- 五个空间点不足以证明基站偏差在所有位置、温度和时间上恒定。",
        "- 连续帧可能共享窗口内旧测距，逐帧统计不能当作完全独立样本。",
    ]
    (out_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """执行留一点校准、四方法定位、汇总、绘图和 manifest 输出。"""
    args = build_parser().parse_args()
    out_dir = ensure_out_dir(args.out, bool(args.overwrite))
    points, input_hashes = load_inputs(Path(args.data_root), float(args.group_window_s))

    all_results: list[pd.DataFrame] = []
    calibration_rows: list[pd.DataFrame] = []
    for held_out in sorted(points):
        bias_m, sigma_m, audit = training_calibration(points, held_out)
        huber_delta_m = max(float(args.huber_sigma_multiplier) * sigma_m, float(args.huber_min_delta_m))
        audit["huber_delta_m"] = huber_delta_m
        calibration_rows.append(audit)
        all_results.append(evaluate_point(held_out, points[held_out], bias_m, sigma_m, huber_delta_m))

    frame_results = pd.concat(all_results, ignore_index=True)
    summary_by_point = summarize_by_point(frame_results)
    macro_summary = macro_average(summary_by_point, ["method"])
    calibration = pd.concat(calibration_rows, ignore_index=True)

    frame_results.to_csv(out_dir / "calibrated_huber_ls_frame_results.csv", index=False, encoding="utf-8")
    summary_by_point.to_csv(out_dir / "calibrated_huber_ls_summary_by_point.csv", index=False, encoding="utf-8")
    macro_summary.to_csv(out_dir / "calibrated_huber_ls_macro_summary.csv", index=False, encoding="utf-8")
    calibration.to_csv(out_dir / "leave_one_point_out_bias_calibration.csv", index=False, encoding="utf-8")
    write_plots(out_dir, summary_by_point, macro_summary)
    write_report(out_dir, macro_summary, summary_by_point)

    manifest = {
        "experiment": "real_static_leave_one_point_calibrated_huber_ls",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "group_window_s": float(args.group_window_s),
        "geometry_model": "height_aware_slant_range",
        "validation": "leave-one-point-out anchor bias calibration",
        "methods": [method for method, _, _ in METHODS],
        "huber_sigma_multiplier": float(args.huber_sigma_multiplier),
        "huber_min_delta_m": float(args.huber_min_delta_m),
        "input_files": input_hashes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"留一点偏差校正 + Huber LS 实验完成：{out_dir}")


if __name__ == "__main__":
    main()
