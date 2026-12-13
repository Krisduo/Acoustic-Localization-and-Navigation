#!/usr/bin/env python3
"""P1--P5 真实静态声学测距的多基站最小二乘（LS）实验。

脚本对应实验方案中的“静态多基站 LS 定位”阶段，主要完成：

1. 将四个基站轮询产生的异步测距按时间窗口聚合为定位帧；
2. 比较 1.5、2.0、2.5、3.0 秒窗口的可用帧率和定位误差；
3. 比较“二维平面 LS 误用斜距”和“与斜距定义匹配的三维残差模型”；
4. 在完全相同的四基站帧上做 leave-one-anchor-out，实现公平的三/四基站比较；
5. 输出逐帧可追溯结果、汇总表、图、输入哈希和中文报告。

本阶段刻意保持为“未经校准的 LS 基线”：不做基站偏差校正、不剔除异常测距、
不调整 EKF，也不拟合真实噪声模型。这样后续稳健 LS/EKF 的改善才有明确的对照基准。

重要约定：

- LS 的 x/y 初值只来自参与解算的基站坐标中心，不使用真实位置；
- 真值只用于最终误差评分；height-aware 模型还使用已知的静态标签高度 z；
- 当前数据包的 ``range_meas`` 来自 ``TOF × 等效声速``，物理含义是三维斜距；
  若生产算法已在输出或定位前完成高度补偿，则该字段不等同于生产二维 LS 输入；
- 连续定位帧可能共享窗口内的同一条测距，不能把所有帧视为统计独立样本。
"""

from __future__ import annotations

import argparse
import hashlib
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

# 真实静态分析复用动态小车链路中已经验证过的 range LS，避免复制两套公式后
# 逐渐产生不同的距离口径。直接执行本脚本时 Python 只会把当前目录加入
# sys.path，因此必须显式加入相邻的动态仿真代码目录。
DYNAMIC_CART_CODE_DIR = (
    Path(__file__).resolve().parents[1] / "dynamic_cart_simulation"
)
if str(DYNAMIC_CART_CODE_DIR) not in sys.path:
    sys.path.insert(0, str(DYNAMIC_CART_CODE_DIR))

from dynamic_cart_utils import range_ls
from real_data_io import read_acoustic_log, read_anchor_config, read_total_station_truth


# 四基站为轮询测距，一轮通常约 1.5 秒；窗口候选覆盖“一轮”到“两轮”。
DEFAULT_WINDOWS_S = (1.5, 2.0, 2.5, 3.0)
# 2.5 秒是数据包 README 中指定的统一基准，并不代表每个点的最优窗口。
BASELINE_WINDOW_S = 2.5
# planar_legacy 是“把三维斜距误当水平距离”的诊断对照；不代表生产算法一定这样做。
# height_aware 是与当前 replay 包斜距字段定义匹配的主分析模型。
GEOMETRY_MODELS = ("planar_legacy", "height_aware")


def build_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器，集中定义可复现实验的外部输入。"""
    parser = argparse.ArgumentParser(description="真实静态声学测距的多基站 LS 定位分析")
    # 默认数据只来自真实日志数据包，避免误读仿真生成的 range 真值。
    parser.add_argument("--data-root", default="experiments/real_data_replay/dataset", help="P1--P5 数据包根目录")
    parser.add_argument("--out", default="", help="结果目录；留空时按当前时间自动命名")
    parser.add_argument(
        "--windows-s",
        nargs="+",
        type=float,
        default=list(DEFAULT_WINDOWS_S),
        help="待比较的异步测距聚合窗口，单位秒",
    )
    parser.add_argument(
        "--baseline-window-s",
        type=float,
        default=BASELINE_WINDOW_S,
        help="报告中用于三/四基站和基站贡献比较的基准窗口",
    )
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖指定的既有结果目录")
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """创建结果目录，并防止无意覆盖已有实验。

    只有调用者明确给出 ``--overwrite`` 时才删除指定目录；自动命名目录默认不会重名。
    所有图片统一放入 ``figures/``，表格和 manifest 留在结果根目录。
    """
    if path_text:
        out = Path(path_text)
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = Path("results/real_data_replay/current/real_static_range_study") / f"{stamp}__static_ls"
    if out.exists() and not overwrite:
        raise FileExistsError(f"output directory already exists: {out}; use --overwrite")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "figures").mkdir(exist_ok=True)
    return out


def sha256(path: Path) -> str:
    """流式计算输入文件 SHA-256，供 manifest 验证数据是否发生变化。"""
    digest = hashlib.sha256()
    # 分块读取避免未来处理大音频或大日志时一次性占用过多内存。
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def finite_metrics(values: pd.Series | np.ndarray) -> dict[str, float | int]:
    """计算定位误差的统一指标，并排除 NaN/Inf。

    这里的 MAE 是二维位置误差范数的平均值，不是 x/y 分量绝对误差的平均值。
    异常率以有效解为分母，分别统计误差超过 0.2、0.5、1.0 米的比例。
    """
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return {
            "valid_count": 0,
            "mae_m": np.nan,
            "rmse_m": np.nan,
            "median_m": np.nan,
            "p90_m": np.nan,
            "p95_m": np.nan,
            "max_m": np.nan,
            "outlier_rate_gt_0p2m": np.nan,
            "outlier_rate_gt_0p5m": np.nan,
            "outlier_rate_gt_1p0m": np.nan,
        }
    return {
        "valid_count": int(arr.size),
        "mae_m": float(np.mean(arr)),
        "rmse_m": float(np.sqrt(np.mean(arr * arr))),
        "median_m": float(np.median(arr)),
        "p90_m": float(np.quantile(arr, 0.90)),
        "p95_m": float(np.quantile(arr, 0.95)),
        "max_m": float(np.max(arr)),
        "outlier_rate_gt_0p2m": float(np.mean(arr > 0.2)),
        "outlier_rate_gt_0p5m": float(np.mean(arr > 0.5)),
        "outlier_rate_gt_1p0m": float(np.mean(arr > 1.0)),
    }


def solve_height_aware_ls(
    anchors_xyz: np.ndarray,
    ranges: np.ndarray,
    valid: np.ndarray,
    tag_z_m: float,
) -> tuple[np.ndarray, str]:
    """在标签高度已知时，由三维斜距估计二维位置 x/y。

    对第 i 个基站，预测距离为：

    ``r_i = sqrt((x-x_i)^2 + (y-y_i)^2 + (z_tag-z_i)^2)``。

    使用 Gauss-Newton 迭代最小化 ``predicted - measured`` 的平方和。至少需要三个
    有效基站；初值取当前有效基站 x/y 的几何中心，避免用真值初始化造成结果泄漏。

    返回值为 ``(xy, reason)``：成功时 reason 为 ``ok``，失败时给出可写入 CSV 的原因。
    """
    valid = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
    if int(np.sum(valid)) < 3:
        return np.array([np.nan, np.nan]), "not_enough_valid_anchors"
    # 只把有效且距离有限的基站送入求解器，确保数组一一对应。
    selected = anchors_xyz[valid]
    measured = ranges[valid]
    xy = np.mean(selected[:, :2], axis=0)
    for _ in range(30):
        # dxdy 是未知位置到每个基站的水平向量；dz 在静态实验中为已知常数。
        dxdy = xy[None, :] - selected[:, :2]
        dz = float(tag_z_m) - selected[:, 2]
        predicted = np.sqrt(np.sum(dxdy * dxdy, axis=1) + dz * dz)
        predicted = np.maximum(predicted, 1e-9)
        residual = predicted - measured
        # 距离对 x/y 的一阶导数组成 N×2 雅可比矩阵。
        jacobian = dxdy / predicted[:, None]
        try:
            step, *_ = np.linalg.lstsq(jacobian, -residual, rcond=None)
        except np.linalg.LinAlgError:
            return np.array([np.nan, np.nan]), "ls_singular"
        xy = xy + step
        if not np.all(np.isfinite(xy)):
            return np.array([np.nan, np.nan]), "ls_nonfinite"
        # 步长足够小时认为已收敛；30 次上限用于防止异常数据导致无限迭代。
        if float(np.linalg.norm(step)) < 1e-8:
            break
    return xy, "ok"


def solve_ls(
    geometry_model: str,
    anchors_xyz: np.ndarray,
    ranges: np.ndarray,
    valid: np.ndarray,
    tag_z_m: float,
) -> tuple[np.ndarray, str]:
    """按指定几何模型调用 LS 求解器。

    ``planar_legacy`` 把当前 CSV 中的斜距直接当作水平距离，是量测定义不匹配的诊断
    对照；``height_aware`` 采用三维斜距残差。两者都不使用真值 x/y 作为初值。
    """
    if geometry_model == "height_aware":
        return solve_height_aware_ls(anchors_xyz, ranges, valid, tag_z_m)
    initial_xy = np.mean(anchors_xyz[valid, :2], axis=0)
    return range_ls(anchors_xyz[:, :2], ranges, valid, initial_xy)


def aggregate_frames(log: pd.DataFrame, anchor_ids: list[int], window_s: float) -> pd.DataFrame:
    """把异步轮询日志聚合成定位帧。

    每条原始日志时间戳都作为一个候选输出时刻 ``frame_t``。在闭区间
    ``[frame_t-window_s, frame_t]`` 内，对每个基站选择时间上最新的一条有效测距。
    这种处理与现有 replay 一致，但不是硬件同步采样，因此必须额外保存：

    - 每个基站被选中测距的原始 timestamp；
    - 原始日志 source line；
    - 同一定位帧内不同基站测量的最大时间跨度。

    这些字段使后续能够定位“旧测量”问题，而不是只看到最终定位误差。
    """
    valid_log = log[log["range_valid"].astype(bool)].copy()
    rows: list[dict[str, object]] = []
    for frame_t in np.sort(log["timestamp"].dropna().unique()):
        # 仅允许使用当前输出时刻及其之前的数据，避免引入未来信息。
        subset = valid_log[
            (valid_log["timestamp"] <= frame_t)
            & (valid_log["timestamp"] >= float(frame_t) - float(window_s))
        ]
        selected: dict[int, pd.Series] = {}
        for anchor_id in anchor_ids:
            group = subset[subset["anchor_id"].astype(int) == anchor_id]
            if not group.empty:
                # read_acoustic_log 已按 timestamp、anchor_id 排序，最后一行即窗口内最新测量。
                selected[anchor_id] = group.iloc[-1]
        timestamps = np.array([float(row["timestamp"]) for row in selected.values()], dtype=float)
        item: dict[str, object] = {
            "timestamp": float(frame_t),
            "available_anchor_count": int(len(selected)),
            "available_anchor_ids": ";".join(str(x) for x in sorted(selected)),
            "max_anchor_time_span_s": (
                float(np.max(timestamps) - np.min(timestamps)) if timestamps.size >= 2 else 0.0
            ),
        }
        # 宽表格式便于逐帧检查四个基站的斜距、时刻和源日志行号。当前真实包中
        # range_meas 与 range_slant_m 等价；若后续写出水平距，应新增单独字段而非覆盖。
        for anchor_id in anchor_ids:
            row = selected.get(anchor_id)
            item[f"anchor_{anchor_id}_range_m"] = float(row["range_slant_m"]) if row is not None else np.nan
            item[f"anchor_{anchor_id}_timestamp_s"] = float(row["timestamp"]) if row is not None else np.nan
            item[f"anchor_{anchor_id}_source_line_no"] = (
                int(row["source_line_no"]) if row is not None and "source_line_no" in row else -1
            )
        rows.append(item)
    return pd.DataFrame(rows)


def append_solution(
    output: list[dict[str, object]],
    *,
    point_id: str,
    window_s: float,
    frame: pd.Series,
    method: str,
    geometry_model: str,
    dropped_anchor_id: int | None,
    anchor_ids: list[int],
    anchors_xyz: np.ndarray,
    true_xyz: np.ndarray,
    valid: np.ndarray,
) -> None:
    """解算一个“帧×方法×几何模型”组合并追加到逐帧结果。

    ``valid`` 明确规定本次使用哪些基站，因此同一帧既可求四基站解，也可轮流删除
    一个基站求四种三基站解。函数同时保存参与基站、估计位置、真值评分和数据来源。
    """
    ranges = np.array([frame[f"anchor_{aid}_range_m"] for aid in anchor_ids], dtype=float)
    xy, reason = solve_ls(geometry_model, anchors_xyz, ranges, valid, float(true_xyz[2]))
    # 真值只在求解完成后计算二维欧氏定位误差，不参与 x/y 优化。
    error = float(np.linalg.norm(xy - true_xyz[:2])) if np.all(np.isfinite(xy)) else np.nan
    used_ids = [aid for aid, keep in zip(anchor_ids, valid, strict=True) if keep]
    output.append(
        {
            "point_id": point_id,
            "window_s": float(window_s),
            "timestamp": float(frame["timestamp"]),
            "method": method,
            "geometry_model": geometry_model,
            "dropped_anchor_id": dropped_anchor_id if dropped_anchor_id is not None else np.nan,
            "input_anchor_count": int(np.sum(valid)),
            "input_anchor_ids": ";".join(str(x) for x in used_ids),
            "available_anchor_count": int(frame["available_anchor_count"]),
            "max_anchor_time_span_s": float(frame["max_anchor_time_span_s"]),
            "x_true_m": float(true_xyz[0]),
            "y_true_m": float(true_xyz[1]),
            "z_true_m": float(true_xyz[2]),
            "x_est_m": float(xy[0]) if np.isfinite(xy[0]) else np.nan,
            "y_est_m": float(xy[1]) if np.isfinite(xy[1]) else np.nan,
            "error_m": error,
            "ls_reason": reason,
            **{
                f"anchor_{aid}_measurement_timestamp_s": frame[f"anchor_{aid}_timestamp_s"]
                for aid in anchor_ids
            },
            **{
                f"anchor_{aid}_source_line_no": int(frame[f"anchor_{aid}_source_line_no"])
                for aid in anchor_ids
            },
        }
    )


def analyze_point(
    point_id: str,
    point_dir: Path,
    windows_s: list[float],
) -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, object]]]:
    """完成单个静态点在全部窗口下的帧聚合和 LS 解算。

    返回三部分：聚合帧、逐方法 LS 结果、点位元数据。静态真值 CSV 只有首尾两行且
    坐标相同，因此取第一行作为该点固定真值。
    """
    cfg = read_anchor_config(point_dir / "anchor_config.yaml")
    truth, warnings = read_total_station_truth(point_dir / "total_station_truth.csv", cfg)
    log = read_acoustic_log(point_dir / "acoustic_log.csv")
    anchor_ids = [int(x) for x in cfg.anchors["id"].tolist()]
    anchors_xyz = cfg.anchors[["x", "y", "z"]].to_numpy(dtype=float)
    true_xyz = truth[["x_tag", "y_tag", "z_tag"]].iloc[0].to_numpy(dtype=float)
    solutions: list[dict[str, object]] = []
    frame_rows: list[pd.DataFrame] = []

    for window_s in windows_s:
        frames = aggregate_frames(log, anchor_ids, window_s)
        frames.insert(0, "point_id", point_id)
        frames.insert(1, "window_s", float(window_s))
        frame_rows.append(frames)
        for _, frame in frames.iterrows():
            base_valid = np.array(
                [np.isfinite(frame[f"anchor_{aid}_range_m"]) for aid in anchor_ids], dtype=bool
            )
            count = int(np.sum(base_valid))
            # 自然可用帧：三个基站记为 natural_three_anchor，四个记为 four_anchor。
            if count >= 3:
                method = "four_anchor" if count == 4 else "natural_three_anchor"
                for geometry_model in GEOMETRY_MODELS:
                    append_solution(
                        solutions,
                        point_id=point_id,
                        window_s=window_s,
                        frame=frame,
                        method=method,
                        geometry_model=geometry_model,
                        dropped_anchor_id=None,
                        anchor_ids=anchor_ids,
                        anchors_xyz=anchors_xyz,
                        true_xyz=true_xyz,
                        valid=base_valid,
                    )
            # 公平的 3/4 基站比较必须从同一个四基站帧出发，再依次删除 A1--A4。
            if count == 4:
                for dropped_i, dropped_anchor_id in enumerate(anchor_ids):
                    valid = base_valid.copy()
                    valid[dropped_i] = False
                    for geometry_model in GEOMETRY_MODELS:
                        append_solution(
                            solutions,
                            point_id=point_id,
                            window_s=window_s,
                            frame=frame,
                            method="leave_one_anchor_out",
                            geometry_model=geometry_model,
                            dropped_anchor_id=dropped_anchor_id,
                            anchor_ids=anchor_ids,
                            anchors_xyz=anchors_xyz,
                            true_xyz=true_xyz,
                            valid=valid,
                        )

    metadata = [
        {
            "point_id": point_id,
            "acoustic_rows": int(len(log)),
            "duration_s": float(log["timestamp"].max() - log["timestamp"].min()),
            "truth_x_m": float(true_xyz[0]),
            "truth_y_m": float(true_xyz[1]),
            "truth_z_m": float(true_xyz[2]),
            "warnings": "; ".join(warnings),
        }
    ]
    return pd.concat(frame_rows, ignore_index=True), pd.DataFrame(solutions), metadata


def summarize_frames(frames: pd.DataFrame, solutions: pd.DataFrame) -> pd.DataFrame:
    """按“点位×窗口”汇总数据可用性和主 LS 误差。

    窗口选择关注两个相互制约的目标：窗口越大，通常越容易凑齐三个或四个基站；
    但不同基站测量的时间跨度也会增大。主 LS 指标合并自然三基站帧和四基站帧，
    使用 height-aware 模型，以反映该窗口能够实际输出多少可用定位结果。
    """
    rows: list[dict[str, object]] = []
    grouped = frames.groupby(["point_id", "window_s"], sort=True)
    for (point_id, window_s), group in grouped:
        time_span = group["max_anchor_time_span_s"].to_numpy(dtype=float)
        # leave-one-anchor-out 是人为构造的对照解，不应混入窗口本身的定位质量统计。
        base = solutions[
            (solutions["point_id"] == point_id)
            & np.isclose(solutions["window_s"], float(window_s))
            & (solutions["geometry_model"] == "height_aware")
            & solutions["method"].isin(["natural_three_anchor", "four_anchor"])
        ]
        metrics = finite_metrics(base["error_m"])
        rows.append(
            {
                "point_id": point_id,
                "window_s": float(window_s),
                "total_frame_count": int(len(group)),
                "ge3_anchor_frame_count": int((group["available_anchor_count"] >= 3).sum()),
                "ge3_anchor_frame_rate": float((group["available_anchor_count"] >= 3).mean()),
                "four_anchor_frame_count": int((group["available_anchor_count"] == 4).sum()),
                "four_anchor_frame_rate": float((group["available_anchor_count"] == 4).mean()),
                "median_anchor_time_span_s": float(np.median(time_span)),
                "p95_anchor_time_span_s": float(np.quantile(time_span, 0.95)),
                "max_anchor_time_span_s": float(np.max(time_span)),
                **{f"ls_{key}": value for key, value in metrics.items()},
            }
        )
    return pd.DataFrame(rows)


def summarize_solutions(solutions: pd.DataFrame) -> pd.DataFrame:
    """按点位、窗口、几何模型、方法和删除基站汇总逐帧误差。"""
    rows: list[dict[str, object]] = []
    keys = ["point_id", "window_s", "geometry_model", "method", "dropped_anchor_id"]
    for group_key, group in solutions.groupby(keys, dropna=False, sort=True):
        point_id, window_s, geometry_model, method, dropped_anchor_id = group_key
        metrics = finite_metrics(group["error_m"])
        rows.append(
            {
                "point_id": point_id,
                "window_s": float(window_s),
                "geometry_model": geometry_model,
                "method": method,
                "dropped_anchor_id": dropped_anchor_id,
                "frame_count": int(len(group)),
                "valid_frame_rate": float(metrics["valid_count"] / max(len(group), 1)),
                **metrics,
            }
        )
    return pd.DataFrame(rows)


def paired_leave_one_out(solutions: pd.DataFrame) -> pd.DataFrame:
    """生成 leave-one-anchor-out 与四基站解的逐组配对统计。

    先用 ``point_id + window + timestamp + geometry_model`` 把三基站解和对应四基站解
    精确连接，再计算 ``删除后误差 - 四基站误差``。差值大于零表示该基站有帮助；
    差值小于零表示删除它后反而更准，提示可能存在位置相关偏差或异常测距。
    """
    rows: list[dict[str, object]] = []
    four = solutions[solutions["method"] == "four_anchor"][
        ["point_id", "window_s", "timestamp", "geometry_model", "error_m"]
    ].rename(columns={"error_m": "four_anchor_error_m"})
    dropped = solutions[solutions["method"] == "leave_one_anchor_out"].copy()
    # many_to_one 保证每个三基站子集只对应唯一的同帧四基站基准；数据重复会立即报错。
    paired = dropped.merge(
        four,
        on=["point_id", "window_s", "timestamp", "geometry_model"],
        how="left",
        validate="many_to_one",
    )
    paired["error_delta_drop_minus_four_m"] = paired["error_m"] - paired["four_anchor_error_m"]
    for key, group in paired.groupby(
        ["point_id", "window_s", "geometry_model", "dropped_anchor_id"], sort=True
    ):
        point_id, window_s, geometry_model, dropped_anchor_id = key
        rows.append(
            {
                "point_id": point_id,
                "window_s": float(window_s),
                "geometry_model": geometry_model,
                "dropped_anchor_id": int(dropped_anchor_id),
                "paired_frame_count": int(len(group)),
                "four_anchor_mae_m": float(group["four_anchor_error_m"].mean()),
                "three_anchor_mae_m": float(group["error_m"].mean()),
                "mean_error_delta_drop_minus_four_m": float(
                    group["error_delta_drop_minus_four_m"].mean()
                ),
                "median_error_delta_drop_minus_four_m": float(
                    group["error_delta_drop_minus_four_m"].median()
                ),
                "drop_worsened_frame_rate": float(
                    (group["error_delta_drop_minus_four_m"] > 0).mean()
                ),
                "three_anchor_p95_m": float(group["error_m"].quantile(0.95)),
                "three_anchor_max_m": float(group["error_m"].max()),
            }
        )
    return pd.DataFrame(rows)


def summarize_three_vs_four(paired: pd.DataFrame, baseline_window_s: float) -> pd.DataFrame:
    """在原本四基站齐全的同一批帧上公平比较三基站和四基站。

    每个四基站帧有四种“删除一个基站”的三基站组合。先在每个点内对四种组合的 MAE
    等权平均，再对五个点做宏平均，防止记录最多的 P2 支配总体结论。
    """
    selected = paired[
        np.isclose(paired["window_s"], baseline_window_s)
        & (paired["geometry_model"] == "height_aware")
    ].copy()
    rows: list[dict[str, object]] = []
    for point_id, group in selected.groupby("point_id", sort=True):
        four_mae = float(group["four_anchor_mae_m"].iloc[0])
        three_mae = float(group["three_anchor_mae_m"].mean())
        rows.append(
            {
                "point_id": point_id,
                "window_s": float(baseline_window_s),
                "four_anchor_frame_count": int(group["paired_frame_count"].iloc[0]),
                "four_anchor_mae_m": four_mae,
                "mean_three_anchor_mae_m": three_mae,
                "mean_delta_three_minus_four_m": three_mae - four_mae,
                "three_anchor_worse_than_four": bool(three_mae > four_mae),
            }
        )
    detail = pd.DataFrame(rows)
    # 五点宏平均给予 P1--P5 相同权重，而不是按原始帧数加权。
    macro = {
        "point_id": "FIVE_POINT_MACRO",
        "window_s": float(baseline_window_s),
        "four_anchor_frame_count": int(detail["four_anchor_frame_count"].sum()),
        "four_anchor_mae_m": float(detail["four_anchor_mae_m"].mean()),
        "mean_three_anchor_mae_m": float(detail["mean_three_anchor_mae_m"].mean()),
        "mean_delta_three_minus_four_m": float(detail["mean_delta_three_minus_four_m"].mean()),
        "three_anchor_worse_than_four": bool(
            detail["mean_three_anchor_mae_m"].mean() > detail["four_anchor_mae_m"].mean()
        ),
    }
    return pd.concat([detail, pd.DataFrame([macro])], ignore_index=True)


def summarize_anchor_findings(paired: pd.DataFrame, baseline_window_s: float) -> pd.DataFrame:
    """提取每个点最有帮助和最值得检查的基站。

    最大正差值对应“删除后损失最大”的基站，即当前点最有帮助的基站；最小差值对应
    最值得尝试删除的基站。只有最小差值确实小于零时，才能说删除它改善了 MAE。
    """
    selected = paired[
        np.isclose(paired["window_s"], baseline_window_s)
        & (paired["geometry_model"] == "height_aware")
    ].copy()
    rows: list[dict[str, object]] = []
    for point_id, group in selected.groupby("point_id", sort=True):
        most_helpful = group.loc[group["mean_error_delta_drop_minus_four_m"].idxmax()]
        most_harmful = group.loc[group["mean_error_delta_drop_minus_four_m"].idxmin()]
        rows.append(
            {
                "point_id": point_id,
                "most_helpful_anchor_id": int(most_helpful["dropped_anchor_id"]),
                "error_increase_when_dropped_m": float(
                    most_helpful["mean_error_delta_drop_minus_four_m"]
                ),
                "best_anchor_to_drop_id": int(most_harmful["dropped_anchor_id"]),
                "error_change_when_dropped_m": float(
                    most_harmful["mean_error_delta_drop_minus_four_m"]
                ),
                "dropping_best_candidate_improves_mae": bool(
                    most_harmful["mean_error_delta_drop_minus_four_m"] < 0
                ),
            }
        )
    return pd.DataFrame(rows)


def recommend_windows(window_summary: pd.DataFrame) -> pd.DataFrame:
    """按方案的 95% 可用帧规则推荐每个点的最小窗口。

    若候选窗口都达不到 95%，返回可用率最高的已测试窗口，并显式标记失败状态；
    不继续盲目扩大窗口，因为更旧的测距会增加动态场景中的时间错位风险。
    """
    rows: list[dict[str, object]] = []
    for point_id, group in window_summary.groupby("point_id", sort=True):
        ordered = group.sort_values("window_s")
        passing = ordered[ordered["ge3_anchor_frame_rate"] >= 0.95]
        if passing.empty:
            chosen = ordered.loc[ordered["ge3_anchor_frame_rate"].idxmax()]
            status = "no_tested_window_reaches_95pct"
        else:
            chosen = passing.iloc[0]
            status = "smallest_window_reaching_95pct"
        rows.append(
            {
                "point_id": point_id,
                "recommended_window_s": float(chosen["window_s"]),
                "ge3_anchor_frame_rate": float(chosen["ge3_anchor_frame_rate"]),
                "four_anchor_frame_rate": float(chosen["four_anchor_frame_rate"]),
                "status": status,
            }
        )
    return pd.DataFrame(rows)


def macro_summary(solution_summary: pd.DataFrame, baseline_window_s: float) -> pd.DataFrame:
    """计算基准窗口下五个点等权的宏平均指标。

    宏平均先在各点内部计算指标，再对五点等权平均；它与把所有帧直接合并的微平均不同，
    可避免 P2 的 935 条记录对总体结论产生不成比例的影响。
    """
    selected = solution_summary[
        np.isclose(solution_summary["window_s"], baseline_window_s)
        & (solution_summary["geometry_model"] == "height_aware")
        & solution_summary["method"].isin(["four_anchor", "natural_three_anchor"])
    ].copy()
    metrics = [
        "mae_m",
        "rmse_m",
        "median_m",
        "p90_m",
        "p95_m",
        "max_m",
        "outlier_rate_gt_0p2m",
        "outlier_rate_gt_0p5m",
        "outlier_rate_gt_1p0m",
        "valid_frame_rate",
    ]
    rows: list[dict[str, object]] = []
    for method, group in selected.groupby("method", sort=True):
        rows.append(
            {
                "aggregation": "five_point_macro_average",
                "window_s": float(baseline_window_s),
                "geometry_model": "height_aware",
                "method": method,
                **{metric: float(group[metric].mean()) for metric in metrics},
            }
        )
    return pd.DataFrame(rows)


def write_plots(
    out_dir: Path,
    window_summary: pd.DataFrame,
    solution_summary: pd.DataFrame,
    paired: pd.DataFrame,
    three_vs_four: pd.DataFrame,
    baseline_window_s: float,
) -> None:
    """绘制窗口权衡、同帧三/四基站比较和删除基站影响三张诊断图。"""
    figures = out_dir / "figures"
    # 图 1 左侧展示可用率收益，右侧展示扩大窗口是否同时改变误差尾部。
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), dpi=160)
    for point_id, group in window_summary.groupby("point_id"):
        group = group.sort_values("window_s")
        axes[0].plot(group["window_s"], group["ge3_anchor_frame_rate"], marker="o", label=point_id)
        axes[1].plot(group["window_s"], group["ls_p95_m"], marker="o", label=point_id)
    axes[0].set(title="Usable-frame rate vs aggregation window", xlabel="window (s)", ylabel=">=3 anchor frame rate")
    axes[1].set(title="Height-aware LS P95 error", xlabel="window (s)", ylabel="P95 error (m)")
    for ax in axes:
        ax.grid(True, alpha=0.3)
        ax.legend()
    fig.tight_layout()
    fig.savefig(figures / "window_sweep.png")
    plt.close(fig)

    # 图 2 只使用同帧配对结果，避免自然三基站帧和四基站帧的数据难度不同。
    fair = three_vs_four[three_vs_four["point_id"] != "FIVE_POINT_MACRO"].copy()
    pivot = fair.set_index("point_id")[["four_anchor_mae_m", "mean_three_anchor_mae_m"]]
    pivot = pivot.rename(
        columns={"four_anchor_mae_m": "four_anchor", "mean_three_anchor_mae_m": "mean_three_anchor_subset"}
    )
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=160)
    pivot.plot(kind="bar", ax=ax)
    ax.set(title=f"Paired static LS MAE at {baseline_window_s:g} s", ylabel="MAE (m)", xlabel="point")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(figures / "three_vs_four_anchor_mae.png")
    plt.close(fig)

    # 图 3 中柱高为“删除后的 MAE - 四基站 MAE”；负值意味着删除反而改善。
    base_paired = paired[
        np.isclose(paired["window_s"], baseline_window_s)
        & (paired["geometry_model"] == "height_aware")
    ].copy()
    pivot_delta = base_paired.pivot(
        index="point_id", columns="dropped_anchor_id", values="mean_error_delta_drop_minus_four_m"
    )
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=160)
    pivot_delta.plot(kind="bar", ax=ax)
    ax.axhline(0.0, color="black", linewidth=1)
    ax.set(title=f"Leave-one-anchor-out effect at {baseline_window_s:g} s", ylabel="MAE delta vs 4 anchors (m)", xlabel="point")
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(figures / "leave_one_anchor_out_delta.png")
    plt.close(fig)


def markdown_table(df: pd.DataFrame, columns: list[str], digits: int = 4) -> str:
    """把 DataFrame 的指定列转换为无需额外依赖的 Markdown 表格。"""
    view = df[columns].copy()
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for _, row in view.iterrows():
        values: list[str] = []
        for column in columns:
            value = row[column]
            if isinstance(value, (float, np.floating)):
                values.append("" if not np.isfinite(value) else f"{float(value):.{digits}f}")
            else:
                values.append(str(value))
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def write_report(
    out_dir: Path,
    window_summary: pd.DataFrame,
    solution_summary: pd.DataFrame,
    paired: pd.DataFrame,
    three_vs_four: pd.DataFrame,
    anchor_findings: pd.DataFrame,
    window_recommendation: pd.DataFrame,
    baseline_window_s: float,
) -> None:
    """根据最终 CSV 自动生成中文阶段报告。

    报告内容完全由本次计算结果生成，避免手工复制数字造成 CSV 与文字结论不一致。
    自然三基站结果仅用于描述实际缺测帧，公平的基站数量结论采用同帧配对结果。
    """
    base_window = window_summary[np.isclose(window_summary["window_s"], baseline_window_s)]
    base_four = solution_summary[
        np.isclose(solution_summary["window_s"], baseline_window_s)
        & (solution_summary["geometry_model"] == "height_aware")
        & (solution_summary["method"] == "four_anchor")
    ]
    base_natural_three = solution_summary[
        np.isclose(solution_summary["window_s"], baseline_window_s)
        & (solution_summary["geometry_model"] == "height_aware")
        & (solution_summary["method"] == "natural_three_anchor")
    ]
    base_paired = paired[
        np.isclose(paired["window_s"], baseline_window_s)
        & (paired["geometry_model"] == "height_aware")
    ]
    # 先在点内计算删除影响，再跨点等权平均，避免 P2 帧数过多导致加权偏置。
    anchor_effect = (
        base_paired.groupby("dropped_anchor_id", as_index=False)
        .agg(
            mean_error_delta_m=("mean_error_delta_drop_minus_four_m", "mean"),
            worsened_point_count=("mean_error_delta_drop_minus_four_m", lambda x: int((x > 0).sum())),
        )
        .sort_values("mean_error_delta_m", ascending=False)
    )
    # 对照“斜距被二维 LS 误当水平距”与“三维斜距残差模型”，检查量测定义和几何模型
    # 不一致会带来多大系统差异；这不是对生产算法是否补偿高度的结论。
    legacy = solution_summary[
        np.isclose(solution_summary["window_s"], baseline_window_s)
        & (solution_summary["method"] == "four_anchor")
    ].pivot(index="point_id", columns="geometry_model", values="mae_m").reset_index()
    legacy["mae_reduction_height_aware_m"] = legacy["planar_legacy"] - legacy["height_aware"]

    lines = [
        "# 真实静态多基站 LS 定位实验报告",
        "",
        f"基准聚合窗口：`{baseline_window_s:g} s`。本阶段未做偏差校正、离群剔除或 EKF 调参。",
        "",
        "## 基准窗口的数据可用性",
        "",
        markdown_table(
            base_window,
            ["point_id", "total_frame_count", "ge3_anchor_frame_rate", "four_anchor_frame_rate", "p95_anchor_time_span_s"],
        ),
        "",
        "按方案中至少 95% 三基站可用帧率的规则，测试窗口内的选择结果为：",
        "",
        markdown_table(
            window_recommendation,
            ["point_id", "recommended_window_s", "ge3_anchor_frame_rate", "four_anchor_frame_rate", "status"],
        ),
        "",
        "## 四基站 height-aware LS",
        "",
        markdown_table(
            base_four,
            ["point_id", "frame_count", "mae_m", "rmse_m", "p95_m", "max_m", "outlier_rate_gt_0p2m", "outlier_rate_gt_0p5m"],
        ),
        "",
        "## 自然形成的三基站帧",
        "",
        markdown_table(
            base_natural_three,
            ["point_id", "frame_count", "mae_m", "p95_m", "max_m", "outlier_rate_gt_0p2m"],
        ),
        "",
        "自然三基站帧多出现在启动、缺测或长间隔附近，与四基站帧不是同一批样本，不能据此单独判断基站数量优劣。公平比较应使用下一节的 leave-one-anchor-out 配对结果。",
        "",
        "## 同帧三基站与四基站公平比较",
        "",
        markdown_table(
            three_vs_four,
            ["point_id", "four_anchor_mae_m", "mean_three_anchor_mae_m", "mean_delta_three_minus_four_m", "three_anchor_worse_than_four"],
        ),
        "",
        "三基站结果是在每个四基站齐全帧上轮流删除 A1–A4 后取四种组合的平均，因此和四基站使用完全相同的原始帧。",
        "",
        "## leave-one-anchor-out 总体影响",
        "",
        markdown_table(anchor_effect, ["dropped_anchor_id", "mean_error_delta_m", "worsened_point_count"]),
        "",
        "`mean_error_delta_m > 0` 表示删除该基站后误差增加，即该基站总体有帮助；小于 0 表示删除后反而改善，提示该基站的偏差或异常可能伤害未校正 LS。",
        "",
        "各点最关键基站与最值得进一步检查的基站：",
        "",
        markdown_table(
            anchor_findings,
            ["point_id", "most_helpful_anchor_id", "error_increase_when_dropped_m", "best_anchor_to_drop_id", "error_change_when_dropped_m", "dropping_best_candidate_improves_mae"],
        ),
        "",
        "## 几何模型诊断",
        "",
        markdown_table(legacy, ["point_id", "planar_legacy", "height_aware", "mae_reduction_height_aware_m"]),
        "",
        "当前 replay CSV 中的 `range_meas` 来自 `TOF × 等效声速`，更准确地说是 `range_slant_m`，即三维传播斜距。`planar_legacy` 是把该斜距误当二维水平距的诊断对照；`height_aware` 在残差中使用 anchor/tag 的 z，因此与当前斜距字段定义一致。该差异只能说明 replay 距离定义与定位模型必须匹配，不能据此推断生产定位算法没有做高度补偿。",
        "",
        "## 结论边界",
        "",
        "- 结果只证明当前五个静态点上的 range-level 多边定位能力。",
        "- 连续帧共享窗口内测距且存在重复值，不能把每帧视为完全独立样本。",
        "- 本阶段没有利用真值做 estimator 初始化，但真值用于误差评分。",
        "- 本阶段没有选择或剔除离群基站；相关方法留到后续稳健 LS/EKF 阶段。",
    ]
    (out_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """组织完整实验流程并写出可复现交付物。"""
    args = build_parser().parse_args()
    data_root = Path(args.data_root)
    windows_s = sorted(set(float(x) for x in args.windows_s))
    # 在创建输出目录前完成参数校验，防止无效参数留下半成品目录。
    if any(x <= 0 for x in windows_s):
        raise ValueError("all aggregation windows must be positive")
    if not any(math.isclose(x, args.baseline_window_s) for x in windows_s):
        raise ValueError("baseline window must also be included in --windows-s")
    point_dirs = [data_root / f"P{i}_static_replay" for i in range(1, 6)]
    missing = [str(path) for path in point_dirs if not path.is_dir()]
    if missing:
        raise FileNotFoundError(f"missing point directories: {missing}")

    out_dir = ensure_out_dir(args.out, args.overwrite)
    all_frames: list[pd.DataFrame] = []
    all_solutions: list[pd.DataFrame] = []
    metadata_rows: list[dict[str, object]] = []
    input_files: list[dict[str, object]] = []
    # P1--P5 分别读取和解算，随后再统一拼接，便于发现某个点单独缺文件或格式异常。
    for point_index, point_dir in enumerate(point_dirs, start=1):
        point_id = f"P{point_index}"
        frames, solutions, metadata = analyze_point(point_id, point_dir, windows_s)
        all_frames.append(frames)
        all_solutions.append(solutions)
        metadata_rows.extend(metadata)
        # 四类直接输入都写入大小和哈希，后续可以判断结果是否仍对应同一份原始数据。
        for name in ["anchor_config.yaml", "acoustic_log.csv", "total_station_truth.csv", "experiment_metadata.yaml"]:
            path = point_dir / name
            input_files.append({"path": str(path), "size_bytes": path.stat().st_size, "sha256": sha256(path)})

    frames = pd.concat(all_frames, ignore_index=True)
    solutions = pd.concat(all_solutions, ignore_index=True)
    point_metadata = pd.DataFrame(metadata_rows)
    window_summary = summarize_frames(frames, solutions)
    solution_summary = summarize_solutions(solutions)
    paired = paired_leave_one_out(solutions)
    three_vs_four = summarize_three_vs_four(paired, float(args.baseline_window_s))
    anchor_findings = summarize_anchor_findings(paired, float(args.baseline_window_s))
    window_recommendation = recommend_windows(window_summary)
    macro = macro_summary(solution_summary, float(args.baseline_window_s))

    # 明细表优先写出：后续任何汇总结论都能回溯到聚合帧和源日志行号。
    frames.to_csv(out_dir / "aggregated_frames.csv", index=False, encoding="utf-8")
    solutions.to_csv(out_dir / "ls_frame_results.csv", index=False, encoding="utf-8")
    point_metadata.to_csv(out_dir / "point_metadata.csv", index=False, encoding="utf-8")
    window_summary.to_csv(out_dir / "ls_window_sweep.csv", index=False, encoding="utf-8")
    solution_summary.to_csv(out_dir / "ls_method_summary.csv", index=False, encoding="utf-8")
    paired.to_csv(out_dir / "leave_one_anchor_out.csv", index=False, encoding="utf-8")
    three_vs_four.to_csv(out_dir / "three_vs_four_paired_summary.csv", index=False, encoding="utf-8")
    anchor_findings.to_csv(out_dir / "leave_one_anchor_key_findings.csv", index=False, encoding="utf-8")
    window_recommendation.to_csv(out_dir / "window_recommendation.csv", index=False, encoding="utf-8")
    macro.to_csv(out_dir / "five_point_macro_summary.csv", index=False, encoding="utf-8")
    write_plots(
        out_dir,
        window_summary,
        solution_summary,
        paired,
        three_vs_four,
        float(args.baseline_window_s),
    )
    write_report(
        out_dir,
        window_summary,
        solution_summary,
        paired,
        three_vs_four,
        anchor_findings,
        window_recommendation,
        float(args.baseline_window_s),
    )

    # manifest 记录的不只是参数，还明确声明真值用途和本阶段没有使用的处理步骤。
    manifest = {
        "experiment": "real_static_multi_anchor_ls",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "data_root": str(data_root),
        "windows_s": windows_s,
        "baseline_window_s": float(args.baseline_window_s),
        "geometry_models": list(GEOMETRY_MODELS),
        "estimator_initialization": "anchor_subset_centroid; truth not used",
        "truth_usage": "error scoring and known static tag z for height-aware geometry",
        "outlier_removal": "none",
        "bias_calibration": "none",
        "input_files": input_files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"static LS experiment complete: {out_dir}")


if __name__ == "__main__":
    main()
