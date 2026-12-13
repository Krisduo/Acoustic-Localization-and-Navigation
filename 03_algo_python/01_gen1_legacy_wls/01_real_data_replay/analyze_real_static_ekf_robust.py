#!/usr/bin/env python3
"""真实静态测距的 LS/EKF、门限与离群处理探索实验。

实验使用 P1--P5，固定 2.5 秒异步聚合窗口，并执行 leave-one-point-out：每次把一个
点作为验证点，只用其余四点估计基站偏差和稳健噪声尺度。比较内容包括：

- 原始 LS、Huber LS、四基站 leave-one-out LS；
- acoustic-only EKF；
- 固定门限与基于预测协方差的自适应门限；
- range gate 0.10/0.20/0.30/0.50/1.00 m；
- 无处理、leave-one-out 预剔除、Huber innovation；
- 有/无基站偏差校正；
- 有/无 position fallback。

真值只用于离线评分、训练折偏差估计和异常事件标签，不参与验证点估计器初始化、
门控或离群判断。所有结论仅适用于静态稳定性与异常抑制，不能证明动态跟踪性能。
"""

from __future__ import annotations

import argparse
import hashlib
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

from analyze_real_static_ls import aggregate_frames, finite_metrics, solve_height_aware_ls
from real_data_io import read_acoustic_log, read_anchor_config, read_total_station_truth


GATES_M = (0.10, 0.20, 0.30, 0.50, 1.00)
GATE_MODES = ("fixed", "adaptive")
ROBUST_MODES = ("none", "leave_one_out", "huber")
BIAS_MODES = (False, True)
FALLBACK_MODES = (False, True)


def build_parser() -> argparse.ArgumentParser:
    """定义实验数据、聚合窗口、门限矩阵和输出位置。"""
    parser = argparse.ArgumentParser(description="真实静态 acoustic-only EKF 与稳健处理实验")
    # 真实静态 EKF 只消费现场回放数据，不允许使用仿真真值作为测量输入。
    parser.add_argument("--data-root", default="experiments/real_data_replay/dataset", help="P1--P5 数据根目录")
    parser.add_argument("--out", default="", help="输出目录；留空时自动命名")
    parser.add_argument("--group-window-s", type=float, default=2.5, help="异步测距聚合窗口，单位秒")
    parser.add_argument("--gates-m", nargs="+", type=float, default=list(GATES_M), help="range gate 扫描值，单位米")
    parser.add_argument("--process-std", type=float, default=0.2, help="EKF 常速度模型过程噪声标准差")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖指定结果目录")
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """创建结果和图片目录，并保护既有实验不被意外覆盖。"""
    out = Path(path_text) if path_text else Path("results/real_data_replay/current/real_static_range_study") / (
        datetime.now().strftime("%Y%m%d_%H%M%S") + "__ekf_robust"
    )
    if out.exists() and not overwrite:
        raise FileExistsError(f"结果目录已存在：{out}；如需覆盖请使用 --overwrite")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "figures").mkdir(exist_ok=True)
    return out


def sha256(path: Path) -> str:
    """计算输入文件哈希，保证结果可以追溯到具体数据版本。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def robust_sigma(values: np.ndarray, floor_m: float = 0.01) -> float:
    """用 1.4826×MAD 估计随机误差尺度，并设置数值稳定下限。"""
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return float(floor_m)
    median = float(np.median(values))
    return max(float(1.4826 * np.median(np.abs(values - median))), float(floor_m))


def load_inputs(data_root: Path, group_window_s: float) -> tuple[dict[str, dict[str, object]], list[dict[str, str]]]:
    """读取五点数据，并建立带原始 range error 标签的聚合帧。

    ``aggregate_frames`` 保存 source_line_no。本函数再按源日志行号回填原始测距误差，
    使异常事件可离线标注，同时保证标签不会进入估计器输入。
    """
    points: dict[str, dict[str, object]] = {}
    hashes: list[dict[str, str]] = []
    for point_index in range(1, 6):
        point_id = f"P{point_index}"
        point_dir = data_root / f"{point_id}_static_replay"
        log_path = point_dir / "acoustic_log.csv"
        config_path = point_dir / "anchor_config.yaml"
        truth_path = point_dir / "total_station_truth.csv"
        log = read_acoustic_log(log_path)
        cfg = read_anchor_config(config_path)
        truth, _ = read_total_station_truth(truth_path, cfg)
        anchor_ids = [int(value) for value in cfg.anchors["id"]]
        frames = aggregate_frames(log, anchor_ids, group_window_s)
        by_line = log.set_index("source_line_no")
        for anchor_id in anchor_ids:
            source_lines = frames[f"anchor_{anchor_id}_source_line_no"].astype(int)
            frames[f"anchor_{anchor_id}_raw_error_m"] = [
                float(by_line.loc[line_no, "range_error_m"]) if line_no in by_line.index else np.nan
                for line_no in source_lines
            ]
        points[point_id] = {
            "log": log,
            "frames": frames,
            "anchors_xyz": cfg.anchors[["x", "y", "z"]].to_numpy(dtype=float),
            "anchor_ids": anchor_ids,
            "true_xyz": truth[["x_tag", "y_tag", "z_tag"]].iloc[0].to_numpy(dtype=float),
        }
        # 三类输入都会影响定位结果，实验清单必须逐一记录，不能只哈希测距日志。
        for input_path in (log_path, config_path, truth_path):
            hashes.append({"path": str(input_path), "sha256": sha256(input_path)})
    return points, hashes


def training_calibration(
    points: dict[str, dict[str, object]], held_out: str
) -> tuple[np.ndarray, float, pd.DataFrame]:
    """只用其余四点估计 A1--A4 固定偏差和随机噪声尺度。

    每基站偏差取训练数据 range_error 的中位数。噪声尺度先减去对应偏差，再对所有基站
    残差计算稳健 MAD；这避免验证点真值泄漏进偏差校正或 EKF 测量协方差。
    """
    train_rows = []
    for point_id, payload in points.items():
        if point_id != held_out:
            train_rows.append(payload["log"][["anchor_id", "range_error_m"]])
    train = pd.concat(train_rows, ignore_index=True)
    bias = np.zeros(4, dtype=float)
    centered = []
    for anchor_id in range(1, 5):
        errors = train.loc[train["anchor_id"].astype(int) == anchor_id, "range_error_m"].to_numpy(dtype=float)
        bias[anchor_id - 1] = float(np.median(errors))
        centered.extend((errors - bias[anchor_id - 1]).tolist())
    sigma_m = robust_sigma(np.asarray(centered))
    audit = pd.DataFrame(
        {
            "held_out_point": held_out,
            "anchor_id": np.arange(1, 5, dtype=int),
            "bias_m": bias,
            "shared_robust_sigma_m": sigma_m,
            "training_points": ",".join(sorted(point_id for point_id in points if point_id != held_out)),
        }
    )
    return bias, sigma_m, audit


def slant_ranges(xy: np.ndarray, anchors_xyz: np.ndarray, tag_z_m: float) -> np.ndarray:
    """计算给定 x/y 和固定标签高度下到各基站的三维斜距。"""
    horizontal = xy[None, :] - anchors_xyz[:, :2]
    vertical = float(tag_z_m) - anchors_xyz[:, 2]
    return np.sqrt(np.sum(horizontal * horizontal, axis=1) + vertical * vertical)


def huber_ls(
    anchors_xyz: np.ndarray,
    ranges: np.ndarray,
    valid: np.ndarray,
    tag_z_m: float,
    delta_m: float,
) -> tuple[np.ndarray, str]:
    """使用迭代重加权最小二乘求 Huber 稳健位置解。

    小残差权重为 1；大残差权重为 ``delta/|residual|``，从而降低异常测距影响但不直接
    删除基站。初值使用普通 height-aware LS，求解过程不使用真实 x/y。
    """
    valid = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
    xy, reason = solve_height_aware_ls(anchors_xyz, ranges, valid, tag_z_m)
    if reason != "ok":
        return xy, reason
    idx = np.where(valid)[0]
    for _ in range(20):
        predicted = slant_ranges(xy, anchors_xyz, tag_z_m)[idx]
        residual = predicted - ranges[idx]
        weights = np.ones_like(residual)
        large = np.abs(residual) > delta_m
        weights[large] = delta_m / np.maximum(np.abs(residual[large]), 1e-12)
        dxdy = xy[None, :] - anchors_xyz[idx, :2]
        jacobian = dxdy / np.maximum(predicted[:, None], 1e-9)
        root_w = np.sqrt(weights)
        step, *_ = np.linalg.lstsq(jacobian * root_w[:, None], -residual * root_w, rcond=None)
        xy = xy + step
        if float(np.linalg.norm(step)) < 1e-8:
            break
    return xy, "ok"


def leave_one_out_filter(
    anchors_xyz: np.ndarray,
    ranges: np.ndarray,
    valid: np.ndarray,
    tag_z_m: float,
    threshold_m: float,
) -> tuple[np.ndarray, int | None]:
    """用四个三基站候选解寻找单个可疑基站，不读取真值标签。

    每个候选解删除一个基站后，以全部四条测距的 Huber 损失评分。只有被删除基站相对
    候选位置的残差超过阈值时才真正剔除，避免在四条测距一致时机械删除一个基站。
    """
    filtered = np.asarray(valid, dtype=bool).copy()
    idx = np.where(filtered & np.isfinite(ranges))[0]
    if idx.size != 4:
        return filtered, None
    best: tuple[float, int, np.ndarray] | None = None
    delta = max(float(threshold_m), 0.05)
    for dropped in idx:
        candidate_valid = filtered.copy()
        candidate_valid[dropped] = False
        xy, reason = solve_height_aware_ls(anchors_xyz, ranges, candidate_valid, tag_z_m)
        if reason != "ok":
            continue
        residual = ranges[idx] - slant_ranges(xy, anchors_xyz, tag_z_m)[idx]
        abs_residual = np.abs(residual)
        loss = np.where(abs_residual <= delta, 0.5 * residual * residual, delta * (abs_residual - 0.5 * delta))
        score = float(np.sum(loss))
        if best is None or score < best[0]:
            best = (score, int(dropped), xy)
    if best is None:
        return filtered, None
    _, dropped, xy = best
    dropped_residual = abs(float(ranges[dropped] - slant_ranges(xy, anchors_xyz, tag_z_m)[dropped]))
    if dropped_residual > threshold_m:
        filtered[dropped] = False
        return filtered, dropped
    return filtered, None


class StaticSlantRangeEKF:
    """针对静态实验的四状态 acoustic-only EKF。

    状态仍为 ``[x, y, vx, vy]``，预测模型与现有 RangeEKF 一致；观测模型改为包含
    anchor z 和已知 tag z 的三维斜距。类本身不读取真值或异常标签。
    """

    def __init__(self, init_xy: np.ndarray, process_std: float):
        """使用首个稳健 LS 位置初始化状态，速度初值固定为零。"""
        self.x = np.array([init_xy[0], init_xy[1], 0.0, 0.0], dtype=float)
        self.P = np.diag([0.25, 0.25, 0.5, 0.5])
        self.process_std = float(process_std)

    def predict(self, dt: float) -> None:
        """按常速度模型推进状态和协方差。"""
        dt = max(float(dt), 0.0)
        F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float)
        q = self.process_std**2
        Q = q * np.array(
            [[dt**4 / 4, 0, dt**3 / 2, 0], [0, dt**4 / 4, 0, dt**3 / 2], [dt**3 / 2, 0, dt**2, 0], [0, dt**3 / 2, 0, dt**2]],
            dtype=float,
        )
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q

    def update(
        self,
        anchors_xyz: np.ndarray,
        ranges: np.ndarray,
        valid: np.ndarray,
        tag_z_m: float,
        sigma_m: float,
        gate_m: float,
        gate_mode: str,
        robust_mode: str,
        allow_fallback: bool,
    ) -> dict[str, object]:
        """执行预剔除、innovation 门控、Huber 加权和可选位置 fallback。"""
        input_valid = np.asarray(valid, dtype=bool) & np.isfinite(ranges)
        prefiltered = input_valid.copy()
        prefilter_dropped: int | None = None
        if robust_mode == "leave_one_out":
            prefiltered, prefilter_dropped = leave_one_out_filter(
                anchors_xyz, ranges, input_valid, tag_z_m, max(3.0 * sigma_m, 0.10)
            )
        predicted = slant_ranges(self.x[:2], anchors_xyz, tag_z_m)
        residual = ranges - predicted
        accepted = prefiltered.copy()
        gates = np.full(len(ranges), float(gate_m))
        for anchor_index in np.where(prefiltered)[0]:
            diff = self.x[:2] - anchors_xyz[anchor_index, :2]
            H_i = np.zeros(4, dtype=float)
            H_i[:2] = diff / max(float(predicted[anchor_index]), 1e-9)
            if gate_mode == "adaptive":
                predicted_std = math.sqrt(max(float(H_i @ self.P @ H_i.T), 0.0) + sigma_m**2)
                gates[anchor_index] = min(float(gate_m), max(3.0 * sigma_m, 3.0 * predicted_std, 0.05))
            if abs(float(residual[anchor_index])) > gates[anchor_index]:
                accepted[anchor_index] = False
        rejected_count = int(np.sum(input_valid & ~accepted))
        accepted_idx = np.where(accepted)[0]
        fallback = False
        reason = "ok"
        if accepted_idx.size < 3:
            reason = "not_enough_accepted_anchors"
            if allow_fallback:
                fallback_valid = prefiltered if int(np.sum(prefiltered)) >= 3 else input_valid
                xy, ls_reason = huber_ls(anchors_xyz, ranges, fallback_valid, tag_z_m, max(2.0 * sigma_m, 0.05))
                if ls_reason == "ok":
                    self.x[:2] = xy
                    self.x[2:] = 0.0
                    self.P[:2, :2] += np.eye(2) * max(0.05, sigma_m) ** 2
                    fallback = True
                    reason = "position_fallback_huber_ls"
        else:
            pred_used = predicted[accepted_idx]
            dxdy = self.x[:2][None, :] - anchors_xyz[accepted_idx, :2]
            H = np.zeros((accepted_idx.size, 4), dtype=float)
            H[:, :2] = dxdy / np.maximum(pred_used[:, None], 1e-9)
            innovation = ranges[accepted_idx] - pred_used
            weights = np.ones(accepted_idx.size, dtype=float)
            if robust_mode == "huber":
                delta = max(2.0 * sigma_m, 0.05)
                large = np.abs(innovation) > delta
                weights[large] = delta / np.maximum(np.abs(innovation[large]), 1e-12)
            R = np.diag((sigma_m**2) / np.maximum(weights, 1e-6))
            S = H @ self.P @ H.T + R
            K = self.P @ H.T @ np.linalg.pinv(S)
            self.x = self.x + K @ innovation
            self.P = (np.eye(4) - K @ H) @ self.P
        return {
            "accepted_update": reason == "ok",
            "accepted_anchor_count": int(accepted_idx.size),
            "rejected_anchor_count": rejected_count,
            "prefilter_dropped_anchor_id": "" if prefilter_dropped is None else int(prefilter_dropped + 1),
            "fallback_used": fallback,
            "reason": reason,
            "max_abs_innovation_m": float(np.nanmax(np.abs(residual[input_valid]))) if np.any(input_valid) else np.nan,
            "mean_gate_m": float(np.mean(gates[prefiltered])) if np.any(prefiltered) else np.nan,
        }


def frame_arrays(frame: pd.Series, anchor_ids: list[int], bias: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """从宽表帧提取测距和有效掩码，并按需减去训练折基站偏差。"""
    ranges = np.array([frame[f"anchor_{anchor_id}_range_m"] for anchor_id in anchor_ids], dtype=float)
    valid = np.isfinite(ranges)
    return ranges - bias, valid


def evaluate_ls_methods(
    points: dict[str, dict[str, object]],
    held_out: str,
    bias_estimate: np.ndarray,
    sigma_m: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """在验证点比较普通、Huber 和 leave-one-out LS，有/无偏差校正。"""
    payload = points[held_out]
    frames: pd.DataFrame = payload["frames"]
    anchors_xyz: np.ndarray = payload["anchors_xyz"]
    anchor_ids: list[int] = payload["anchor_ids"]
    true_xyz: np.ndarray = payload["true_xyz"]
    result_rows = []
    for bias_enabled in BIAS_MODES:
        bias = bias_estimate if bias_enabled else np.zeros(4)
        for _, frame in frames.iterrows():
            ranges, valid = frame_arrays(frame, anchor_ids, bias)
            if int(np.sum(valid)) < 3:
                continue
            for method in ("ls_raw", "ls_huber", "ls_leave_one_out"):
                used = valid.copy()
                dropped = None
                if method == "ls_leave_one_out":
                    used, dropped = leave_one_out_filter(anchors_xyz, ranges, valid, true_xyz[2], max(3 * sigma_m, 0.10))
                if method == "ls_huber":
                    xy, reason = huber_ls(anchors_xyz, ranges, used, true_xyz[2], max(2 * sigma_m, 0.05))
                else:
                    xy, reason = solve_height_aware_ls(anchors_xyz, ranges, used, true_xyz[2])
                error = float(np.linalg.norm(xy - true_xyz[:2])) if reason == "ok" else np.nan
                result_rows.append(
                    {"point_id": held_out, "timestamp": frame["timestamp"], "method": method, "bias_calibrated": bias_enabled,
                     "error_m": error, "used_anchor_count": int(np.sum(used)), "dropped_anchor_id": "" if dropped is None else int(dropped + 1)}
                )
    detail = pd.DataFrame(result_rows)
    summary_rows = []
    for key, group in detail.groupby(["point_id", "method", "bias_calibrated"], sort=True):
        point_id, method, bias_enabled = key
        metrics = finite_metrics(group["error_m"])
        metrics["total_frame_count"] = int(len(group))
        metrics["valid_frame_rate"] = float(metrics["valid_count"] / len(group)) if len(group) else np.nan
        summary_rows.append({"point_id": point_id, "method": method, "bias_calibrated": bias_enabled, **metrics})
    return detail, pd.DataFrame(summary_rows)


def anomaly_recovery(results: pd.DataFrame, threshold_m: float = 0.20) -> dict[str, float | int]:
    """统计异常测距片段结束后 EKF 回到 0.2 m 内并连续保持两帧所需时间。"""
    if results.empty:
        return {"anomaly_event_count": 0, "recovered_event_count": 0, "recovery_rate": np.nan, "median_recovery_s": np.nan, "p95_recovery_s": np.nan, "max_recovery_s": np.nan}
    flags = results["anomaly_frame"].to_numpy(dtype=bool)
    times = results["timestamp"].to_numpy(dtype=float)
    errors = results["error_m"].to_numpy(dtype=float)
    event_ends = [i for i in range(len(flags)) if flags[i] and (i == len(flags) - 1 or not flags[i + 1])]
    recovery_times = []
    for end in event_ends:
        for j in range(end + 1, len(flags) - 1):
            if flags[j]:
                break
            if np.isfinite(errors[j]) and np.isfinite(errors[j + 1]) and errors[j] <= threshold_m and errors[j + 1] <= threshold_m:
                recovery_times.append(float(times[j] - times[end]))
                break
    count = len(event_ends)
    recovered = len(recovery_times)
    return {
        "anomaly_event_count": count,
        "recovered_event_count": recovered,
        "recovery_rate": float(recovered / count) if count else np.nan,
        "median_recovery_s": float(np.median(recovery_times)) if recovery_times else np.nan,
        "p95_recovery_s": float(np.quantile(recovery_times, 0.95)) if recovery_times else np.nan,
        "max_recovery_s": float(np.max(recovery_times)) if recovery_times else np.nan,
    }


def run_ekf_variant(
    point_id: str,
    payload: dict[str, object],
    bias_estimate: np.ndarray,
    sigma_m: float,
    gate_m: float,
    gate_mode: str,
    robust_mode: str,
    bias_calibrated: bool,
    allow_fallback: bool,
    process_std: float,
) -> tuple[pd.DataFrame, dict[str, object]]:
    """运行一个 EKF 参数组合，并返回逐帧诊断和汇总指标。"""
    frames: pd.DataFrame = payload["frames"]
    anchors_xyz: np.ndarray = payload["anchors_xyz"]
    anchor_ids: list[int] = payload["anchor_ids"]
    true_xyz: np.ndarray = payload["true_xyz"]
    bias = bias_estimate if bias_calibrated else np.zeros(4)
    ekf: StaticSlantRangeEKF | None = None
    last_t: float | None = None
    rows = []
    for _, frame in frames.iterrows():
        ranges, valid = frame_arrays(frame, anchor_ids, bias)
        anomaly = any(abs(float(frame[f"anchor_{anchor_id}_raw_error_m"])) > 0.20 for anchor_id in anchor_ids if np.isfinite(frame[f"anchor_{anchor_id}_raw_error_m"]))
        initialized_now = False
        if ekf is None and int(np.sum(valid)) >= 3:
            init_xy, reason = huber_ls(anchors_xyz, ranges, valid, true_xyz[2], max(2 * sigma_m, 0.05))
            if reason == "ok":
                ekf = StaticSlantRangeEKF(init_xy, process_std)
                last_t = float(frame["timestamp"])
                initialized_now = True
        if ekf is None:
            xy = np.array([np.nan, np.nan])
            diag = {"accepted_update": False, "accepted_anchor_count": 0, "rejected_anchor_count": 0, "prefilter_dropped_anchor_id": "", "fallback_used": False, "reason": "not_initialized", "max_abs_innovation_m": np.nan, "mean_gate_m": np.nan}
        elif initialized_now:
            xy = ekf.x[:2].copy()
            diag = {"accepted_update": False, "accepted_anchor_count": int(np.sum(valid)), "rejected_anchor_count": 0, "prefilter_dropped_anchor_id": "", "fallback_used": False, "reason": "initialized_from_huber_ls", "max_abs_innovation_m": np.nan, "mean_gate_m": np.nan}
        else:
            ekf.predict(float(frame["timestamp"] - last_t))
            diag = ekf.update(anchors_xyz, ranges, valid, true_xyz[2], sigma_m, gate_m, gate_mode, robust_mode, allow_fallback)
            last_t = float(frame["timestamp"])
            xy = ekf.x[:2].copy()
        error = float(np.linalg.norm(xy - true_xyz[:2])) if np.all(np.isfinite(xy)) else np.nan
        rows.append({"point_id": point_id, "timestamp": float(frame["timestamp"]), "error_m": error, "anomaly_frame": anomaly, **diag})
    detail = pd.DataFrame(rows)
    metrics = finite_metrics(detail["error_m"])
    metrics["total_frame_count"] = int(len(detail))
    metrics["valid_frame_rate"] = float(metrics["valid_count"] / len(detail)) if len(detail) else np.nan
    early = finite_metrics(detail.loc[detail["timestamp"] <= detail["timestamp"].min() + 5.0, "error_m"])
    steady = finite_metrics(detail.loc[detail["timestamp"] > detail["timestamp"].min() + 5.0, "error_m"])
    summary = {
        "point_id": point_id, "gate_m": gate_m, "gate_mode": gate_mode, "robust_mode": robust_mode,
        "bias_calibrated": bias_calibrated, "allow_fallback": allow_fallback, "range_sigma_m": sigma_m,
        **metrics,
        "early_5s_mae_m": early["mae_m"], "steady_mae_m": steady["mae_m"],
        "accepted_update_rate": float(detail["accepted_update"].mean()),
        "rejected_anchor_frame_rate": float((detail["rejected_anchor_count"] > 0).mean()),
        "fallback_rate": float(detail["fallback_used"].mean()),
        "no_update_rate": float((~detail["accepted_update"] & ~detail["fallback_used"]).mean()),
        "mean_max_abs_innovation_m": float(detail["max_abs_innovation_m"].mean()),
        **anomaly_recovery(detail),
    }
    return detail, summary


def macro_average(summary: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """先点内统计再对五点等权宏平均，避免 P2 长日志支配总体结论。"""
    numeric = [column for column in summary.columns if column not in keys + ["point_id"] and pd.api.types.is_numeric_dtype(summary[column])]
    result = summary.groupby(keys, dropna=False, as_index=False)[numeric].mean()
    # 事件数是可加计数，不能像误差指标一样对五点取平均；恢复率也由总事件数重新计算。
    if {"anomaly_event_count", "recovered_event_count"}.issubset(summary.columns):
        counts = summary.groupby(keys, dropna=False, as_index=False)[
            ["anomaly_event_count", "recovered_event_count"]
        ].sum()
        result = result.drop(columns=["anomaly_event_count", "recovered_event_count"]).merge(counts, on=keys)
        result["recovery_rate"] = result["recovered_event_count"] / result["anomaly_event_count"].replace(0, np.nan)
    return result


def select_best(
    ekf_macro: pd.DataFrame,
    ls_macro: pd.DataFrame,
    ekf_by_point: pd.DataFrame,
    ls_by_point: pd.DataFrame,
) -> tuple[pd.Series, pd.DataFrame]:
    """按逐点一致性、最差误差和有效率门槛筛选探索性候选。"""
    baseline = ls_macro[(ls_macro["method"] == "ls_raw") & (~ls_macro["bias_calibrated"])].iloc[0]
    baseline_points = ls_by_point[(ls_by_point["method"] == "ls_raw") & (~ls_by_point["bias_calibrated"])].set_index("point_id")
    config_keys = ["gate_m", "gate_mode", "robust_mode", "bias_calibrated", "allow_fallback"]
    consistency_rows = []
    for config, group in ekf_by_point.groupby(config_keys, dropna=False):
        by_point = group.set_index("point_id")
        consistency_rows.append(
            dict(zip(config_keys, config))
            | {
                "p95_improved_point_count": int((by_point["p95_m"] < baseline_points["p95_m"]).sum()),
                "mae_improved_point_count": int((by_point["mae_m"] < baseline_points["mae_m"]).sum()),
                "worst_point_max_m": float(by_point["max_m"].max()),
            }
        )
    candidates = ekf_macro.copy()
    candidates = candidates.merge(pd.DataFrame(consistency_rows), on=config_keys, how="left", validate="one_to_one")
    candidates["p95_improved_vs_ls"] = candidates["p95_m"] < baseline["p95_m"]
    candidates["max_not_worse_vs_ls"] = candidates["worst_point_max_m"] <= float(baseline_points["max_m"].max()) + 1e-12
    candidates["valid_rate_ok"] = candidates["valid_frame_rate"] >= float(baseline["valid_frame_rate"]) - 0.02
    candidates["cross_point_consistent"] = candidates["p95_improved_point_count"] >= 4
    candidates["passes_adoption_gate"] = (
        candidates["p95_improved_vs_ls"]
        & candidates["max_not_worse_vs_ls"]
        & candidates["valid_rate_ok"]
        & candidates["cross_point_consistent"]
    )
    eligible = candidates[candidates["passes_adoption_gate"]]
    pool = eligible if not eligible.empty else candidates
    best = pool.sort_values(["p95_m", "mae_m", "outlier_rate_gt_0p5m"]).iloc[0]
    return best, candidates


def write_plots(out_dir: Path, gate_curve: pd.DataFrame, comparison: pd.DataFrame, recovery: pd.DataFrame) -> None:
    """生成门限曲线、方法比较和异常恢复三张静态图，并使用一致的蓝/橙配色。"""
    fig, ax = plt.subplots(figsize=(8, 5), dpi=160)
    for gate_mode, group in gate_curve.groupby("gate_mode"):
        group = group.sort_values("gate_m")
        style = "-o" if gate_mode == "fixed" else "--s"
        ax.plot(group["gate_m"], group["p95_m"], style, label=gate_mode)
    ax.set(title="EKF gate sweep", xlabel="range gate (m)", ylabel="five-point macro P95 error (m)")
    ax.set_ylim(bottom=0); ax.grid(True, alpha=0.3); ax.legend(); fig.tight_layout()
    fig.savefig(out_dir / "figures/gate_sweep.png"); plt.close(fig)

    ordered = comparison.sort_values("mae_m")
    fig, ax = plt.subplots(figsize=(9, 5), dpi=160)
    ax.barh(ordered["label"], ordered["mae_m"], color="#3274A1", edgecolor="#1F2933")
    ax.set(title="Static localization method comparison", xlabel="five-point macro MAE (m)")
    ax.set_xlim(left=0); ax.grid(True, axis="x", alpha=0.3); fig.tight_layout()
    fig.savefig(out_dir / "figures/method_comparison.png"); plt.close(fig)

    ordered = recovery.sort_values("median_recovery_s")
    fig, ax = plt.subplots(figsize=(9, 5), dpi=160)
    ax.barh(ordered["label"], ordered["median_recovery_s"], color="#E1812C", edgecolor="#1F2933")
    ax.set(title="Recovery after labeled range-anomaly episodes", xlabel="median recovery time (s)")
    ax.set_xlim(left=0); ax.grid(True, axis="x", alpha=0.3); fig.tight_layout()
    fig.savefig(out_dir / "figures/anomaly_recovery.png"); plt.close(fig)


def write_markdown_report(
    out_dir: Path,
    best: pd.Series,
    comparison: pd.DataFrame,
    gate_curve: pd.DataFrame,
    selected_by_point: pd.DataFrame,
) -> None:
    """写出便于代码审查的中文 Markdown 技术报告。"""
    def table(df: pd.DataFrame, columns: list[str]) -> str:
        """将小型结果表转换为 Markdown，数值保留足够复核精度。"""
        lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
        for _, row in df[columns].iterrows():
            lines.append("| " + " | ".join(f"{row[c]:.5g}" if isinstance(row[c], (float, np.floating)) else str(row[c]) for c in columns) + " |")
        return "\n".join(lines)
    best_text = f"gate={best['gate_m']:.2f} m, {best['gate_mode']}, {best['robust_mode']}, bias={bool(best['bias_calibrated'])}, fallback={bool(best['allow_fallback'])}"
    adoption_text = (
        "该配置通过了预设采用门槛。"
        if bool(best["passes_adoption_gate"])
        else "120 组配置均未通过预设采用门槛；该配置仅是宏平均 P95 最低的探索性候选，不建议据此替换当前链路。"
    )
    lines = [
        "# 真实静态 acoustic-only EKF、门限与稳健处理报告", "",
        "## 技术摘要", "",
        f"宏平均 P95 最低的 EKF 为 `{best_text}`，五点宏平均 MAE={best['mae_m']:.4f} m、P95={best['p95_m']:.4f} m。",
        adoption_text,
        f"它只在 {int(best['p95_improved_point_count'])}/5 个点降低 P95，最差点最大误差为 {best['worst_point_max_m']:.4f} m。",
        "本结果只验证静态稳定性和异常抑制；窗口会重复使用旧测距，不能证明动态跟踪能力。", "",
        "## LS 与 EKF 对比", "", table(comparison, ["label", "mae_m", "p95_m", "max_m", "outlier_rate_gt_0p5m"]), "",
        "## 探索性最低 P95 EKF 的逐点结果", "", table(selected_by_point, ["point_id", "mae_m", "p95_m", "max_m", "accepted_update_rate", "fallback_rate", "no_update_rate"]), "",
        "## 基础门限扫描", "", table(gate_curve, ["gate_mode", "gate_m", "mae_m", "p95_m", "fallback_rate", "rejected_anchor_frame_rate"]), "",
        "## 指标定义与方法", "",
        "- MAE/P95/max 均为二维位置欧氏误差，先点内计算再五点等权宏平均；采用门槛的最大误差使用五点中的最差值。",
        "- 采用门槛要求：宏平均 P95 改善、至少 4/5 点 P95 改善、最差最大误差不增、有效帧率下降不超过 2 个百分点。",
        "- 偏差校正和 range sigma 只用验证点之外的四点估计。",
        "- leave-one-out 和 Huber 不读取验证点真值；真值只用于评分与异常事件标签。",
        "- 异常事件定义为聚合帧内至少一条原始测距绝对误差大于 0.20 m。", "",
        "## 局限与验证结论", "",
        "- 当前全部为静态点，EKF 平滑优势不能外推到动态目标。",
        "- 2.5 秒窗口内旧测距会在多个输出帧重复进入 EKF，观测并非统计独立。",
        "- 只有五个空间点，参数选择属于探索性模型选择，没有独立最终测试集。",
        "- 结果适合指导下一轮动态采集和生产实现，不应直接作为动态性能结论。",
    ]
    (out_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """执行全部留一点 LS/EKF 实验、选择候选方案并输出报告与可追溯文件。"""
    args = build_parser().parse_args()
    out_dir = ensure_out_dir(args.out, args.overwrite)
    points, hashes = load_inputs(Path(args.data_root), float(args.group_window_s))
    ls_details, ls_summaries, ekf_summaries, calibration_rows = [], [], [], []
    calibrations: dict[str, tuple[np.ndarray, float]] = {}
    for held_out in sorted(points):
        bias, sigma, calibration_audit = training_calibration(points, held_out)
        calibrations[held_out] = (bias, sigma)
        calibration_rows.append(calibration_audit)
        detail, summary = evaluate_ls_methods(points, held_out, bias, sigma)
        ls_details.append(detail); ls_summaries.append(summary)
        for gate_m in sorted(set(float(value) for value in args.gates_m)):
            for gate_mode in GATE_MODES:
                for robust_mode in ROBUST_MODES:
                    for bias_enabled in BIAS_MODES:
                        for fallback_enabled in FALLBACK_MODES:
                            _, row = run_ekf_variant(held_out, points[held_out], bias, sigma, gate_m, gate_mode, robust_mode, bias_enabled, fallback_enabled, float(args.process_std))
                            ekf_summaries.append(row)
    ls_detail = pd.concat(ls_details, ignore_index=True)
    ls_by_point = pd.concat(ls_summaries, ignore_index=True)
    ekf_by_point = pd.DataFrame(ekf_summaries)
    ls_macro = macro_average(ls_by_point, ["method", "bias_calibrated"])
    ekf_macro = macro_average(ekf_by_point, ["gate_m", "gate_mode", "robust_mode", "bias_calibrated", "allow_fallback"])
    best, candidate_flags = select_best(ekf_macro, ls_macro, ekf_by_point, ls_by_point)

    # 基础 gate 曲线固定在无偏差、无稳健预处理、允许 fallback，单独观察门限和门限模式。
    gate_curve = ekf_macro[(ekf_macro["robust_mode"] == "none") & (~ekf_macro["bias_calibrated"]) & (ekf_macro["allow_fallback"])].copy()
    current_like = ekf_macro[
        (ekf_macro["gate_m"] == 0.50)
        & (ekf_macro["gate_mode"] == "adaptive")
        & (ekf_macro["robust_mode"] == "none")
        & (~ekf_macro["bias_calibrated"])
        & (ekf_macro["allow_fallback"])
    ].iloc[0]
    selected_configs = [
        ("LS raw", ls_macro[(ls_macro.method == "ls_raw") & (~ls_macro.bias_calibrated)].iloc[0]),
        ("LS Huber", ls_macro[(ls_macro.method == "ls_huber") & (~ls_macro.bias_calibrated)].iloc[0]),
        ("LS leave-one-out", ls_macro[(ls_macro.method == "ls_leave_one_out") & (~ls_macro.bias_calibrated)].iloc[0]),
        ("LS calibrated Huber", ls_macro[(ls_macro.method == "ls_huber") & (ls_macro.bias_calibrated)].iloc[0]),
        ("EKF current-like", current_like),
        ("Best EKF", best),
    ]
    comparison = pd.DataFrame([{"label": label, **{k: row[k] for k in ["mae_m", "p95_m", "max_m", "outlier_rate_gt_0p5m"]}} for label, row in selected_configs])
    recovery = pd.DataFrame(
        [
            {"label": "EKF current-like", "median_recovery_s": current_like["median_recovery_s"]},
            {"label": "Lowest-P95 EKF", "median_recovery_s": best["median_recovery_s"]},
        ]
    )

    # 参数扫描只保存汇总；这里重跑两个代表配置，保留逐帧接受、拒绝、fallback 和恢复审计轨迹。
    selected_detail_rows = []
    selected_summary_rows = []
    trace_configs = [("EKF current-like", current_like), ("Lowest-P95 EKF", best)]
    for label, config in trace_configs:
        for point_id in sorted(points):
            bias, sigma = calibrations[point_id]
            detail, summary = run_ekf_variant(
                point_id,
                points[point_id],
                bias,
                sigma,
                float(config["gate_m"]),
                str(config["gate_mode"]),
                str(config["robust_mode"]),
                bool(config["bias_calibrated"]),
                bool(config["allow_fallback"]),
                float(args.process_std),
            )
            detail.insert(0, "config_label", label)
            summary["config_label"] = label
            selected_detail_rows.append(detail)
            selected_summary_rows.append(summary)
    selected_detail = pd.concat(selected_detail_rows, ignore_index=True)
    selected_by_point = pd.DataFrame(selected_summary_rows)
    lowest_p95_by_point = selected_by_point[selected_by_point["config_label"] == "Lowest-P95 EKF"]

    ls_detail.to_csv(out_dir / "ls_frame_results.csv", index=False, encoding="utf-8")
    ls_by_point.to_csv(out_dir / "ls_summary_by_point.csv", index=False, encoding="utf-8")
    ls_macro.to_csv(out_dir / "ls_macro_summary.csv", index=False, encoding="utf-8")
    ekf_by_point.to_csv(out_dir / "ekf_summary_by_point.csv", index=False, encoding="utf-8")
    ekf_macro.to_csv(out_dir / "ekf_parameter_sweep.csv", index=False, encoding="utf-8")
    candidate_flags.to_csv(out_dir / "ekf_candidate_checks.csv", index=False, encoding="utf-8")
    pd.concat(calibration_rows, ignore_index=True).to_csv(out_dir / "leave_one_point_out_calibration.csv", index=False, encoding="utf-8")
    selected_detail.to_csv(out_dir / "selected_ekf_frame_results.csv", index=False, encoding="utf-8")
    selected_by_point.to_csv(out_dir / "selected_ekf_summary_by_point.csv", index=False, encoding="utf-8")
    gate_curve.to_csv(out_dir / "gate_curve.csv", index=False, encoding="utf-8")
    comparison.to_csv(out_dir / "method_comparison.csv", index=False, encoding="utf-8")
    pd.DataFrame([best]).to_csv(out_dir / "selected_ekf_config.csv", index=False, encoding="utf-8")
    write_plots(out_dir, gate_curve, comparison, recovery)
    write_markdown_report(out_dir, best, comparison, gate_curve, lowest_p95_by_point)
    manifest = {
        "experiment": "real_static_ekf_gate_robustness", "created_at": datetime.now().isoformat(timespec="seconds"),
        "group_window_s": float(args.group_window_s), "gates_m": sorted(set(float(x) for x in args.gates_m)),
        "gate_modes": list(GATE_MODES), "robust_modes": list(ROBUST_MODES), "bias_modes": list(BIAS_MODES),
        "fallback_modes": list(FALLBACK_MODES), "process_std": float(args.process_std),
        "validation": "leave_one_point_out calibration; five-point macro evaluation", "input_files": hashes,
        "adoption_gate_passed": bool(best["passes_adoption_gate"]),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"EKF/门限/稳健实验完成：{out_dir}")


if __name__ == "__main__":
    main()
