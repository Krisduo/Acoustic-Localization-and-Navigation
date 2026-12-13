#!/usr/bin/env python3
"""两轮静态现场数据的标准化、时间对齐及鲁棒 LS/EKF replay。

用途与实验边界
----------------
本脚本读取 ``两次对比数据`` 下两轮定位与 TOF XLSX，输出不删除原始行的标准 CSV，
并在不重叠的四基站轮询帧上比较原始 LS、因果 range gate、leave-one-anchor-out、
Huber LS 以及三种 acoustic-only EKF。当前三个点均为静态点，因此结果只能说明静态
精度、异常抑制和跨 session 重复性，不能外推到动态轨迹。

主要输入输出
------------
输入为四份 XLSX；输出包括四份标准化 CSV、数据质量表、定位/TOF 统计、逐帧 replay、
方法汇总、基站剔除统计、清单、图和中文报告。所有输入文件均记录 SHA-256。

关键假设
--------
1. 点位标签的正 x 对应日志/软件坐标系的负 x；标签高度固定为 0 m。
2. TOF 是三维斜距传播时间，默认按 346 m/s 转为米。
3. 原始 BS1/2/3/4 的物理位置依次对应配置 A3/A4/A1/A2；该映射由三点几何距离
   与 TOF 中位数交叉核对得到，必须显式保留，不能按编号直接套用。
4. ``nearest_position_error_m``、点位真值及强异常标签只用于离线评分，绝不进入
   gate、LS 初值、Huber 权重或 EKF 更新，避免真值泄漏。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# 复用项目既有且已经过实验使用的三维斜距 LS、Huber 和 EKF 观测模型。这里只新增
# 数据适配与实验编排，避免另写一套公式后产生不可比较的算法口径。
THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from analyze_real_static_ekf_robust import StaticSlantRangeEKF, huber_ls, slant_ranges
from analyze_real_static_ls import solve_height_aware_ls


POSITION_COLUMNS = ("timestamp", "node_addr", "x_m", "y_m", "z_m")
TOF_COLUMNS = ("timestamp", "node_addr", "bs_addr", "tof_ms", "bs_group_idx", "valid_mask")
POINT_TRUTH = {
    "8.116,5.04": np.array([-8.116, 5.04, 0.0]),
    "4.5,3.36": np.array([-4.5, 3.36, 0.0]),
    "1.803,1.68": np.array([-1.803, 1.68, 0.0]),
}
# 坐标顺序沿用 experiments/real_data_replay/dataset/anchor_config.yaml。
ANCHORS_XYZ = np.array(
    [[0.0, 0.0, 1.21], [-9.92, 0.0, 1.23], [-9.92, 6.72, 1.27], [0.0, 6.72, 1.18]],
    dtype=float,
)
# 原始基站号到 ANCHORS_XYZ 下标的映射。这里特意不用 ``bs_id - 1``。
RAW_BS_TO_ANCHOR_INDEX = {1: 2, 2: 3, 3: 0, 4: 1}
METHODS = (
    "position_reported",
    "LS_raw",
    "LS_Huber",
    "LS_leave_one_anchor_out",
    "LS_causal_range_gate",
    "EKF_raw",
    "EKF_fixed_gate",
    "EKF_adaptive_gate",
)


@dataclass
class SessionData:
    """保存一轮标准化数据；时间列使用无时区的本地采集时间。"""

    session_id: str
    position: pd.DataFrame
    tof: pd.DataFrame


def build_parser() -> argparse.ArgumentParser:
    """定义数据目录、物理参数、鲁棒阈值和可重复输出位置。"""
    parser = argparse.ArgumentParser(description="两轮现场静态数据的标准化与鲁棒 LS/EKF replay")
    parser.add_argument("--data-dir", default="两次对比数据", help="四份 XLSX 所在目录")
    parser.add_argument(
        "--normalized-csv-dir",
        default="",
        help="标准化 CSV 目录；给出后直接读取 CSV，不再依赖 XLSX",
    )
    parser.add_argument(
        "--out",
        default="results/real_data_replay/current/two_session_robust_replay",
        help="结果目录",
    )
    parser.add_argument("--sound-speed-m-s", type=float, default=346.0, help="TOF 转斜距使用的声速")
    parser.add_argument("--range-gate-m", type=float, default=0.20, help="因果 range gate 与 EKF 固定门限")
    parser.add_argument(
        "--gate-sweep-m",
        nargs="+",
        type=float,
        default=[0.10, 0.15, 0.20, 0.30, 0.50],
        help="静态数据上的探索性 range gate 灵敏度扫描",
    )
    parser.add_argument("--loo-residual-gate-m", type=float, default=0.15, help="LOO 启用的空间残差门限")
    parser.add_argument("--huber-delta-m", type=float, default=0.08, help="Huber 损失转折点")
    parser.add_argument("--position-match-gap-s", type=float, default=1.0, help="报告定位输出的最大近邻时差")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖既有结果目录")
    return parser


def normalize_point_label(value: object) -> str:
    """把中英文括号、逗号的 sheet 名统一为 ``x,y``，用于跨文件关联。"""
    text = str(value).strip()
    for old, new in (("（", ""), ("）", ""), ("(", ""), (")", ""), ("，", ","), (" ", "")):
        text = text.replace(old, new)
    if text not in POINT_TRUTH:
        raise ValueError(f"未知点位 sheet：{value!r}")
    return text


def parse_excel_timestamp(value: object) -> pd.Timestamp:
    """解析文本、datetime 或 Excel serial，并把明显损坏的 serial 标为 NaT。

    Excel 的 1900 日期系统以 1899-12-30 为起点。正常现场记录的 serial 约为 46200；
    ``timestamp=8`` 会被 Excel 显示成 1900-01-08，但显然不属于本实验，因此在转换前
    用 40000 下限拦截，而不是让它污染 session 时间窗。
    """
    if pd.isna(value):
        return pd.NaT
    if isinstance(value, (int, float, np.integer, np.floating)):
        serial = float(value)
        if not math.isfinite(serial) or serial < 40000.0:
            return pd.NaT
        return pd.Timestamp("1899-12-30") + pd.to_timedelta(serial, unit="D")
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed) or parsed.year < 2020:
        return pd.NaT
    return pd.Timestamp(parsed)


def raw_sheet(path: Path, sheet_name: str, columns: tuple[str, ...]) -> tuple[pd.DataFrame, bool]:
    """读取可能有表头、全空首行或无表头的 sheet，并保留原始 Excel 行号。"""
    frame = pd.read_excel(path, sheet_name=sheet_name, header=None, dtype=object)
    frame = frame.iloc[:, : len(columns)].copy()
    first = [str(value).strip() if not pd.isna(value) else "" for value in frame.iloc[0].tolist()]
    has_header = tuple(first) == columns
    if has_header:
        frame = frame.iloc[1:].copy()
        first_excel_row = 2
    else:
        # 第二轮两个 TOF sheet 的首行全空；空行属于格式占位而非测量，原始测量从下一行起。
        first_excel_row = 1
    frame.columns = list(columns)
    frame.insert(0, "source_excel_row", np.arange(first_excel_row, first_excel_row + len(frame)))
    frame = frame.dropna(how="all", subset=list(columns)).reset_index(drop=True)
    return frame, has_header


def load_position_workbook(path: Path, session_id: str) -> pd.DataFrame:
    """标准化一轮定位工作簿，保留无效时间与缺失 z，不删除任何原始数据行。"""
    rows: list[pd.DataFrame] = []
    for sheet_name in pd.ExcelFile(path).sheet_names:
        frame, has_header = raw_sheet(path, sheet_name, POSITION_COLUMNS)
        point = normalize_point_label(sheet_name)
        frame.insert(0, "session_id", session_id)
        frame.insert(1, "point_label", point)
        frame.insert(2, "source_sheet", sheet_name)
        frame.insert(3, "source_has_header", int(has_header))
        frame["timestamp_raw"] = frame["timestamp"].map(lambda x: "" if pd.isna(x) else str(x))
        parsed = frame["timestamp"].map(parse_excel_timestamp)
        frame["timestamp_iso"] = parsed.map(lambda x: x.isoformat(timespec="milliseconds") if not pd.isna(x) else "")
        frame["timestamp_valid"] = parsed.notna().astype(int)
        frame["timestamp_dt"] = parsed
        for column in ("x_m", "y_m", "z_m"):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        truth = POINT_TRUTH[point]
        frame["position_error_m"] = np.hypot(frame["x_m"] - truth[0], frame["y_m"] - truth[1])
        frame["position_strong_outlier_gt_0p5m"] = (frame["position_error_m"] > 0.5).astype(int)
        frame["in_stable_segment"] = mark_stable_segment(frame)
        rows.append(frame)
    return pd.concat(rows, ignore_index=True)


def mark_stable_segment(frame: pd.DataFrame, consecutive_count: int = 10) -> pd.Series:
    """用首次连续若干帧 ``error<=0.5 m`` 确定静态采集稳定段。

    规则用于排除设备启动时仍输出默认位置或人员尚未放稳标签的前导段。它明确读取真值
    误差，因此只属于离线样本选择，不能作为在线 estimator 的异常门控输入。稳定段开始后
    的后续强异常仍全部保留，不能因为再次超限而截断数据。
    """
    result = pd.Series(0, index=frame.index, dtype=int)
    valid = frame[(frame["timestamp_valid"] == 1) & frame["position_error_m"].notna()].sort_values("timestamp_dt")
    good = valid["position_error_m"].le(0.5).to_numpy(dtype=bool)
    start_timestamp: pd.Timestamp | None = None
    for start in range(max(len(good) - consecutive_count + 1, 0)):
        if bool(np.all(good[start : start + consecutive_count])):
            start_timestamp = pd.Timestamp(valid.iloc[start]["timestamp_dt"])
            break
    if start_timestamp is None and len(valid):
        # 极短 sheet 无法凑足十帧时从首个有效时刻开始，避免静默丢掉全部样本。
        start_timestamp = pd.Timestamp(valid.iloc[0]["timestamp_dt"])
    if start_timestamp is not None:
        result.loc[frame["timestamp_dt"].notna() & (frame["timestamp_dt"] >= start_timestamp)] = 1
    return result


def load_tof_workbook(path: Path, session_id: str, position: pd.DataFrame) -> pd.DataFrame:
    """标准化 TOF 并按点位时间窗、最近定位输出增加只用于分析的关联字段。"""
    rows: list[pd.DataFrame] = []
    for sheet_name in pd.ExcelFile(path).sheet_names:
        frame, has_header = raw_sheet(path, sheet_name, TOF_COLUMNS)
        point = normalize_point_label(sheet_name)
        frame.insert(0, "session_id", session_id)
        frame.insert(1, "point_label", point)
        frame.insert(2, "source_sheet", sheet_name)
        frame.insert(3, "source_has_header", int(has_header))
        frame["timestamp_raw"] = frame["timestamp"].map(lambda x: "" if pd.isna(x) else str(x))
        parsed = frame["timestamp"].map(parse_excel_timestamp)
        frame["timestamp_iso"] = parsed.map(lambda x: x.isoformat(timespec="milliseconds") if not pd.isna(x) else "")
        frame["timestamp_valid"] = parsed.notna().astype(int)
        frame["timestamp_dt"] = parsed
        frame["tof_ms"] = pd.to_numeric(frame["tof_ms"], errors="coerce")
        frame["bs_group_idx"] = pd.to_numeric(frame["bs_group_idx"], errors="coerce").astype("Int64")
        frame["raw_bs_id"] = frame["bs_addr"].map(parse_bs_id).astype("Int64")
        frame["anchor_config_id"] = frame["raw_bs_id"].map(
            lambda x: RAW_BS_TO_ANCHOR_INDEX.get(int(x), -1) + 1 if not pd.isna(x) else pd.NA
        ).astype("Int64")

        point_position = position[(position["point_label"] == point) & (position["timestamp_valid"] == 1)].copy()
        low, high = point_position["timestamp_dt"].min(), point_position["timestamp_dt"].max()
        frame["in_position_time_window"] = (
            frame["timestamp_dt"].notna() & (frame["timestamp_dt"] >= low) & (frame["timestamp_dt"] <= high)
        ).astype(int)
        stable_position = point_position[point_position["in_stable_segment"] == 1]
        stable_low = stable_position["timestamp_dt"].min()
        frame["in_stable_position_time_window"] = (
            frame["timestamp_dt"].notna()
            & (frame["timestamp_dt"] >= stable_low)
            & (frame["timestamp_dt"] <= high)
        ).astype(int)
        frame["nearest_position_error_m"] = np.nan
        frame["nearest_position_time_gap_s"] = np.nan
        valid_tof = frame[frame["timestamp_dt"].notna()].sort_values("timestamp_dt")
        if not valid_tof.empty and not point_position.empty:
            right = point_position.sort_values("timestamp_dt")[["timestamp_dt", "position_error_m"]].rename(
                columns={"timestamp_dt": "position_timestamp_dt"}
            )
            aligned = pd.merge_asof(
                valid_tof[["timestamp_dt"]], right, left_on="timestamp_dt", right_on="position_timestamp_dt", direction="nearest"
            )
            frame.loc[valid_tof.index, "nearest_position_error_m"] = aligned["position_error_m"].to_numpy()
            frame.loc[valid_tof.index, "nearest_position_time_gap_s"] = (
                (aligned["timestamp_dt"] - aligned["position_timestamp_dt"]).abs().dt.total_seconds().to_numpy()
            )
        rows.append(frame)
    result = pd.concat(rows, ignore_index=True)
    # 连续重复只在同一 session/点位/基站内比较；跨点或跨 session 的相同量化值不算重复。
    result["tof_consecutive_repeat"] = (
        result.groupby(["session_id", "point_label", "raw_bs_id"], dropna=False)["tof_ms"].diff().eq(0).astype(int)
    )
    return result


def load_normalized_position_csv(path: Path, expected_session_id: str) -> pd.DataFrame:
    """读取外部提供的标准化定位 CSV，并适配为 replay 内部字段。

    CSV 的 ``steady_after_lock`` 是数据整理阶段使用真值定义的稳定段标签，只用于离线
    样本选择；估计器仍不读取该标签。函数不会重新计算或覆盖源 CSV，便于核对第三方转换。
    """
    frame = pd.read_csv(path)
    required = {
        "session_id", "point_label", "timestamp_iso", "timestamp_valid", "x_m", "y_m",
        "z_m", "planar_error_m", "steady_after_lock", "gross_error_gt_0p5m",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} 缺少定位标准字段：{missing}")
    sessions = set(frame["session_id"].dropna().astype(str))
    if sessions != {expected_session_id}:
        raise ValueError(f"{path} session_id={sorted(sessions)}，预期 {expected_session_id}")
    frame = frame.copy()
    frame["point_label"] = frame["point_label"].map(normalize_point_label)
    frame["timestamp_dt"] = pd.to_datetime(frame["timestamp_iso"], errors="coerce")
    # timestamp_valid 是源转换给出的审计结论；同时要求 ISO 可解析，防止标志与内容矛盾。
    frame["timestamp_valid"] = (
        pd.to_numeric(frame["timestamp_valid"], errors="coerce").fillna(0).astype(int).eq(1)
        & frame["timestamp_dt"].notna()
    ).astype(int)
    for column in ("x_m", "y_m", "z_m"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["position_error_m"] = pd.to_numeric(frame["planar_error_m"], errors="coerce")
    frame["position_strong_outlier_gt_0p5m"] = pd.to_numeric(
        frame["gross_error_gt_0p5m"], errors="coerce"
    ).fillna(0).astype(int)
    frame["in_stable_segment"] = pd.to_numeric(frame["steady_after_lock"], errors="coerce").fillna(0).astype(int)
    return frame


def load_normalized_tof_csv(path: Path, expected_session_id: str, position: pd.DataFrame) -> pd.DataFrame:
    """读取标准化 TOF CSV，并补充物理基站映射、稳定时间窗与连续重复标志。"""
    frame = pd.read_csv(path)
    required = {
        "session_id", "point_label", "timestamp_iso", "timestamp_valid", "bs_addr", "tof_ms",
        "bs_group_idx", "in_position_time_window", "nearest_position_error_m",
        "nearest_position_time_gap_s",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path} 缺少 TOF 标准字段：{missing}")
    sessions = set(frame["session_id"].dropna().astype(str))
    if sessions != {expected_session_id}:
        raise ValueError(f"{path} session_id={sorted(sessions)}，预期 {expected_session_id}")
    frame = frame.copy()
    frame["point_label"] = frame["point_label"].map(normalize_point_label)
    frame["timestamp_dt"] = pd.to_datetime(frame["timestamp_iso"], errors="coerce")
    frame["timestamp_valid"] = (
        pd.to_numeric(frame["timestamp_valid"], errors="coerce").fillna(0).astype(int).eq(1)
        & frame["timestamp_dt"].notna()
    ).astype(int)
    frame["tof_ms"] = pd.to_numeric(frame["tof_ms"], errors="coerce")
    frame["bs_group_idx"] = pd.to_numeric(frame["bs_group_idx"], errors="coerce").astype("Int64")
    frame["raw_bs_id"] = frame["bs_addr"].map(parse_bs_id).astype("Int64")
    frame["anchor_config_id"] = frame["raw_bs_id"].map(
        lambda x: RAW_BS_TO_ANCHOR_INDEX.get(int(x), -1) + 1 if not pd.isna(x) else pd.NA
    ).astype("Int64")
    frame["in_position_time_window"] = pd.to_numeric(
        frame["in_position_time_window"], errors="coerce"
    ).fillna(0).astype(int)
    frame["in_stable_position_time_window"] = 0
    for point, point_rows in position.groupby("point_label"):
        stable = point_rows[(point_rows["timestamp_valid"] == 1) & (point_rows["in_stable_segment"] == 1)]
        valid_position = point_rows[point_rows["timestamp_valid"] == 1]
        if stable.empty or valid_position.empty:
            continue
        low, high = stable["timestamp_dt"].min(), valid_position["timestamp_dt"].max()
        mask = (
            frame["point_label"].eq(point)
            & frame["timestamp_dt"].notna()
            & frame["timestamp_dt"].ge(low)
            & frame["timestamp_dt"].le(high)
        )
        frame.loc[mask, "in_stable_position_time_window"] = 1
    frame["tof_consecutive_repeat"] = (
        frame.groupby(["session_id", "point_label", "raw_bs_id"], dropna=False)["tof_ms"].diff().eq(0).astype(int)
    )
    return frame


def parse_bs_id(value: object) -> int | None:
    """解析 ``0x0001`` 或整数基站地址；异常地址返回 None 供质量表审计。"""
    try:
        return int(str(value), 16) if isinstance(value, str) and str(value).lower().startswith("0x") else int(value)
    except (TypeError, ValueError):
        return None


def timestamp_seconds(series: pd.Series) -> np.ndarray:
    """把 datetime 显式转为纳秒后换算 Unix 秒，保持 XLSX/CSV 路径一致。

    Pandas 3 会让 CSV 时间保留为 ``datetime64[us]``，而 Excel 路径常为
    ``datetime64[ns]``。若直接对两者 ``astype('int64') / 1e9``，CSV 的 2 秒间隔会被
    错算成 0.002 秒，进而让 EKF 过程模型产生虚假的优秀结果。因此必须先统一到 ns。
    """
    nanoseconds = series.astype("datetime64[ns]").astype("int64").to_numpy(dtype=float)
    return nanoseconds / 1e9


def make_polling_frames(tof: pd.DataFrame, sound_speed_m_s: float) -> pd.DataFrame:
    """按 ``bs_group_idx=0`` 划分不重叠轮询周期，并生成三/四基站宽表。

    一条 CSV 行只是一条基站测距，不是一个独立定位样本。每遇到 group index 0 开始
    新周期，同周期同一基站若重复则保留时间上最后一条，并记录原始行数和最大时间跨度。
    只保留至少三个不同基站且跨度不超过 3 秒的周期，防止跨丢包长时间拼帧。
    """
    eligible = tof[
        (tof["timestamp_valid"] == 1)
        & (tof["in_stable_position_time_window"] == 1)
        & tof["tof_ms"].notna()
        & tof["raw_bs_id"].isin(RAW_BS_TO_ANCHOR_INDEX)
    ].sort_values("timestamp_dt").copy()
    frame_rows: list[dict[str, object]] = []
    for (session_id, point), group in eligible.groupby(["session_id", "point_label"], sort=True):
        group = group.copy()
        group["polling_cycle"] = group["bs_group_idx"].eq(0).cumsum()
        for cycle, cycle_rows in group.groupby("polling_cycle", sort=True):
            latest = cycle_rows.drop_duplicates("raw_bs_id", keep="last")
            if latest["raw_bs_id"].nunique() < 3:
                continue
            span_s = float((latest["timestamp_dt"].max() - latest["timestamp_dt"].min()).total_seconds())
            if span_s > 3.0:
                continue
            item: dict[str, object] = {
                "session_id": session_id,
                "point_label": point,
                "polling_cycle": int(cycle),
                "timestamp_dt": latest["timestamp_dt"].max(),
                "timestamp_iso": latest["timestamp_dt"].max().isoformat(timespec="milliseconds"),
                "raw_row_count": int(len(cycle_rows)),
                "unique_anchor_count": int(latest["raw_bs_id"].nunique()),
                "anchor_time_span_s": span_s,
            }
            for raw_bs_id, anchor_index in RAW_BS_TO_ANCHOR_INDEX.items():
                selected = latest[latest["raw_bs_id"] == raw_bs_id]
                item[f"raw_bs{raw_bs_id}_tof_ms"] = float(selected["tof_ms"].iloc[-1]) if not selected.empty else np.nan
                item[f"anchor_{anchor_index + 1}_range_m"] = (
                    float(selected["tof_ms"].iloc[-1]) * float(sound_speed_m_s) / 1000.0 if not selected.empty else np.nan
                )
            frame_rows.append(item)
    result = pd.DataFrame(frame_rows).sort_values(["session_id", "point_label", "timestamp_dt"]).reset_index(drop=True)
    result["timestamp_s"] = timestamp_seconds(result["timestamp_dt"])
    return result


def frame_ranges(frame: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """按配置 A1--A4 顺序提取斜距和有限值掩码，避免原始 BS 编号错配。"""
    ranges = np.array([frame[f"anchor_{anchor_id}_range_m"] for anchor_id in range(1, 5)], dtype=float)
    return ranges, np.isfinite(ranges)


def residual_based_loo(ranges: np.ndarray, valid: np.ndarray, tag_z_m: float, gate_m: float) -> tuple[np.ndarray, int | None]:
    """只在四基站原始解出现大空间残差时，用三基站内点拟合识别单一异常。

    先检查四基站解的最大绝对残差；未越过门限时保持四基站，避免正常数据被机械删点。
    越界后分别删除一个基站，以剩余三基站的 RMS 残差选择最自洽候选。整个判据只使用
    测距和几何，不读取真实位置。返回掩码和被删除的配置基站 ID。
    """
    used = np.asarray(valid, dtype=bool).copy()
    if int(np.sum(used)) != 4:
        return used, None
    raw_xy, reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, used, tag_z_m)
    if reason != "ok":
        return used, None
    raw_residual = ranges - slant_ranges(raw_xy, ANCHORS_XYZ, tag_z_m)
    if float(np.max(np.abs(raw_residual[used]))) <= float(gate_m):
        return used, None
    candidates: list[tuple[float, int]] = []
    for dropped in np.where(used)[0]:
        candidate = used.copy()
        candidate[dropped] = False
        xy, reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, candidate, tag_z_m)
        if reason != "ok":
            continue
        residual = ranges - slant_ranges(xy, ANCHORS_XYZ, tag_z_m)
        candidates.append((float(np.sqrt(np.mean(residual[candidate] ** 2))), int(dropped)))
    if not candidates:
        return used, None
    _, dropped = min(candidates)
    used[dropped] = False
    return used, dropped + 1


def nearest_reported_position(frame_times: pd.DataFrame, position: pd.DataFrame, max_gap_s: float) -> pd.DataFrame:
    """把系统定位输出对齐到 replay 帧，仅作为同时间附近的参考方法和评分数据。"""
    valid = position[(position["timestamp_valid"] == 1) & position["x_m"].notna() & position["y_m"].notna()].copy()
    left = frame_times.sort_values("timestamp_dt").copy()
    if valid.empty:
        left[["reported_x_m", "reported_y_m", "reported_gap_s"]] = np.nan
        return left
    right = valid.sort_values("timestamp_dt")[["timestamp_dt", "x_m", "y_m"]].rename(
        columns={"timestamp_dt": "reported_timestamp_dt", "x_m": "reported_x_m", "y_m": "reported_y_m"}
    )
    merged = pd.merge_asof(left, right, left_on="timestamp_dt", right_on="reported_timestamp_dt", direction="nearest")
    merged["reported_gap_s"] = (merged["timestamp_dt"] - merged["reported_timestamp_dt"]).abs().dt.total_seconds()
    merged.loc[merged["reported_gap_s"] > max_gap_s, ["reported_x_m", "reported_y_m"]] = np.nan
    return merged


def estimate_temporal_sigma(frames: pd.DataFrame) -> float:
    """由每基站相邻轮询的距离差估计噪声，不使用点位真值或定位误差。

    静态场景下相邻差分会消去未知固定偏差；差分 MAD 除以 sqrt(2) 还原单次量测尺度。
    0.01 m 下限用于避免高度量化/重复值使 EKF 过度自信。
    """
    diffs: list[float] = []
    for anchor_id in range(1, 5):
        values = frames[f"anchor_{anchor_id}_range_m"].dropna().to_numpy(dtype=float)
        diffs.extend(np.diff(values).tolist())
    arr = np.asarray(diffs, dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return 0.01
    median = float(np.median(arr))
    return max(float(1.4826 * np.median(np.abs(arr - median)) / math.sqrt(2.0)), 0.01)


def append_result(rows: list[dict[str, object]], frame: pd.Series, method: str, xy: np.ndarray, reason: str, used: np.ndarray, dropped: int | None = None, diagnostics: dict[str, object] | None = None) -> None:
    """写入统一逐帧结果；真值仅在求解完成后计算二维评分。"""
    truth = POINT_TRUTH[str(frame["point_label"])]
    valid_xy = np.all(np.isfinite(xy))
    row: dict[str, object] = {
        "session_id": frame["session_id"],
        "point_label": frame["point_label"],
        "polling_cycle": int(frame["polling_cycle"]),
        "timestamp_iso": frame["timestamp_iso"],
        "timestamp_s": float(frame["timestamp_s"]),
        "method": method,
        "x_est_m": float(xy[0]) if valid_xy else np.nan,
        "y_est_m": float(xy[1]) if valid_xy else np.nan,
        "x_true_m": float(truth[0]),
        "y_true_m": float(truth[1]),
        "error_m": float(np.linalg.norm(xy - truth[:2])) if valid_xy else np.nan,
        "used_anchor_count": int(np.sum(used)),
        "dropped_anchor_id": "" if dropped is None else int(dropped),
        "reason": reason,
    }
    if diagnostics:
        row.update(diagnostics)
    rows.append(row)


def replay_one_series(frames: pd.DataFrame, position: pd.DataFrame, args: argparse.Namespace) -> pd.DataFrame:
    """在一个 session/点位上执行全部方法，状态和历史不会跨序列串联。"""
    frames = frames.sort_values("timestamp_dt").copy()
    aligned = nearest_reported_position(frames, position, float(args.position_match_gap_s))
    sigma_m = estimate_temporal_sigma(frames)
    histories: list[list[float]] = [[] for _ in range(4)]
    ekfs: dict[str, StaticSlantRangeEKF | None] = {name: None for name in ("EKF_raw", "EKF_fixed_gate", "EKF_adaptive_gate")}
    last_times: dict[str, float | None] = {name: None for name in ekfs}
    rows: list[dict[str, object]] = []
    for _, frame in aligned.iterrows():
        ranges, valid = frame_ranges(frame)

        reported = np.array([frame["reported_x_m"], frame["reported_y_m"]], dtype=float)
        append_result(rows, frame, "position_reported", reported, "ok" if np.all(np.isfinite(reported)) else "no_nearby_position", np.zeros(4, dtype=bool))

        raw_xy, raw_reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, valid, 0.0)
        append_result(rows, frame, "LS_raw", raw_xy, raw_reason, valid)

        huber_xy, huber_reason = huber_ls(ANCHORS_XYZ, ranges, valid, 0.0, float(args.huber_delta_m))
        append_result(rows, frame, "LS_Huber", huber_xy, huber_reason, valid)

        loo_valid, dropped = residual_based_loo(ranges, valid, 0.0, float(args.loo_residual_gate_m))
        loo_xy, loo_reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, loo_valid, 0.0)
        append_result(rows, frame, "LS_leave_one_anchor_out", loo_xy, loo_reason, loo_valid, dropped)

        # 因果时间 gate 只看此前已接受的同基站测距；前三次用于建立历史，不访问未来数据。
        causal_valid = valid.copy()
        causal_dropped: list[int] = []
        for anchor_index in np.where(valid)[0]:
            history = histories[anchor_index]
            if len(history) >= 3 and abs(float(ranges[anchor_index]) - float(np.median(history[-20:]))) > float(args.range_gate_m):
                causal_valid[anchor_index] = False
                causal_dropped.append(anchor_index + 1)
            else:
                history.append(float(ranges[anchor_index]))
        causal_xy, causal_reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, causal_valid, 0.0)
        append_result(
            rows,
            frame,
            "LS_causal_range_gate",
            causal_xy,
            causal_reason,
            causal_valid,
            causal_dropped[0] if len(causal_dropped) == 1 else None,
            {"dropped_anchor_ids": ";".join(map(str, causal_dropped))},
        )

        for method, gate_m, gate_mode in (
            ("EKF_raw", 1e6, "fixed"),
            ("EKF_fixed_gate", float(args.range_gate_m), "fixed"),
            ("EKF_adaptive_gate", float(args.range_gate_m), "adaptive"),
        ):
            ekf = ekfs[method]
            if ekf is None:
                init_xy, init_reason = solve_height_aware_ls(ANCHORS_XYZ, ranges, valid, 0.0)
                if init_reason == "ok":
                    ekf = StaticSlantRangeEKF(init_xy, process_std=0.05)
                    ekfs[method] = ekf
                    last_times[method] = float(frame["timestamp_s"])
                    diag = {"accepted_update": False, "accepted_anchor_count": int(np.sum(valid)), "rejected_anchor_count": 0, "fallback_used": False}
                    append_result(rows, frame, method, ekf.x[:2].copy(), "initialized_from_ls", valid, diagnostics=diag)
                else:
                    append_result(rows, frame, method, np.array([np.nan, np.nan]), init_reason, valid)
                continue
            # 当前数据是静态点。门控后不足三个基站时，常速度预测若继续携带上一帧估计出的
            # 微小速度，会在长时间无更新段累积成数十米漂移。先保存更新前状态；若本帧没有
            # 足够观测，则保持上一位置并把速度归零，同时保留 predict 后增大的协方差，表达
            # “位置暂时不动但不确定度上升”的静态实验口径。动态 replay 不能直接套用此策略。
            previous_x = ekf.x.copy()
            dt = max(float(frame["timestamp_s"]) - float(last_times[method]), 0.0)
            ekf.predict(dt)
            diag = ekf.update(
                ANCHORS_XYZ,
                ranges,
                valid,
                0.0,
                sigma_m,
                gate_m,
                gate_mode,
                "none",
                False,
            )
            if int(diag["accepted_anchor_count"]) < 3:
                ekf.x[:2] = previous_x[:2]
                ekf.x[2:] = 0.0
                diag["reason"] = "static_hold_after_gate"
            last_times[method] = float(frame["timestamp_s"])
            append_result(rows, frame, method, ekf.x[:2].copy(), str(diag["reason"]), valid, diagnostics=diag)
    return pd.DataFrame(rows)


def metrics(values: pd.Series) -> dict[str, float | int]:
    """同时报告全分布和排除 >0.5 m 后主分布；原始逐帧结果始终完整保留。"""
    arr = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)
    arr = arr[np.isfinite(arr)]
    main = arr[arr <= 0.5]
    def value_or_nan(func, data: np.ndarray) -> float:
        return float(func(data)) if data.size else np.nan
    return {
        "valid_count": int(arr.size),
        "mean_m": value_or_nan(np.mean, arr),
        "median_m": value_or_nan(np.median, arr),
        "rmse_m": value_or_nan(lambda x: np.sqrt(np.mean(x * x)), arr),
        "p95_m": value_or_nan(lambda x: np.quantile(x, 0.95), arr),
        "max_m": value_or_nan(np.max, arr),
        "outlier_rate_gt_0p1m": float(np.mean(arr > 0.1)) if arr.size else np.nan,
        "outlier_rate_gt_0p5m": float(np.mean(arr > 0.5)) if arr.size else np.nan,
        "main_count_le_0p5m": int(main.size),
        "main_mean_m": value_or_nan(np.mean, main),
        "main_p95_m": value_or_nan(lambda x: np.quantile(x, 0.95), main),
    }


def summarize_replay(results: pd.DataFrame, frame_counts: pd.DataFrame) -> pd.DataFrame:
    """按 session、点位、方法汇总，分母使用不重叠轮询帧数。"""
    rows: list[dict[str, object]] = []
    for (session_id, point, method), group in results.groupby(["session_id", "point_label", "method"], sort=True):
        total = int(frame_counts.loc[(session_id, point)])
        item = {"session_id": session_id, "point_label": point, "method": method, "total_frame_count": total, **metrics(group["error_m"])}
        item["valid_frame_rate"] = float(item["valid_count"] / total) if total else np.nan
        rows.append(item)
    return pd.DataFrame(rows)


def run_gate_sweep(
    frames: pd.DataFrame,
    position: pd.DataFrame,
    frame_counts: pd.Series,
    args: argparse.Namespace,
) -> pd.DataFrame:
    """扫描门限并对六个 session×点位序列等权汇总。

    扫描只比较真正受 ``range_gate_m`` 影响的因果 LS、固定门控 EKF 和自适应门控 EKF。
    所有门限都在同一批不重叠轮询帧上评分。该扫描使用了全部两轮数据，因此只能评价
    灵敏度，不能把最低 P95 门限宣称为独立测试集上的最优生产参数。
    """
    rows: list[dict[str, object]] = []
    selected_methods = {"LS_causal_range_gate", "EKF_fixed_gate", "EKF_adaptive_gate"}
    for gate_m in sorted(set(float(value) for value in args.gate_sweep_m)):
        sweep_args = argparse.Namespace(**vars(args))
        sweep_args.range_gate_m = gate_m
        parts: list[pd.DataFrame] = []
        for (session_id, point), point_frames in frames.groupby(["session_id", "point_label"], sort=True):
            point_position = position[
                (position["session_id"] == session_id) & (position["point_label"] == point)
            ]
            parts.append(replay_one_series(point_frames, point_position, sweep_args))
        detail = pd.concat(parts, ignore_index=True)
        summary = summarize_replay(detail, frame_counts)
        summary = summary[summary["method"].isin(selected_methods)]
        for method, group in summary.groupby("method", sort=True):
            rows.append(
                {
                    "range_gate_m": gate_m,
                    "method": method,
                    "series_count": int(len(group)),
                    "macro_mean_m": float(group["mean_m"].mean()),
                    "macro_p95_m": float(group["p95_m"].mean()),
                    "macro_max_m": float(group["max_m"].mean()),
                    "worst_series_max_m": float(group["max_m"].max()),
                    "macro_valid_frame_rate": float(group["valid_frame_rate"].mean()),
                    "macro_outlier_rate_gt_0p5m": float(group["outlier_rate_gt_0p5m"].mean()),
                }
            )
    return pd.DataFrame(rows)


def summarize_position(position: pd.DataFrame) -> pd.DataFrame:
    """复现两轮系统定位主分布结论，同时保留全分布强异常统计。"""
    rows = []
    for (session_id, point), group in position.groupby(["session_id", "point_label"], sort=True):
        stable = group[group["in_stable_segment"] == 1]
        rows.append(
            {
                "session_id": session_id,
                "point_label": point,
                "raw_row_count": int(len(group)),
                "stable_row_count": int(len(stable)),
                **metrics(stable["position_error_m"]),
            }
        )
    return pd.DataFrame(rows)


def summarize_tof(tof: pd.DataFrame) -> pd.DataFrame:
    """按 session/点位/基站输出时间窗内 TOF 分布及连续重复比例。"""
    eligible = tof[(tof["timestamp_valid"] == 1) & (tof["in_position_time_window"] == 1) & tof["tof_ms"].notna()]
    rows = []
    for key, group in eligible.groupby(["session_id", "point_label", "raw_bs_id"], sort=True):
        session_id, point, bs_id = key
        values = group["tof_ms"].to_numpy(dtype=float)
        rows.append(
            {
                "session_id": session_id,
                "point_label": point,
                "raw_bs_id": int(bs_id),
                "anchor_config_id": RAW_BS_TO_ANCHOR_INDEX[int(bs_id)] + 1,
                "row_count": int(len(group)),
                "tof_median_ms": float(np.median(values)),
                "tof_p05_ms": float(np.quantile(values, 0.05)),
                "tof_p95_ms": float(np.quantile(values, 0.95)),
                "tof_min_ms": float(np.min(values)),
                "tof_max_ms": float(np.max(values)),
                "consecutive_repeat_rate": float(group["tof_consecutive_repeat"].mean()),
            }
        )
    return pd.DataFrame(rows)


def build_quality_issues(sessions: list[SessionData]) -> pd.DataFrame:
    """汇总不删除但会影响 replay/统计口径的数据质量问题。"""
    rows: list[dict[str, object]] = []
    for session in sessions:
        for point, group in session.position.groupby("point_label"):
            invalid_ts = int((group["timestamp_valid"] == 0).sum())
            missing_z = int(group["z_m"].isna().sum())
            if invalid_ts:
                rows.append({"session_id": session.session_id, "point_label": point, "data_type": "position", "issue": "invalid_timestamp", "row_count": invalid_ts, "replay_action": "保留原始行，不进入时间 replay"})
            if missing_z:
                rows.append({"session_id": session.session_id, "point_label": point, "data_type": "position", "issue": "missing_z_m", "row_count": missing_z, "replay_action": "保留缺失；静态点真值高度由实验配置给定为 0 m"})
        for point, group in session.tof.groupby("point_label"):
            outside = int((group["in_position_time_window"] == 0).sum())
            # 标准化 CSV 已经统一表头，无法仅凭 CSV 反推原 sheet 是否缺表头；此时不重复
            # 生成该问题，供应方的 ``数据质量问题清单.csv`` 仍通过 manifest 留档。
            no_header = int(group["source_has_header"].eq(0).all()) if "source_has_header" in group else 0
            if outside:
                rows.append({"session_id": session.session_id, "point_label": point, "data_type": "tof", "issue": "outside_position_time_window", "row_count": outside, "replay_action": "保留原始行，不进入定位对比"})
            if no_header:
                rows.append({"session_id": session.session_id, "point_label": point, "data_type": "tof", "issue": "source_sheet_missing_header", "row_count": int(len(group)), "replay_action": "按固定六列 schema 补表头"})
    return pd.DataFrame(rows)


def write_plots(out: Path, results: pd.DataFrame, summary: pd.DataFrame) -> None:
    """输出方法 P95 对比和两个已知异常点的时间序列图。"""
    figures = out / "figures"
    figures.mkdir(exist_ok=True)
    algorithm = summary[summary["method"] != "position_reported"].copy()
    macro = algorithm.groupby("method", as_index=False)[["mean_m", "p95_m"]].mean().sort_values("p95_m")
    fig, ax = plt.subplots(figsize=(9, 5), dpi=160)
    ax.barh(macro["method"], macro["p95_m"] * 100.0, color="#4C78A8")
    ax.set(title="Two-session robust replay", xlabel="six-series macro P95 error (cm)")
    ax.grid(True, axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(figures / "method_macro_p95.png")
    plt.close(fig)

    chosen = results[
        results["method"].isin(["position_reported", "LS_raw", "LS_causal_range_gate", "EKF_fixed_gate"])
        & (
            ((results["session_id"] == "S1") & (results["point_label"] == "8.116,5.04"))
            | ((results["session_id"] == "S2") & (results["point_label"] == "1.803,1.68"))
        )
    ].copy()
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), dpi=160, sharex=False)
    for ax, ((session_id, point), group) in zip(axes, chosen.groupby(["session_id", "point_label"], sort=True)):
        start = group["timestamp_s"].min()
        for method, method_rows in group.groupby("method"):
            ax.plot(method_rows["timestamp_s"] - start, method_rows["error_m"], label=method, linewidth=1.2)
        ax.set(title=f"{session_id} / ({point})", xlabel="elapsed time (s)", ylabel="2D error (m)")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(figures / "known_anomaly_timeline.png")
    plt.close(fig)


def write_report(
    out: Path,
    position_summary: pd.DataFrame,
    replay_summary: pd.DataFrame,
    quality: pd.DataFrame,
    gate_sweep: pd.DataFrame,
) -> None:
    """写出中文结果说明，并明确 estimator/评分字段边界和当前局限。"""
    algo = replay_summary[replay_summary["method"] != "position_reported"].copy()
    macro = algo.groupby("method", as_index=False)[["mean_m", "p95_m", "max_m", "outlier_rate_gt_0p5m"]].mean()
    best = macro.sort_values(["p95_m", "mean_m"]).iloc[0]
    best_gate = gate_sweep.sort_values(["macro_p95_m", "macro_mean_m"]).iloc[0]
    position_lines = []
    for _, row in position_summary.iterrows():
        position_lines.append(
            f"- {row['session_id']} / ({row['point_label']}): 主分布 mean={row['main_mean_m']*100:.2f} cm，"
            f"P95={row['main_p95_m']*100:.2f} cm，>0.5 m={int(round(row['outlier_rate_gt_0p5m']*row['valid_count']))} 条。"
        )
    lines = [
        "# 两轮静态数据鲁棒 LS/EKF replay 报告",
        "",
        "## 运行结论",
        "",
        f"按六个 session×点位序列等权宏平均，当前 P95 最低的方法为 `{best['method']}`："
        f"mean={best['mean_m']:.4f} m，P95={best['p95_m']:.4f} m，max 的序列宏平均={best['max_m']:.4f} m。",
        "该选择仅是当前静态数据上的描述性结果；没有独立测试 session，不应当直接作为生产参数采用结论。",
        f"门限灵敏度扫描中最低宏平均 P95 的组合为 `{best_gate['method']}` / "
        f"`gate={best_gate['range_gate_m']:.2f} m`：mean={best_gate['macro_mean_m']:.4f} m，"
        f"P95={best_gate['macro_p95_m']:.4f} m，最差序列最大误差={best_gate['worst_series_max_m']:.4f} m。",
        "该门限由同一批 S1/S2 数据选出，只是探索性结果，需由后续 session 独立验证。",
        "",
        "## 原系统定位复核",
        "",
        *position_lines,
        "",
        "## 公平性与防止真值泄漏",
        "",
        "- replay 以不重叠轮询周期为样本，CSV 原始行数不作为独立样本数。",
        "- LS 初值取有效基站几何中心；gate、LOO、Huber 和 EKF 只读取测距、基站几何与历史状态。",
        "- 点位真值、`nearest_position_error_m` 和强异常标签只在估计完成后用于评分。",
        "- `LS_causal_range_gate` 只使用当前帧以前已接受的同基站历史，不读取未来 TOF。",
        "- 所有原始行均保留；无效时间和定位窗外 TOF 只通过标志字段排除 replay。",
        "",
        "## 解释边界",
        "",
        "- 固定 346 m/s 尚未使用温湿度校正；绝对偏差中包含声速、硬件延迟和坐标测量误差。",
        "- 只有四基站时，单异常识别存在几何歧义；LOO 仅在四基站残差越界后启用。",
        "- EKF 为静态 acoustic-only 对照，过程模型参数不能直接迁移到动态小车。",
        f"- 数据质量表共记录 {len(quality)} 类 session/点位问题，详见 `data_quality_issues.csv`。",
    ]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    """分块计算输入哈希，保证输出可追溯到具体 XLSX。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def csv_ready(frame: pd.DataFrame) -> pd.DataFrame:
    """移除内部 datetime 辅助列；ISO 字段已保留，可无损用于后续 replay。"""
    return frame.drop(columns=[column for column in ("timestamp_dt",) if column in frame], errors="ignore")


def validate_supplied_summaries(
    csv_dir: Path,
    position_summary: pd.DataFrame,
    tof_summary: pd.DataFrame,
) -> pd.DataFrame:
    """比较供应方汇总与本脚本重算值，防止字段适配后悄悄改变统计口径。

    定位比较 mean/P95 主分布；TOF 比较定位时间窗内中位数。误差小于 ``1e-9`` 视为
    数值一致。该检查只审计输入，不会把供应方统计值传入 estimator。
    """
    rows: list[dict[str, object]] = []
    position_path = csv_dir / "定位统计_两轮对比.csv"
    if position_path.exists():
        supplied = pd.read_csv(position_path)
        supplied["point_label"] = supplied["point_label"].map(normalize_point_label)
        merged = supplied.merge(position_summary, on=["session_id", "point_label"], how="outer", indicator=True)
        for _, row in merged.iterrows():
            for source_column, computed_column in (
                ("mean_error_m_inlier", "main_mean_m"),
                ("p95_error_m_inlier", "main_p95_m"),
            ):
                difference = float(row[computed_column] - row[source_column]) if row["_merge"] == "both" else np.nan
                rows.append(
                    {
                        "table": "position",
                        "session_id": row["session_id"],
                        "point_label": row["point_label"],
                        "anchor_id": "",
                        "metric": source_column,
                        "supplied_value": row.get(source_column, np.nan),
                        "computed_value": row.get(computed_column, np.nan),
                        "absolute_difference": abs(difference) if np.isfinite(difference) else np.nan,
                        "matches_1e_9": bool(np.isfinite(difference) and abs(difference) <= 1e-9),
                    }
                )
    tof_path = csv_dir / "TOF统计_两轮对比.csv"
    if tof_path.exists():
        supplied = pd.read_csv(tof_path)
        supplied["point_label"] = supplied["point_label"].map(normalize_point_label)
        supplied["raw_bs_id"] = supplied["bs_addr"].map(parse_bs_id)
        merged = supplied.merge(
            tof_summary,
            on=["session_id", "point_label", "raw_bs_id"],
            how="outer",
            indicator=True,
            suffixes=("_supplied", "_computed"),
        )
        for _, row in merged.iterrows():
            difference = (
                float(row["tof_median_ms"] - row["median_tof_ms"])
                if row["_merge"] == "both"
                else np.nan
            )
            rows.append(
                {
                    "table": "tof",
                    "session_id": row["session_id"],
                    "point_label": row["point_label"],
                    "anchor_id": row.get("raw_bs_id", ""),
                    "metric": "median_tof_ms",
                    "supplied_value": row.get("median_tof_ms", np.nan),
                    "computed_value": row.get("tof_median_ms", np.nan),
                    "absolute_difference": abs(difference) if np.isfinite(difference) else np.nan,
                    "matches_1e_9": bool(np.isfinite(difference) and abs(difference) <= 1e-9),
                }
            )
    return pd.DataFrame(rows)


def main() -> None:
    """执行标准化、质量检查、replay、统计、绘图及可追溯清单写出。"""
    args = build_parser().parse_args()
    data_dir = Path(args.data_dir)
    out = Path(args.out)
    if out.exists() and not args.overwrite:
        raise FileExistsError(f"结果目录已存在：{out}；如需覆盖请使用 --overwrite")
    if out.exists() and args.overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    sessions: list[SessionData] = []
    input_paths: list[Path] = []
    normalized_csv_dir = Path(args.normalized_csv_dir) if args.normalized_csv_dir else None
    for session_index in (1, 2):
        session_id = f"S{session_index}"
        if normalized_csv_dir is not None:
            position_path = normalized_csv_dir / f"定位数据{session_index}_normalized.csv"
            tof_path = normalized_csv_dir / f"超声tof数据{session_index}_normalized.csv"
            position = load_normalized_position_csv(position_path, session_id)
            tof = load_normalized_tof_csv(tof_path, session_id, position)
        else:
            position_path = data_dir / f"定位数据{session_index}.xlsx"
            tof_path = data_dir / f"超声tof数据{session_index}.xlsx"
            position = load_position_workbook(position_path, session_id)
            tof = load_tof_workbook(tof_path, session_id, position)
            csv_ready(position).to_csv(out / f"定位数据{session_index}_normalized.csv", index=False, encoding="utf-8-sig")
            csv_ready(tof).to_csv(out / f"超声tof数据{session_index}_normalized.csv", index=False, encoding="utf-8-sig")
        input_paths.extend([position_path, tof_path])
        sessions.append(SessionData(session_id, position, tof))

    all_position = pd.concat([session.position for session in sessions], ignore_index=True)
    all_tof = pd.concat([session.tof for session in sessions], ignore_index=True)
    frames = make_polling_frames(all_tof, float(args.sound_speed_m_s))
    replay_parts = []
    for (session_id, point), point_frames in frames.groupby(["session_id", "point_label"], sort=True):
        point_position = all_position[(all_position["session_id"] == session_id) & (all_position["point_label"] == point)]
        replay_parts.append(replay_one_series(point_frames, point_position, args))
    replay_results = pd.concat(replay_parts, ignore_index=True)
    frame_counts = frames.groupby(["session_id", "point_label"]).size()
    replay_summary = summarize_replay(replay_results, frame_counts)
    gate_sweep = run_gate_sweep(frames, all_position, frame_counts, args)
    position_summary = summarize_position(all_position)
    tof_summary = summarize_tof(all_tof)
    quality = build_quality_issues(sessions)
    rejection = (
        replay_results[replay_results["dropped_anchor_id"].astype(str).ne("")]
        .groupby(["session_id", "point_label", "method", "dropped_anchor_id"], as_index=False)
        .size()
        .rename(columns={"size": "drop_count"})
    )

    csv_ready(frames).to_csv(out / "replay_polling_frames.csv", index=False, encoding="utf-8-sig")
    replay_results.to_csv(out / "replay_frame_results.csv", index=False, encoding="utf-8-sig")
    replay_summary.to_csv(out / "method_summary_by_session_point.csv", index=False, encoding="utf-8-sig")
    position_summary.to_csv(out / "position_session_comparison.csv", index=False, encoding="utf-8-sig")
    tof_summary.to_csv(out / "tof_session_comparison.csv", index=False, encoding="utf-8-sig")
    quality.to_csv(out / "data_quality_issues.csv", index=False, encoding="utf-8-sig")
    rejection.to_csv(out / "anchor_rejection_summary.csv", index=False, encoding="utf-8-sig")
    gate_sweep.to_csv(out / "gate_threshold_sweep.csv", index=False, encoding="utf-8-sig")
    if normalized_csv_dir is not None:
        validation = validate_supplied_summaries(normalized_csv_dir, position_summary, tof_summary)
        validation.to_csv(out / "supplied_summary_validation.csv", index=False, encoding="utf-8-sig")
        # 三份说明/统计 CSV 不进入 estimator，但哈希仍进入清单，完整记录用户提供的数据包。
        for filename in ("定位统计_两轮对比.csv", "TOF统计_两轮对比.csv", "数据质量问题清单.csv"):
            supporting_path = normalized_csv_dir / filename
            if supporting_path.exists():
                input_paths.append(supporting_path)
    write_plots(out, replay_results, replay_summary)
    write_report(out, position_summary, replay_summary, quality, gate_sweep)

    manifest = {
        "experiment": "two_session_static_robust_ls_ekf_replay",
        "input_mode": "normalized_csv" if normalized_csv_dir is not None else "xlsx",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "coordinate_frame": "software_world; point-label positive x maps to negative x",
        "sound_speed_m_s": float(args.sound_speed_m_s),
        "raw_bs_to_anchor_config_id": {str(key): value + 1 for key, value in RAW_BS_TO_ANCHOR_INDEX.items()},
        "anchor_xyz_m": ANCHORS_XYZ.tolist(),
        "methods": list(METHODS),
        "range_gate_m": float(args.range_gate_m),
        "gate_sweep_m": sorted(set(float(value) for value in args.gate_sweep_m)),
        "loo_residual_gate_m": float(args.loo_residual_gate_m),
        "huber_delta_m": float(args.huber_delta_m),
        "sample_definition": "non-overlapping polling cycles split when bs_group_idx == 0; >=3 unique anchors; span <=3 s",
        "truth_usage": "offline scoring only",
        "input_files": [{"path": str(path), "sha256": sha256(path)} for path in input_paths],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"两轮标准化与鲁棒 replay 完成：{out}")


if __name__ == "__main__":
    main()
