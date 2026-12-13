#!/usr/bin/env python3
"""房间声学模拟和GCC-PHAT及SRP-PHAT声源定位程序。

本程序使用pyroomacoustics库进行房间声学模拟和多通道信号生成。
GCC-PHAT（广义互相关-相位变换）和SRP-PHAT（Steered Response Power-相位变换）
算法已在此实现，可以直接检查和修改中间曲线和空间评分图。

主要功能：
  - 单次模拟模式：生成单个场景的房间模拟和声源定位
  - 扫描模式：遍历RT60和SNR参数组合，生成性能评估

Legacy功能：
  - GCC-PHAT + SRP-PHAT baseline

v2目标：
  - ring9 + ultrasonic chirp + TOF + DOA + four-module fusion

指标说明：
  - GCC-PHAT输出TDOA；
  - SRP-PHAT保留为单模组空间响应/距离退化baseline；
  - srp_error_m / srp_spatial_search_error_m是空间搜索误差，不是主动测距误差；
  - TOF的range_error_m/range_rmse_m才表示主动测距误差；
  - four_ring9的TOF/DOA fusion是最终多模组定位结果。
  - fusion4主误差列为tof_only_error_m、doa_only_error_m、tof_doa_error_m；
    error_tof_m、error_doa_m、error_tof_doa_m、fusion_error_m仅作为旧CSV兼容别名。
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from uuid import uuid4

import matplotlib

# 设置matplotlib后端为非交互模式（用于无界面环境）
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.signal import butter, chirp, correlate, find_peaks, sosfilt

# 导入pyroomacoustics库（房间声学仿真库）
try:
    import pyroomacoustics as pra
except ImportError as exc:
    raise SystemExit(
        "Missing dependency: pyroomacoustics. Install with:\n"
        "  pip install -r requirements_gcc_srp.txt"
    ) from exc

# 声速常数（20°C空气中的声速）
SPEED_OF_SOUND = 343.0
TOF_PSLR_THRESHOLD_DB = 6.0
DOA_CONFIDENCE_THRESHOLD = 1.1
TOF_FALSE_PEAK_ERROR_THRESHOLD_M = 0.5


def get_git_metadata() -> dict[str, str | bool]:
    """尽力读取仓库版本信息，供实验结果追溯。

    代码位于 ``code/acoustic_simulation/``，因此这里必须向上两级回到仓库
    根目录读取 Git 元数据，不能把实验链路目录或 ``code/`` 当成仓库根目录。
    """
    project_root = Path(__file__).resolve().parents[2]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        short_commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        dirty_check = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        return {
            "git_commit": commit,
            "git_commit_hash": commit,
            "git_commit_short": short_commit,
            "git_dirty": bool(dirty_check),
        }
    except Exception:
        return {
            "git_commit": "unknown",
            "git_commit_hash": "unknown",
            "git_commit_short": "unknown",
            "git_dirty": False,
        }


def make_run_metadata(args: argparse.Namespace) -> dict[str, object]:
    """Create run-level metadata shared by CSV rows and run_config.json."""
    git_meta = get_git_metadata()
    run_datetime = datetime.now(timezone.utc).isoformat()
    code_version = str(git_meta["git_commit_short"])
    if code_version == "unknown":
        code_version = "unknown"
    elif git_meta["git_dirty"]:
        code_version = f"{code_version}-dirty"
    return {
        "run_id": uuid4().hex,
        "run_datetime": run_datetime,
        "datetime": run_datetime,
        "code_version": code_version,
        "python_version": sys.version.replace("\n", " "),
        "command_line": " ".join(sys.argv),
        "argv": sys.argv,
        "args": vars(args),
        **git_meta,
    }


def protect_output_dir(args: argparse.Namespace) -> None:
    """Stop accidental overwrite of completed result directories."""
    out_dir = Path(args.out)
    results_path = out_dir / "results.csv"
    if results_path.exists() and not args.overwrite:
        raise SystemExit(
            f"输出目录已存在且包含 results.csv：{results_path}\n"
            "为避免新旧实验结果混淆，本次运行已终止。\n"
            "请更换 --out 目录名，或确认要覆盖时显式添加 --overwrite。"
        )
    if results_path.exists() and args.overwrite:
        results_path.unlink()
        print(f"[overwrite] removed existing {results_path}", flush=True)


@dataclass(frozen=True)
class SimulationConfig:
    """模拟配置参数的数据类。
    
    包含房间几何、麦克风阵列、信号处理和仿真参数。
    """
    room_dim: tuple[float, float, float]          # 房间尺寸 (长, 宽, 高) [米]
    source_pos: tuple[float, float, float]         # 声源位置 (x, y, z) [米]
    array_center: tuple[float, float, float]       # 麦克风阵列中心位置 (x, y, z) [米]
    array_geometry: str                            # 麦克风阵列类型: linear2/linear4/square4/cross5
    mic_spacing: float                             # 麦克风间距 [米]
    fs: int                                        # 采样率 [Hz]
    rt60: float                                    # 混响时间60dB衰减所需时间 [秒]
    snr_db: float                                  # 信噪比 [dB]
    duration: float                                # 信号持续时间 [秒]
    hybrid: bool                                   # 是否使用混合仿真（ISM+射线追踪）
    seed: int                                      # 随机数种子（确保可重复性）
    grid_res: float                                # SRP栅格分辨率 [米]
    grid_margin: float                             # 栅格边界 [米]
    source_signal: str                             # 源信号类型: chirp/noise/speechlike/ultrasonic_chirp
    f_low: float                                   # ultrasonic_chirp起始频率 [Hz]
    f_high: float                                  # ultrasonic_chirp终止频率 [Hz]
    module_layout: tuple[float, float]             # fusion4/four_ring9 legacy小尺度模组矩形布局尺寸 (Lx, Ly) [米]
    pair_mode: str                                 # GCC pair模式: intra_module/all/none
    listen_window: float                           # 主动超声接收窗口 [秒]
    tof_offset_s: float                            # TOF固定时间偏移校准 [秒]
    tof_offset_samples: float | None               # TOF固定时间偏移校准 [samples]
    auto_tof_offset: bool                          # 是否用仿真真实距离自动估计TOF offset
    lambda_doa: float                              # TOF+DOA fusion中DOA残差权重
    lambda_doa_list: tuple[float, ...] | None      # fusion4 lambda扫描列表
    tof_peak_mode: str                             # TOF峰选择模式: first/global/hybrid
    tof_search_margin_m: float                     # TOF搜索窗口相对参考距离的边距 [米]
    tof_first_peak_threshold: float                # first-arrival局部峰阈值，相对窗口全局峰
    doa_mode: str                                  # DOA观测模式: full/gated/mf_peak
    doa_window_ms: float                           # gated DOA窗口半宽 [ms]
    doa_window_mode: str                           # gated DOA窗口中心: selected_toa/first_peak/global_peak
    doa_steering_model: str                        # DOA steering模型: plane/spherical
    pslr_threshold: float                          # anchor质量门控PSLR阈值 [dB]
    doa_confidence_threshold: float                # anchor质量门控DOA置信度阈值
    doa_peak_ratio_threshold: float                # DOA质量门控峰值比阈值
    doa_peak_margin_threshold: float               # DOA质量门控峰值差阈值
    doa_entropy_threshold: float | None            # DOA质量门控response熵上限
    doa_residual_threshold: float                  # DOA质量门控残差上限
    doa_mf_residual_threshold_us: float            # mf_peak DOA相对时延残差阈值 [us]
    doa_top2_residual_ratio_threshold: float        # mf_peak top2残差比阈值
    doa_topk_std_threshold_deg: float               # mf_peak top-k角度标准差阈值 [deg]
    doa_min_mic_count: int                          # mf_peak有效麦克风数量下限
    range_residual_threshold: float                # anchor质量门控距离残差阈值 [米]
    gate_threshold: float                          # EKF观测门限 [米]
    algorithm_version: str                         # 实验算法版本标签
    main_method: str                               # tracking5主方法: range_only/range_bearing_validated/range_bearing_all/auto；raw_method 会记录实际落地分支
    noise_type: str                                # 噪声类型: clean/awgn/wind/fan/pump/impulse/mixed
    sir_db: float                                  # 干扰信号比 [dB]
    wind_cutoff: float                             # 风噪低通截止频率 [Hz]
    fan_f0: float                                  # 风机基频 [Hz]
    pump_f0: float                                 # 水泵基频 [Hz]
    impulse_rate: float                            # 脉冲噪声平均频率 [Hz]
    impulse_amp: float                             # 脉冲噪声幅度系数


def parse_float_list(text: str) -> list[float]:
    """解析逗号分隔的浮点数字符串为列表。
    
    Args:
        text: 逗号分隔的数字字符串，如 "0.1,0.2,0.3"
    
    Returns:
        浮点数列表
    """
    return [float(x.strip()) for x in text.split(",") if x.strip()]


def parse_int_list(text: str) -> list[int]:
    """解析逗号分隔的整数字符串为列表。"""
    return [int(x.strip()) for x in text.split(",") if x.strip()]


def parse_xyz(text: str) -> tuple[float, float, float]:
    """解析三维坐标字符串为元组。
    
    Args:
        text: 逗号分隔的三个浮点数字符串，如 "1.0,2.0,3.0"
    
    Returns:
        (x, y, z)坐标元组
    
    Raises:
        argparse.ArgumentTypeError: 如果不是三个数值
    """
    values = parse_float_list(text)
    if len(values) != 3:
        raise argparse.ArgumentTypeError("position must be x,y,z")
    return values[0], values[1], values[2]


def parse_xy(text: str) -> tuple[float, float]:
    """解析二维尺寸字符串为元组。"""
    values = parse_float_list(text)
    if len(values) != 2:
        raise argparse.ArgumentTypeError("size must be x,y")
    return values[0], values[1]


def make_four_ring9_modules(
    center: tuple[float, float, float],
    layout_size: tuple[float, float] = (0.5, 0.4),
    ring_diameter: float = 0.02,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """生成4个ring9模组组成的矩形阵列。"""
    cx, cy, cz = center
    lx, ly = layout_size
    offsets = np.array(
        [
            [-lx / 2.0, -ly / 2.0, 0.0],
            [lx / 2.0, -ly / 2.0, 0.0],
            [lx / 2.0, ly / 2.0, 0.0],
            [-lx / 2.0, ly / 2.0, 0.0],
        ],
        dtype=float,
    )
    module_centers = np.array([cx, cy, cz], dtype=float) + offsets
    mic_blocks = []
    mic_to_module = []
    for module_id, module_center in enumerate(module_centers):
        mic_blocks.append(make_array_geometry("ring9", tuple(module_center), ring_diameter))
        mic_to_module.extend([module_id] * 9)
    mic_positions = np.hstack(mic_blocks)
    transducer_positions = module_centers.copy()
    return module_centers, mic_positions, transducer_positions, np.array(mic_to_module, dtype=int)


def make_array_geometry(
    geometry: str,
    center: tuple[float, float, float],
    spacing: float,
    module_layout: tuple[float, float] = (0.5, 0.4),
) -> np.ndarray:
    """生成麦克风阵列的三维坐标。
    
    Args:
        geometry: 阵列配置 (linear2/linear4/square4/cross5/ring9/four_ring9)
        center: 阵列中心位置 (x, y, z)
        spacing: 麦克风间距 [米]；ring9/four_ring9模式下表示圆环直径 [米]
    
    Returns:
        形状为(3, n_mics)的numpy数组，其中每列是一个麦克风的(x, y, z)坐标
    
    Notes:
        - linear2: 水平线性阵列，2个麦克风
        - linear4: 水平线性阵列，4个麦克风
        - square4: 正方形阵列，4个麦克风
        - cross5: 十字形阵列，5个麦克风（中心+上下左右）
        - ring9: 9个麦克风均匀分布在直径为spacing的圆周上
        - four_ring9: 4个ring9模组组成矩形阵列
    """
    cx, cy, cz = center
    
    # 定义相对于阵列中心的麦克风位置偏移
    if geometry == "linear2":
        # 两个麦克风沿X轴排列
        offsets = [(-0.5, 0.0, 0.0), (0.5, 0.0, 0.0)]
    elif geometry == "linear4":
        # 四个麦克风沿X轴均匀排列
        offsets = [(-1.5, 0.0, 0.0), (-0.5, 0.0, 0.0), (0.5, 0.0, 0.0), (1.5, 0.0, 0.0)]
    elif geometry == "square4":
        # 四个麦克风组成正方形
        offsets = [(-0.5, -0.5, 0.0), (0.5, -0.5, 0.0), (-0.5, 0.5, 0.0), (0.5, 0.5, 0.0)]
    elif geometry == "cross5":
        # 五个麦克风组成十字形（中心+上下左右）
        offsets = [(0.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 1.0, 0.0)]
    elif geometry == "ring9":
        # 9个麦克风均匀分布在圆周上；spacing在此模式下表示圆环直径。
        radius = spacing / 2.0
        angles = 2.0 * np.pi * np.arange(9) / 9.0
        coords = np.vstack(
            (
                cx + radius * np.cos(angles),
                cy + radius * np.sin(angles),
                np.full(9, cz),
            )
        )
        return coords
    elif geometry == "four_ring9":
        return make_four_ring9_modules(center, module_layout, spacing)[1]
    else:
        raise ValueError(f"unsupported array geometry: {geometry}")

    # 根据间距缩放偏移，然后平移到阵列中心
    coords = np.array(offsets, dtype=float) * spacing + np.array([[cx, cy, cz]])
    return coords.T  # 转置为(3, n_mics)的形状


def make_source_signal(
    kind: str,
    fs: int,
    duration: float,
    seed: int,
    f_low: float | None = None,
    f_high: float | None = None,
) -> np.ndarray:
    """生成声源信号。
    
    Args:
        kind: 信号类型 (chirp/noise/speechlike/ultrasonic_chirp)
        fs: 采样率 [Hz]
        duration: 信号持续时间 [秒]
        seed: 随机数种子（对于随机信号）
        f_low: ultrasonic_chirp起始频率 [Hz]，默认23000
        f_high: ultrasonic_chirp终止频率 [Hz]，默认27000
    
    Returns:
        归一化的一维信号数组
    
    Notes:
        所有信号都应用汉宁窗来避免频谱泄漏，并归一化到[-1, 1]范围
    """
    # 计算样本数
    n = int(round(duration * fs))
    # 生成时间轴
    t = np.arange(n) / fs
    # 创建随机数生成器
    rng = np.random.default_rng(seed)

    if kind == "chirp":
        # 线性啁啾信号：从300Hz扫至6kHz（或fs*0.42，取小者）
        signal = chirp(t, f0=300, f1=min(6000, fs * 0.42), t1=duration, method="linear")
        signal *= np.hanning(n)  # 应用汉宁窗
    elif kind == "ultrasonic_chirp":
        # v2主动超声LFM chirp：默认覆盖25kHz附近的23-27kHz频段。
        f0 = 23000.0 if f_low is None else float(f_low)
        f1 = 27000.0 if f_high is None else float(f_high)
        if f0 <= 0 or f1 <= 0:
            raise ValueError("ultrasonic_chirp frequencies must be positive")
        if f0 >= f1:
            raise ValueError("ultrasonic_chirp requires f_low < f_high")
        if fs <= 2 * f1:
            raise ValueError(f"ultrasonic_chirp requires fs > 2*f_high ({2 * f1:g} Hz)")
        signal = chirp(t, f0=f0, f1=f1, t1=duration, method="linear")
        signal *= np.hanning(n)  # 应用汉宁窗
    elif kind == "noise":
        # 高斯白噪声
        signal = rng.standard_normal(n)
        signal *= np.hanning(n)  # 应用汉宁窗
    elif kind == "speechlike":
        # 模拟语音信号：多个正弦分量（模拟共振峰）调制包络
        # 180Hz, 420Hz, 920Hz是典型的元音共振峰频率
        carrier = (
            0.55 * np.sin(2 * np.pi * 180 * t)    # 第一共振峰
            + 0.30 * np.sin(2 * np.pi * 420 * t)   # 第二共振峰
            + 0.15 * np.sin(2 * np.pi * 920 * t)   # 第三共振峰
        )
        # 3.2Hz的低频包络调制（模拟音节速率）
        envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 3.2 * t)
        signal = carrier * envelope * np.hanning(n)
    else:
        raise ValueError(f"unsupported source signal: {kind}")

    # 归一化信号到[-1, 1]范围
    peak = np.max(np.abs(signal))
    return signal / peak if peak else signal


def build_room(cfg: SimulationConfig, mic_positions: np.ndarray, source_signal: np.ndarray) -> pra.ShoeBox:
    """构建房间模型并进行声学仿真。
    
    Args:
        cfg: 模拟配置对象
        mic_positions: 麦克风位置数组 (3, n_mics)
        source_signal: 声源信号数组
    
    Returns:
        包含模拟结果的pyroomacoustics ShoeBox对象
    
    Notes:
        使用Sabine公式根据RT60反算吸收系数。
        ISM（镜像源方法）计算早期反射；混合模式额外使用射线追踪。
    """
    # 设置random seed确保可重复性
    pra.random.seed(cfg.seed)
    source_pos = np.array(cfg.source_pos, dtype=float)
    sim_mic_positions = np.array(mic_positions, dtype=float)
    all_points = np.column_stack((sim_mic_positions, source_pos.reshape(3, 1)))
    min_corner = np.min(all_points, axis=1)
    shift = np.where(min_corner < 0.05, 0.05 - min_corner, 0.0)
    if np.any(shift):
        source_pos = source_pos + shift
        sim_mic_positions = sim_mic_positions + shift[:, None]
    max_corner = np.max(np.column_stack((sim_mic_positions, source_pos.reshape(3, 1))), axis=1)
    room_dim = tuple(np.maximum(np.array(cfg.room_dim, dtype=float) + shift, max_corner + 0.05))
    
    # 根据RT60和房间尺寸反算吸收系数和镜像源阶数
    absorption, max_order = pra.inverse_sabine(cfg.rt60, room_dim)
    
    # 混合仿真模式下限制镜像源阶数，加快计算
    if cfg.hybrid:
        max_order = min(max_order, 3)

    # 创建ShoeBox房间对象
    room = pra.ShoeBox(
        room_dim,
        fs=cfg.fs,
        materials=pra.Material(absorption),      # 设置吸收材料
        max_order=max_order,                       # 镜像源阶数
        ray_tracing=cfg.hybrid,                    # 启用射线追踪开关
        air_absorption=True,                       # 考虑空气吸收
    )
    
    # 对于混合模式，显式启用射线追踪
    if cfg.hybrid:
        room.set_ray_tracing()

    # 添加声源和信号
    room.add_source(source_pos, signal=source_signal)
    # 添加麦克风阵列
    room.add_microphone_array(sim_mic_positions)
    # 计算房间脉冲响应（RIR）
    room.compute_rir()
    # 执行仿真
    room.simulate()
    return room


def add_awgn(signals: np.ndarray, snr_db: float, seed: int) -> np.ndarray:
    """添加加性高斯白噪声（AWGN）到信号。
    
    Args:
        signals: 输入信号数组
        snr_db: 目标信噪比 [dB]
        seed: 随机数种子
    
    Returns:
        添加噪声后的信号数组
    
    Notes:
        SNR定义为：SNR_dB = 10 * log10(P_signal / P_noise)
        根据此关系计算所需的噪声功率。
    """
    rng = np.random.default_rng(seed)
    
    # 计算信号功率（均方值）
    power = float(np.mean(signals**2))
    
    # 如果信号功率无效，直接返回原信号
    if not np.isfinite(power) or power <= 0:
        return signals.copy()
    
    # 根据SNR公式反算噪声功率
    noise_power = power / (10 ** (snr_db / 10.0))
    
    # 生成并添加高斯白噪声
    return signals + rng.standard_normal(signals.shape) * math.sqrt(noise_power)


def scale_noise_to_level(signals: np.ndarray, noise: np.ndarray, level_db: float) -> np.ndarray:
    """按信号功率和目标dB比例缩放噪声。"""
    sig_power = float(np.mean(signals**2))
    noise_power = float(np.mean(noise**2))
    if sig_power <= 0 or noise_power <= 0:
        return noise
    target_noise_power = sig_power / (10 ** (level_db / 10.0))
    return noise * math.sqrt(target_noise_power / noise_power)


def add_wind_noise(signals: np.ndarray, fs: int, snr_db: float, cutoff: float, seed: int) -> np.ndarray:
    """叠加低频增强、缓慢时变和burst的wind noise。"""
    rng = np.random.default_rng(seed)
    raw = rng.standard_normal(signals.shape)
    cutoff = min(max(cutoff, 1.0), fs * 0.45)
    sos = butter(4, cutoff, btype="lowpass", fs=fs, output="sos")
    noise = sosfilt(sos, raw, axis=1)
    t = np.arange(signals.shape[1], dtype=float) / fs
    envelope = 0.65 + 0.35 * np.sin(2.0 * np.pi * 0.35 * t + rng.uniform(0.0, 2.0 * np.pi))
    envelope += 0.15 * sosfilt(butter(2, 1.0, btype="lowpass", fs=fs, output="sos"), rng.standard_normal((1, signals.shape[1])), axis=1)[0]
    envelope = np.clip(envelope, 0.1, None)
    noise *= envelope[None, :]
    if rng.random() < 0.35:
        width = max(1, int(0.08 * fs))
        start = int(rng.integers(0, max(1, signals.shape[1] - width)))
        burst = np.hanning(width)
        noise[:, start : start + width] += 1.5 * rng.standard_normal((signals.shape[0], width)) * burst[None, :]
    return signals + scale_noise_to_level(signals, noise, snr_db)


def generate_harmonic_noise(fs: int, n: int, f0: float, harmonics: int, seed: int, modulate: bool = False) -> np.ndarray:
    """生成风机/水泵类谐波噪声。"""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    noise = np.zeros(n, dtype=float)
    for h in range(1, harmonics + 1):
        phase = rng.uniform(0.0, 2.0 * np.pi)
        noise += (1.0 / h) * np.sin(2.0 * np.pi * f0 * h * t + phase)
    if modulate:
        noise *= 0.65 + 0.35 * np.sin(2.0 * np.pi * 1.0 * t + rng.uniform(0.0, 2.0 * np.pi))
    return noise


def add_harmonic_noise(signals: np.ndarray, fs: int, sir_db: float, f0: float, harmonics: int, seed: int, modulate: bool = False) -> np.ndarray:
    """向所有通道叠加谐波干扰和宽带floor。"""
    rng = np.random.default_rng(seed)
    base = generate_harmonic_noise(fs, signals.shape[1], f0, harmonics, seed, modulate=modulate)
    broadband = 0.25 * rng.standard_normal((signals.shape[0], signals.shape[1]))
    noise = np.vstack([np.roll(base, i * 3) for i in range(signals.shape[0])]) + broadband
    return signals + scale_noise_to_level(signals, noise, sir_db)


def add_impulse_noise(signals: np.ndarray, fs: int, sir_db: float, impulse_rate: float, impulse_amp: float, seed: int) -> np.ndarray:
    """叠加随机短脉冲噪声。"""
    rng = np.random.default_rng(seed)
    noise = np.zeros_like(signals)
    n_events = rng.poisson(max(0.0, impulse_rate) * signals.shape[1] / fs)
    width = max(1, int(0.0005 * fs))
    pulse = np.hanning(width) if width > 1 else np.ones(1)
    for _ in range(n_events):
        ch = int(rng.integers(0, signals.shape[0]))
        start = int(rng.integers(0, max(1, signals.shape[1] - width)))
        amp = impulse_amp * rng.choice([-1.0, 1.0]) * (0.5 + rng.random())
        noise[ch, start : start + width] += amp * pulse
    return signals + scale_noise_to_level(signals, noise, sir_db)


def apply_noise(signals: np.ndarray, cfg: SimulationConfig) -> np.ndarray:
    """统一噪声入口，保留AWGN并支持大棚噪声。"""
    if cfg.noise_type == "clean":
        return signals
    if cfg.noise_type == "awgn":
        return add_awgn(signals, cfg.snr_db, cfg.seed + 1)
    if cfg.noise_type == "wind":
        return add_wind_noise(signals, cfg.fs, cfg.snr_db, cfg.wind_cutoff, cfg.seed + 2)
    if cfg.noise_type == "fan":
        return add_harmonic_noise(signals, cfg.fs, cfg.snr_db, cfg.fan_f0, 4, cfg.seed + 3)
    if cfg.noise_type == "pump":
        return add_harmonic_noise(signals, cfg.fs, cfg.snr_db, cfg.pump_f0, 6, cfg.seed + 4, modulate=True)
    if cfg.noise_type == "impulse":
        return add_impulse_noise(signals, cfg.fs, cfg.sir_db, cfg.impulse_rate, cfg.impulse_amp, cfg.seed + 5)
    if cfg.noise_type == "mixed":
        noisy = add_wind_noise(signals, cfg.fs, cfg.sir_db, cfg.wind_cutoff, cfg.seed + 6)
        noisy = add_harmonic_noise(noisy, cfg.fs, cfg.sir_db, cfg.fan_f0, 4, cfg.seed + 7)
        return add_impulse_noise(noisy, cfg.fs, cfg.sir_db, cfg.impulse_rate, cfg.impulse_amp, cfg.seed + 8)
    raise ValueError(f"unsupported noise type: {cfg.noise_type}")


def gcc_phat(
    sig: np.ndarray,
    refsig: np.ndarray,
    fs: int,
    max_tau: float | None = None,
    interp: int = 8,
) -> tuple[float, np.ndarray, np.ndarray]:
    """计算广义互相关-相位变换（GCC-PHAT）时延。
    
    GCC-PHAT是一种鲁棒的时延估计方法，特别适用于有混响和噪声的环境。
    它通过对互功率谱进行相位加权来抑制噪声和混响的影响。
    
    Args:
        sig: 信号数组（例如第i个麦克风）
        refsig: 参考信号数组（例如第j个麦克风）
        fs: 采样率 [Hz]
        max_tau: 最大搜索时延 [秒]（用于限制搜索范围）
        interp: 插值因子（提高时延分辨率）
    
    Returns:
        (estimated_tdoa, lag_times, gcc_curve):
        - estimated_tdoa: 估计的到达时差 [秒]
        - lag_times: 对应的时间轴 [秒]
        - gcc_curve: GCC-PHAT曲线值
    
    Notes:
        算法步骤：
        1. 计算两个信号的FFT
        2. 计算互功率谱并进行相位加权（相位只）
        3. 反变换得到互相关函数
        4. 找到峰值位置对应的时延
    """
    # 计算FFT大小（2倍信号总长度的下一个2次幂）
    n = sig.shape[0] + refsig.shape[0]
    nfft = 1 << (n - 1).bit_length()  # 计算不小于n的最小2次幂
    
    # 计算信号的实FFT
    sig_fft = np.fft.rfft(sig, n=nfft)
    ref_fft = np.fft.rfft(refsig, n=nfft)
    
    # 计算互功率谱
    cross = sig_fft * np.conj(ref_fft)
    
    # 相位加权：保留相位信息，消除幅度信息（GCC-PHAT的核心）
    cross /= np.maximum(np.abs(cross), 1e-15)
    
    # 反FFT得到互相关函数，并进行超采样插值
    cc = np.fft.irfft(cross, n=interp * nfft)

    # 确定搜索范围
    max_shift = int(interp * nfft / 2)
    if max_tau is not None:
        # 如果指定了最大时延，限制搜索范围
        max_shift = min(max_shift, int(round(interp * fs * max_tau)))

    # 提取对称的互相关曲线（负延迟到正延迟）
    cc = np.concatenate((cc[-max_shift:], cc[: max_shift + 1]))
    # 生成对应的时间轴
    lags = np.arange(-max_shift, max_shift + 1) / float(interp * fs)
    
    # 找到互相关峰值所对应的时延
    tau = lags[int(np.argmax(np.abs(cc)))]
    
    return tau, lags, cc


def true_tdoa(mic_i: np.ndarray, mic_j: np.ndarray, source: np.ndarray, c: float = SPEED_OF_SOUND) -> float:
    """计算两个麦克风到声源的真实到达时差（TDOA）。
    
    Args:
        mic_i: 麦克风i的位置 (x, y, z)
        mic_j: 麦克风j的位置 (x, y, z)
        source: 声源位置 (x, y, z)
        c: 声速 [m/s]，默认为343.0
    
    Returns:
        TDOA值 [秒]。正值表示信号先到达mic_i。
    
    Notes:
        TDOA = (distance_to_mic_i - distance_to_mic_j) / c
        这是基于欧氏距离的计算（几何声学）
    """
    return (np.linalg.norm(source - mic_i) - np.linalg.norm(source - mic_j)) / c


def get_array_metadata(cfg: SimulationConfig) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
    """返回麦克风位置、模组中心和mic到模组的映射。"""
    if cfg.array_geometry == "four_ring9":
        module_centers, mic_positions, _transducers, mic_to_module = make_four_ring9_modules(
            cfg.array_center,
            cfg.module_layout,
            cfg.mic_spacing,
        )
        return mic_positions, module_centers, mic_to_module

    mic_positions = make_array_geometry(cfg.array_geometry, cfg.array_center, cfg.mic_spacing, cfg.module_layout)
    module_centers = np.array([cfg.array_center], dtype=float) if cfg.array_geometry == "ring9" else None
    mic_to_module = np.zeros(mic_positions.shape[1], dtype=int)
    return mic_positions, module_centers, mic_to_module


def make_pair_indices(n_mics: int, mic_to_module: np.ndarray | None = None, pair_mode: str = "auto") -> list[tuple[int, int]]:
    """按pair模式生成GCC麦克风对。"""
    if pair_mode == "none":
        return []
    if pair_mode == "auto":
        pair_mode = "intra_module" if mic_to_module is not None and len(np.unique(mic_to_module)) > 1 else "all"
    if pair_mode == "all" or mic_to_module is None:
        return list(combinations(range(n_mics), 2))
    if pair_mode != "intra_module":
        raise ValueError(f"unsupported pair mode: {pair_mode}")

    pairs: list[tuple[int, int]] = []
    for module_id in sorted(np.unique(mic_to_module)):
        indices = np.flatnonzero(mic_to_module == module_id)
        pairs.extend((int(i), int(j)) for i, j in combinations(indices, 2))
    return pairs


def effective_tof_offset_s(cfg: SimulationConfig) -> float:
    """按当前case实际采样率计算TOF offset；samples优先。"""
    if cfg.tof_offset_samples is not None:
        return float(cfg.tof_offset_samples) / cfg.fs
    return cfg.tof_offset_s


def parse_optional_float_tuple(text: str | None) -> tuple[float, ...] | None:
    """解析可选浮点列表；None或空字符串表示不启用扫描。"""
    if text is None or not text.strip():
        return None
    return tuple(parse_float_list(text))


def compute_gcc_pairs(
    signals: np.ndarray,
    mic_positions: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
    pair_indices: list[tuple[int, int]] | None = None,
) -> tuple[dict[tuple[int, int], dict[str, np.ndarray | float]], pd.DataFrame]:
    """计算所有麦克风对的GCC-PHAT时延估计。
    
    Args:
        signals: 多通道信号 (n_mics, n_samples)
        mic_positions: 麦克风位置 (3, n_mics)
        source_pos: 声源位置 (x, y, z)
        fs: 采样率 [Hz]
    
    Returns:
        (pair_data_dict, tdoa_dataframe):
        - pair_data_dict: 键为(i,j)的字典，值包含tau, lags, cc, true_tau
        - tdoa_dataframe: 包含所有对的TDOA估计和误差的DataFrame
    
    Notes:
        遍历所有可能的麦克风对（组合）进行GCC-PHAT计算。
        计算最大时延作为搜索范围限制。
    """
    # 存储每个麦克风对的GCC-PHAT结果
    pair_data: dict[tuple[int, int], dict[str, np.ndarray | float]] = {}
    rows = []  # 用于构建DataFrame的行列表
    if pair_indices is None:
        pair_indices = list(combinations(range(mic_positions.shape[1]), 2))
    
    # 第一步：确定最大可能的时延
    max_distance = 0.0
    for i, j in pair_indices:
        # 找到任意两个麦克风之间的最大距离
        max_distance = max(max_distance, float(np.linalg.norm(mic_positions[:, i] - mic_positions[:, j])))
    # 最大时延 = 最大距离 / 声速
    max_tau = max_distance / SPEED_OF_SOUND

    # 第二步：对每对麦克风计算GCC-PHAT
    for i, j in pair_indices:
        # 使用GCC-PHAT估计TDOA
        est_tau, lags, cc = gcc_phat(signals[i], signals[j], fs=fs, max_tau=max_tau)
        # 计算真实TDOA（基于几何）
        expected_tau = true_tdoa(mic_positions[:, i], mic_positions[:, j], source_pos)
        # 存储完整的GCC-PHAT结果
        pair_data[(i, j)] = {"tau": est_tau, "lags": lags, "cc": cc, "true_tau": expected_tau}
        # 添加到结果行列表
        rows.append(
            {
                "mic_i": i,
                "mic_j": j,
                "tdoa_true_s": expected_tau,           # 真实TDOA
                "tdoa_est_s": est_tau,                 # 估计TDOA
                "tdoa_abs_error_s": abs(est_tau - expected_tau),        # 绝对误差（秒）
                "tdoa_abs_error_samples": abs(est_tau - expected_tau) * fs,  # 绝对误差（样本）
            }
        )
    
    return pair_data, pd.DataFrame(rows)


def matched_filter_toa(rx: np.ndarray, tx: np.ndarray, fs: int) -> dict[str, np.ndarray | float | bool]:
    """使用matched filter估计接收信号中的主动chirp到达时间。"""
    corr = correlate(rx, tx, mode="full")
    lag_axis = np.arange(-len(tx) + 1, len(rx), dtype=float) / fs
    abs_corr = np.abs(corr)
    peak_index = int(np.argmax(abs_corr))
    toa_est_s = float(lag_axis[peak_index])
    peak = float(abs_corr[peak_index])

    guard = max(1, int(0.0005 * fs))
    side = abs_corr.copy()
    lo = max(0, peak_index - guard)
    hi = min(len(side), peak_index + guard + 1)
    side[lo:hi] = 0.0
    sidelobe = float(np.max(side)) if side.size else 0.0
    pslr = float(20.0 * np.log10((peak + 1e-12) / (sidelobe + 1e-12)))

    return {
        "toa_est_s": toa_est_s,
        "success": toa_est_s >= 0.0,
        "peak": peak,
        "pslr": pslr,
        "lag_axis": lag_axis,
        "correlation": corr,
        "peak_index": peak_index,
    }


def select_tof_peak(
    lag_axis: np.ndarray,
    abs_corr: np.ndarray,
    fs: int,
    reference_toa_s: float,
    search_margin_m: float,
    first_peak_threshold: float,
    peak_mode: str,
    c: float = SPEED_OF_SOUND,
) -> dict[str, float | str | bool | int]:
    """在合理TOA窗口内选择first/global/hybrid峰。"""
    margin_s = search_margin_m / c
    if np.isfinite(reference_toa_s):
        win_mask = (lag_axis >= max(0.0, reference_toa_s - margin_s)) & (lag_axis <= reference_toa_s + margin_s)
    else:
        win_mask = lag_axis >= 0.0
    if not np.any(win_mask):
        win_mask = lag_axis >= 0.0
    win_indices = np.flatnonzero(win_mask)
    if win_indices.size == 0:
        return {
            "first_toa_s": np.nan,
            "global_toa_s": np.nan,
            "selected_toa_raw_s": np.nan,
            "selected_peak_type": "none",
            "peak": np.nan,
            "pslr": np.nan,
            "selected_pslr": np.nan,
            "first_peak_ratio": np.nan,
            "peak_lag_samples": np.nan,
            "tof_success": False,
            "first_peak_confident": False,
        }

    win_corr = abs_corr[win_indices]
    global_local_idx = int(np.argmax(win_corr))
    global_index = int(win_indices[global_local_idx])
    global_peak = float(abs_corr[global_index])
    global_toa_s = float(lag_axis[global_index])
    guard = max(1, int(0.0005 * fs))
    global_side = win_corr.copy()
    glo = max(0, global_local_idx - guard)
    ghi = min(len(global_side), global_local_idx + guard + 1)
    global_side[glo:ghi] = 0.0
    global_sidelobe = float(np.max(global_side)) if global_side.size else 0.0
    global_pslr = float(20.0 * np.log10((global_peak + 1e-12) / (global_sidelobe + 1e-12)))

    threshold = max(0.0, min(1.0, first_peak_threshold)) * global_peak
    peak_candidates, props = find_peaks(win_corr, height=threshold)
    first_index = int(win_indices[int(peak_candidates[0])]) if peak_candidates.size else global_index
    first_peak = float(abs_corr[first_index])
    first_toa_s = float(lag_axis[first_index])
    first_confident = bool(peak_candidates.size and first_peak >= threshold and first_toa_s >= 0.0)

    if peak_mode == "global":
        selected_index = global_index
        selected_type = "global"
    elif peak_mode == "first":
        selected_index = first_index if first_confident else -1
        selected_type = "first" if first_confident else "none"
    else:
        selected_index = first_index if first_confident else -1
        selected_type = "first" if first_confident else "none"

    if selected_index < 0:
        selected_toa_s = np.nan
        selected_peak = np.nan
        selected_pslr = np.nan
        peak_lag_samples = np.nan
        success = False
    else:
        selected_toa_s = float(lag_axis[selected_index])
        selected_peak = float(abs_corr[selected_index])
        selected_local_idx = int(np.where(win_indices == selected_index)[0][0])
        early_hi = min(len(win_corr), selected_local_idx + guard + 1)
        side = win_corr[:early_hi].copy()
        lo = max(0, selected_local_idx - guard)
        hi = min(len(side), selected_local_idx + guard + 1)
        side[lo:hi] = 0.0
        sidelobe = float(np.max(side)) if np.any(side > 0.0) else 1e-12
        selected_pslr = float(20.0 * np.log10((selected_peak + 1e-12) / (sidelobe + 1e-12)))
        peak_lag_samples = selected_toa_s * fs
        success = bool(selected_toa_s >= 0.0)

    return {
        "first_toa_s": first_toa_s if first_confident else np.nan,
        "global_toa_s": global_toa_s,
        "selected_toa_raw_s": selected_toa_s,
        "selected_peak_type": selected_type,
        "peak": selected_peak,
        "pslr": global_pslr,
        "selected_pslr": selected_pslr if success else np.nan,
        "first_peak_ratio": float(first_peak / (global_peak + 1e-12)) if np.isfinite(first_peak) else np.nan,
        "peak_lag_samples": peak_lag_samples,
        "tof_success": success,
        "first_peak_confident": first_confident,
    }


def compute_tof_ranges(
    signals: np.ndarray,
    tx_signal: np.ndarray,
    mic_positions: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
    c: float = SPEED_OF_SOUND,
    tof_offset_s: float = 0.0,
    auto_tof_offset: bool = False,
) -> pd.DataFrame:
    """对每个麦克风估计主动chirp TOF测距结果。"""
    rows = []
    for mic_idx in range(signals.shape[0]):
        result = matched_filter_toa(signals[mic_idx], tx_signal, fs)
        toa_est_raw_s = float(result["toa_est_s"])
        range_true_m = float(np.linalg.norm(source_pos - mic_positions[:, mic_idx]))
        toa_true_s = range_true_m / c
        raw_toa_error_s = toa_est_raw_s - toa_true_s if bool(result["success"]) else np.nan
        rows.append(
            {
                "mic": mic_idx,
                "toa_est_raw_s": toa_est_raw_s,
                "toa_true_s": toa_true_s,
                "toa_error_raw_us": raw_toa_error_s * 1e6 if bool(result["success"]) else np.nan,
                "range_est_raw_m": c * toa_est_raw_s if bool(result["success"]) else np.nan,
                "range_true_m": range_true_m,
                "range_error_raw_m": c * raw_toa_error_s if bool(result["success"]) else np.nan,
                "peak": float(result["peak"]),
                "pslr": float(result["pslr"]),
                "tof_success": bool(result["success"]),
            }
        )
    df = pd.DataFrame(rows)
    if auto_tof_offset:
        valid_raw = df.loc[df["tof_success"], "toa_error_raw_us"].to_numpy(dtype=float) / 1e6
        tof_offset_s = float(np.nanmedian(valid_raw)) if valid_raw.size else 0.0

    df["tof_offset_s"] = tof_offset_s
    df["tof_offset_samples"] = tof_offset_s * fs
    df["toa_est_s"] = df["toa_est_raw_s"] - tof_offset_s
    df["toa_error_us"] = (df["toa_est_s"] - df["toa_true_s"]) * 1e6
    df.loc[~df["tof_success"], ["toa_est_s", "toa_error_us"]] = np.nan
    df["range_est_m"] = c * df["toa_est_s"]
    df.loc[~df["tof_success"], "range_est_m"] = np.nan
    df["range_error_m"] = df["range_est_m"] - df["range_true_m"]
    df["range_error_mean_raw_m"] = float(df["range_error_raw_m"].mean())
    df["range_error_mean_corrected_m"] = float(df["range_error_m"].mean())
    return df


def aggregate_module_tof(tof_df: pd.DataFrame, mic_to_module: np.ndarray) -> pd.DataFrame:
    """按模组聚合TOF测距。当前单ring9时所有麦属于module 0。"""
    df = tof_df.copy()
    df["module_id"] = mic_to_module
    rows = []
    for module_id, group in df.groupby("module_id"):
        valid = group[group["tof_success"]].copy()
        if valid.empty:
            rows.append({"module_id": int(module_id), "range_est_m": np.nan, "range_true_m": np.nan, "range_error_m": np.nan, "toa_error_us": np.nan, "pslr": np.nan})
            continue
        weights = np.maximum(valid["peak"].to_numpy(dtype=float), 1e-12)
        range_est = float(np.average(valid["range_est_m"], weights=weights))
        range_est_raw = float(np.average(valid["range_est_raw_m"], weights=weights))
        range_true = float(np.average(valid["range_true_m"], weights=weights))
        toa_error_us = float(np.average(valid["toa_error_us"], weights=weights))
        rows.append(
            {
                "module_id": int(module_id),
                "range_est_m": range_est,
                "range_est_raw_m": range_est_raw,
                "range_true_m": range_true,
                "range_error_m": range_est - range_true,
                "range_error_raw_m": range_est_raw - range_true,
                "toa_error_us": toa_error_us,
                "toa_error_raw_us": float(np.average(valid["toa_error_raw_us"], weights=weights)),
                "pslr": float(np.average(valid["pslr"], weights=weights)),
            }
        )
    return pd.DataFrame(rows)


def estimate_anchor_tof_observations(
    signals: np.ndarray,
    tx_signal: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    module_centers: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
    c: float = SPEED_OF_SOUND,
    tof_offset_s: float = 0.0,
    auto_tof_offset: bool = False,
    peak_mode: str = "hybrid",
    search_margin_m: float = 0.5,
    first_peak_threshold: float = 0.3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """按anchor提取TOF观测，保留first/global/selected峰诊断。"""
    rows = []
    corr_debug_rows = []
    for module_id, module_center in enumerate(module_centers):
        mic_idx = np.flatnonzero(mic_to_module == module_id)
        corr_parts = []
        lag_axis = None
        for idx in mic_idx:
            result = matched_filter_toa(signals[idx], tx_signal, fs)
            if lag_axis is None:
                lag_axis = result["lag_axis"]
            corr = result["correlation"]
            assert isinstance(corr, np.ndarray)
            corr_parts.append(np.abs(corr))
        if lag_axis is None or not corr_parts:
            continue
        assert isinstance(lag_axis, np.ndarray)
        mean_corr = np.mean(np.vstack(corr_parts), axis=0)
        true_range = float(np.linalg.norm(source_pos - np.asarray(module_center, dtype=float)))
        true_toa_s = true_range / c
        peak = select_tof_peak(
            lag_axis,
            mean_corr,
            fs,
            np.nan,
            search_margin_m,
            first_peak_threshold,
            peak_mode,
            c=c,
        )
        first_toa = float(peak["first_toa_s"])
        global_toa = float(peak["global_toa_s"])
        selected_toa_raw = float(peak["selected_toa_raw_s"])
        range_first = c * first_toa if np.isfinite(first_toa) else np.nan
        range_global = c * global_toa if np.isfinite(global_toa) else np.nan
        range_selected_raw = c * selected_toa_raw if np.isfinite(selected_toa_raw) else np.nan
        rows.append(
            {
                "module_id": int(module_id),
                "range_true_m": true_range,
                "toa_true_s": true_toa_s,
                "toa_est_raw_s": selected_toa_raw,
                "range_first_m": range_first,
                "range_global_m": range_global,
                "range_est_raw_m": range_selected_raw,
                "range_error_first_m": range_first - true_range if np.isfinite(range_first) else np.nan,
                "range_error_global_m": range_global - true_range if np.isfinite(range_global) else np.nan,
                "range_error_raw_m": range_selected_raw - true_range if np.isfinite(range_selected_raw) else np.nan,
                "selected_peak_type": str(peak["selected_peak_type"]),
                "peak": float(peak["peak"]) if np.isfinite(peak["peak"]) else np.nan,
                "pslr": float(peak["pslr"]) if np.isfinite(peak["pslr"]) else np.nan,
                "selected_pslr": float(peak["selected_pslr"]) if np.isfinite(peak["selected_pslr"]) else np.nan,
                "first_peak_ratio": float(peak["first_peak_ratio"]) if np.isfinite(peak["first_peak_ratio"]) else np.nan,
                "peak_lag_samples": float(peak["peak_lag_samples"]) if np.isfinite(peak["peak_lag_samples"]) else np.nan,
                "tof_success": bool(peak["tof_success"]),
                "first_peak_confident": bool(peak["first_peak_confident"]),
                "false_peak": bool(np.isfinite(range_selected_raw) and abs(range_selected_raw - true_range) > search_margin_m),
            }
        )
        corr_debug_rows.append({"module_id": int(module_id)})

    module_tof_df = pd.DataFrame(rows)
    if module_tof_df.empty:
        return module_tof_df.copy(), module_tof_df

    if auto_tof_offset:
        valid_raw = module_tof_df.loc[module_tof_df["tof_success"], "range_error_raw_m"].to_numpy(dtype=float) / c
        tof_offset_s = float(np.nanmedian(valid_raw)) if valid_raw.size else 0.0

    module_tof_df["tof_offset_s"] = tof_offset_s
    module_tof_df["tof_offset_samples"] = tof_offset_s * fs
    module_tof_df["toa_est_s"] = module_tof_df["toa_est_raw_s"] - tof_offset_s
    module_tof_df.loc[~module_tof_df["tof_success"], "toa_est_s"] = np.nan
    module_tof_df["range_est_m"] = c * module_tof_df["toa_est_s"]
    module_tof_df["range_error_m"] = module_tof_df["range_est_m"] - module_tof_df["range_true_m"]
    module_tof_df["toa_error_us"] = (module_tof_df["toa_est_s"] - module_tof_df["toa_true_s"]) * 1e6
    module_tof_df["toa_error_raw_us"] = (module_tof_df["toa_est_raw_s"] - module_tof_df["toa_true_s"]) * 1e6
    module_tof_df["range_error_mean_raw_m"] = float(module_tof_df["range_error_raw_m"].mean())
    module_tof_df["range_error_mean_corrected_m"] = float(module_tof_df["range_error_m"].mean())
    return module_tof_df.copy(), module_tof_df


def estimate_module_doa_all(
    signals: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    module_centers: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
    c: float = SPEED_OF_SOUND,
    module_tof_df: pd.DataFrame | None = None,
    tx_signal: np.ndarray | None = None,
    doa_mode: str = "gated",
    doa_window_ms: float = 0.3,
    doa_window_mode: str = "selected_toa",
    doa_steering_model: str = "spherical",
) -> pd.DataFrame:
    """对每个ring9模组独立估计DOA。"""
    rows = []
    for module_id, module_center in enumerate(module_centers):
        mic_idx = np.flatnonzero(mic_to_module == module_id)
        local_signals_full = signals[mic_idx]
        local_positions = mic_positions[:, mic_idx]
        tof_row = None
        if module_tof_df is not None:
            tof_match = module_tof_df.loc[module_tof_df["module_id"] == module_id]
            if not tof_match.empty:
                tof_row = tof_match.iloc[0]
        range_est = float(tof_row["range_est_m"]) if tof_row is not None and "range_est_m" in tof_row and np.isfinite(tof_row["range_est_m"]) else np.nan

        def gcc_response(input_signals: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
            pairs, _ = compute_gcc_pairs(input_signals, local_positions, source_pos, fs)
            if doa_steering_model == "spherical":
                return doa_range_conditioned_search(pairs, local_positions, module_center, range_est)
            return doa_grid_search(pairs, local_positions, module_center, c=c)

        def method_row(prefix: str, angle_grid: np.ndarray, response: np.ndarray, estimated: float, confidence: float) -> dict[str, float]:
            true_angle = true_azimuth_deg(source_pos, module_center)
            return {
                f"estimated_azimuth_{prefix}_deg": float(estimated) if np.isfinite(estimated) else np.nan,
                f"azimuth_error_{prefix}_deg": angular_error_deg(estimated, true_angle) if np.isfinite(estimated) else np.nan,
                f"doa_residual_{prefix}": response_residual(response),
                f"doa_confidence_{prefix}": float(confidence),
            }

        full_angle_grid, full_response, full_estimated, full_confidence = gcc_response(local_signals_full)
        full_metrics = method_row("full", full_angle_grid, full_response, full_estimated, full_confidence)

        gated_signals = local_signals_full
        center_toa = np.nan
        if tof_row is not None:
            if doa_window_mode == "first_peak" and "range_first_m" in tof_row and np.isfinite(tof_row["range_first_m"]):
                center_toa = float(tof_row["range_first_m"]) / c
            elif doa_window_mode == "global_peak" and "range_global_m" in tof_row and np.isfinite(tof_row["range_global_m"]):
                center_toa = float(tof_row["range_global_m"]) / c
            elif "toa_est_raw_s" in tof_row and np.isfinite(tof_row["toa_est_raw_s"]):
                center_toa = float(tof_row["toa_est_raw_s"])
        if np.isfinite(center_toa):
            half = int(round((doa_window_ms / 1e3) * fs))
            center_sample = int(round(center_toa * fs))
            start = max(0, center_sample - half)
            stop = min(local_signals_full.shape[1], center_sample + half + 1)
            if stop > start + 8:
                gated_signals = local_signals_full[:, start:stop]
        gated_angle_grid, gated_response, gated_estimated, gated_confidence = gcc_response(gated_signals)
        gated_metrics = method_row("gated", gated_angle_grid, gated_response, gated_estimated, gated_confidence)

        mf_angle_grid = np.arange(0.0, 360.0, 1.0)
        mf_response = np.zeros_like(mf_angle_grid)
        mf_estimated = np.nan
        mf_confidence = 0.0
        peak_times = np.full(local_signals_full.shape[0], np.nan, dtype=float)
        if tx_signal is not None and np.isfinite(center_toa):
            peak_times = extract_mf_peak_times(local_signals_full, tx_signal, fs, center_toa, doa_window_ms)
            mf_angle_grid, mf_response, mf_estimated, mf_confidence = doa_from_peak_times(
                peak_times,
                local_positions,
                np.asarray(module_center, dtype=float),
                range_est,
                doa_steering_model,
                c=c,
            )
        mf_metrics = method_row("mf_peak", mf_angle_grid, mf_response, mf_estimated, mf_confidence)
        mf_gate_diag = mf_peak_doa_diagnostics(mf_angle_grid, mf_response, peak_times)

        if doa_mode == "full":
            selected_method = "full"
            angle_grid, response, estimated, confidence = full_angle_grid, full_response, full_estimated, full_confidence
        elif doa_mode == "mf_peak":
            selected_method = "mf_peak"
            angle_grid, response, estimated, confidence = mf_angle_grid, mf_response, mf_estimated, mf_confidence
        else:
            selected_method = "gated"
            angle_grid, response, estimated, confidence = gated_angle_grid, gated_response, gated_estimated, gated_confidence
            gated_entropy = response_entropy(gated_response)
            if np.isfinite(mf_estimated) and (not np.isfinite(gated_entropy) or gated_entropy > 0.95):
                selected_method = "mf_peak_fallback"
                angle_grid, response, estimated, confidence = mf_angle_grid, mf_response, mf_estimated, mf_confidence

        peak_diag = doa_response_diagnostics(angle_grid, response)
        true_angle = true_azimuth_deg(source_pos, module_center)
        rows.append(
            {
                "module_id": module_id,
                "true_azimuth_deg": true_angle,
                "estimated_azimuth_deg": estimated,
                "azimuth_error_deg": angular_error_deg(estimated, true_angle),
                "doa_confidence": confidence,
                "estimated_azimuth_mf_peak_deg": mf_metrics["estimated_azimuth_mf_peak_deg"],
                "doa_mode": doa_mode,
                "doa_window_ms": doa_window_ms,
                "doa_steering_model": doa_steering_model,
                "doa_window_mode": doa_window_mode,
                "doa_selected_method": selected_method,
                "doa_response_entropy": response_entropy(response),
                **full_metrics,
                **gated_metrics,
                **mf_metrics,
                **peak_diag,
                **mf_gate_diag,
            }
        )
    return pd.DataFrame(rows)


def estimate_module_tof_all(
    signals: np.ndarray,
    tx_signal: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
    c: float = SPEED_OF_SOUND,
    tof_offset_s: float = 0.0,
    auto_tof_offset: bool = False,
    module_centers: np.ndarray | None = None,
    peak_mode: str = "hybrid",
    search_margin_m: float = 0.5,
    first_peak_threshold: float = 0.3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """估计逐麦TOF并聚合到模组级。"""
    if module_centers is not None:
        return estimate_anchor_tof_observations(
            signals,
            tx_signal,
            mic_positions,
            mic_to_module,
            module_centers,
            source_pos,
            fs,
            c=c,
            tof_offset_s=tof_offset_s,
            auto_tof_offset=auto_tof_offset,
            peak_mode=peak_mode,
            search_margin_m=search_margin_m,
            first_peak_threshold=first_peak_threshold,
        )
    tof_df = compute_tof_ranges(signals, tx_signal, mic_positions, source_pos, fs, c=c, tof_offset_s=tof_offset_s, auto_tof_offset=auto_tof_offset)
    module_tof_df = aggregate_module_tof(tof_df, mic_to_module)
    module_tof_df["tof_offset_s"] = float(tof_df["tof_offset_s"].iloc[0]) if not tof_df.empty else tof_offset_s
    module_tof_df["tof_offset_samples"] = module_tof_df["tof_offset_s"] * fs
    module_tof_df["range_error_mean_raw_m"] = float(tof_df["range_error_raw_m"].mean()) if not tof_df.empty else np.nan
    module_tof_df["range_error_mean_corrected_m"] = float(tof_df["range_error_m"].mean()) if not tof_df.empty else np.nan
    return tof_df, module_tof_df


def tof_only_fusion(module_centers: np.ndarray, ranges: np.ndarray) -> np.ndarray:
    """使用多模组距离做TOF-only二维定位。"""
    centers_xy = module_centers[:, :2]
    ranges = np.asarray(ranges, dtype=float)
    valid = np.isfinite(ranges)
    if np.count_nonzero(valid) < 3:
        return np.array([np.nan, np.nan])
    centers_xy = centers_xy[valid]
    ranges = ranges[valid]
    x0 = np.mean(centers_xy, axis=0)

    def residual(x: np.ndarray) -> np.ndarray:
        return np.linalg.norm(x[None, :] - centers_xy, axis=1) - ranges

    return least_squares(residual, x0=x0).x


def doa_only_fusion(module_centers: np.ndarray, azimuths_deg: np.ndarray) -> np.ndarray:
    """用多条DOA方向线的最小二乘交点做DOA-only二维定位。"""
    a = np.zeros((2, 2), dtype=float)
    b = np.zeros(2, dtype=float)
    for center, azimuth in zip(module_centers[:, :2], azimuths_deg):
        if not np.isfinite(azimuth):
            continue
        theta = np.deg2rad(float(azimuth))
        u = np.array([np.cos(theta), np.sin(theta)])
        normal_projector = np.eye(2) - np.outer(u, u)
        a += normal_projector
        b += normal_projector @ center
    try:
        return np.linalg.solve(a, b)
    except np.linalg.LinAlgError:
        return np.array([np.nan, np.nan])


def tof_doa_fusion(
    module_centers: np.ndarray,
    ranges: np.ndarray,
    azimuths_deg: np.ndarray,
    lambda_doa: float = 0.1,
) -> np.ndarray:
    """联合TOF距离残差和DOA方向线残差做二维定位。"""
    centers_xy = module_centers[:, :2]
    ranges = np.asarray(ranges, dtype=float)
    azimuths_deg = np.asarray(azimuths_deg, dtype=float)
    x0 = tof_only_fusion(module_centers, ranges)
    if not np.all(np.isfinite(x0)):
        x0 = doa_only_fusion(module_centers, azimuths_deg)
    if not np.all(np.isfinite(x0)):
        x0 = np.mean(centers_xy, axis=0)

    def residual(x: np.ndarray) -> np.ndarray:
        parts = []
        valid_ranges = np.isfinite(ranges)
        if np.any(valid_ranges):
            parts.extend((np.linalg.norm(x[None, :] - centers_xy[valid_ranges], axis=1) - ranges[valid_ranges]).tolist())
        for center, azimuth in zip(centers_xy, azimuths_deg):
            if not np.isfinite(azimuth):
                continue
            theta = np.deg2rad(float(azimuth))
            u = np.array([np.cos(theta), np.sin(theta)])
            rel = x - center
            cross_track = rel[0] * u[1] - rel[1] * u[0]
            parts.append(math.sqrt(lambda_doa) * cross_track)
        return np.array(parts, dtype=float)

    return least_squares(residual, x0=x0).x


def compute_fusion_metrics(
    module_centers: np.ndarray,
    module_tof_df: pd.DataFrame,
    module_doa_df: pd.DataFrame,
    source_pos: np.ndarray,
    lambda_doa: float = 0.1,
    tof_valid_mask: np.ndarray | None = None,
    doa_valid_mask: np.ndarray | None = None,
) -> pd.DataFrame:
    """计算TOF-only、DOA-only和TOF+DOA融合定位指标。

    主误差列为tof_only_error_m、doa_only_error_m、tof_doa_error_m。
    error_tof_m、error_doa_m、error_tof_doa_m、fusion_error_m仅为旧CSV兼容别名。
    """
    ranges = module_tof_df.sort_values("module_id")["range_est_m"].to_numpy(dtype=float)
    azimuths = module_doa_df.sort_values("module_id")["estimated_azimuth_deg"].to_numpy(dtype=float)
    if tof_valid_mask is not None:
        ranges = ranges.copy()
        ranges[~np.asarray(tof_valid_mask, dtype=bool)] = np.nan
    if doa_valid_mask is not None:
        azimuths = azimuths.copy()
        azimuths[~np.asarray(doa_valid_mask, dtype=bool)] = np.nan
    true_xy = source_pos[:2]
    tof_xy = tof_only_fusion(module_centers, ranges)
    doa_xy = doa_only_fusion(module_centers, azimuths)
    tof_doa_xy = tof_doa_fusion(module_centers, ranges, azimuths, lambda_doa=lambda_doa)
    tof_only_error = float(np.linalg.norm(tof_xy - true_xy)) if np.all(np.isfinite(tof_xy)) else np.nan
    doa_only_error = float(np.linalg.norm(doa_xy - true_xy)) if np.all(np.isfinite(doa_xy)) else np.nan
    tof_doa_error = float(np.linalg.norm(tof_doa_xy - true_xy)) if np.all(np.isfinite(tof_doa_xy)) else np.nan
    return pd.DataFrame(
        [
            {
                "x_true": float(true_xy[0]),
                "y_true": float(true_xy[1]),
                "lambda_doa": float(lambda_doa),
                "x_est_tof": float(tof_xy[0]),
                "y_est_tof": float(tof_xy[1]),
                "tof_only_error_m": tof_only_error,
                "x_est_doa": float(doa_xy[0]),
                "y_est_doa": float(doa_xy[1]),
                "doa_only_error_m": doa_only_error,
                "x_est_tof_doa": float(tof_doa_xy[0]),
                "y_est_tof_doa": float(tof_doa_xy[1]),
                "tof_doa_error_m": tof_doa_error,
                "error_tof_m": tof_only_error,
                "error_doa_m": doa_only_error,
                "error_tof_doa_m": tof_doa_error,
                "fusion_error_m": tof_doa_error,
            }
        ]
    )


def compute_tracking5_localization_metrics(
    module_centers: np.ndarray,
    module_tof_df: pd.DataFrame,
    module_doa_df: pd.DataFrame,
    source_pos: np.ndarray,
    lambda_doa: float,
    tof_valid_mask: np.ndarray,
    doa_valid_mask: np.ndarray,
    main_method: str = "range_only",
) -> pd.DataFrame:
    """Compute explicit tracking5 localization variants for ablation.

        这里把“请求的主方法”和“最终落地的方法”分开记录：
        - main_method: 用户请求的策略，例如 range_only / range_bearing_* / auto。
        - raw_method: 经过可用性判断后真正写入主结果的分支。
        - raw_error_m / main_error_m / selected_method_error_m: 当前主结果误差，三者保持一致，
            其中 tof_doa_error_m 仅保留为旧 CSV 兼容别名，不应在 range_only 场景下误读为 TOF+DOA 融合误差。
    """
    ranges_all = module_tof_df.sort_values("module_id")["range_est_m"].to_numpy(dtype=float)
    azimuths_all = module_doa_df.sort_values("module_id")["estimated_azimuth_deg"].to_numpy(dtype=float)
    tof_valid_mask = np.asarray(tof_valid_mask, dtype=bool)
    doa_valid_mask = np.asarray(doa_valid_mask, dtype=bool)

    ranges_valid = ranges_all.copy()
    ranges_valid[~tof_valid_mask] = np.nan
    azimuths_valid = azimuths_all.copy()
    azimuths_valid[~doa_valid_mask] = np.nan

    true_xy = np.asarray(source_pos[:2], dtype=float)
    range_only_xy = tof_only_fusion(module_centers, ranges_valid)
    if np.count_nonzero(np.isfinite(azimuths_valid)) >= 2:
        doa_only_xy = doa_only_fusion(module_centers, azimuths_valid)
    else:
        doa_only_xy = np.array([np.nan, np.nan], dtype=float)
    range_bearing_all_xy = tof_doa_fusion(module_centers, ranges_all, azimuths_all, lambda_doa=lambda_doa)
    range_bearing_validated_xy = tof_doa_fusion(module_centers, ranges_valid, azimuths_valid, lambda_doa=lambda_doa)

    def error_m(xy: np.ndarray) -> float:
        return float(np.linalg.norm(xy - true_xy)) if np.all(np.isfinite(xy)) else np.nan

    range_only_error = error_m(range_only_xy)
    doa_only_error = error_m(doa_only_xy)
    range_bearing_all_error = error_m(range_bearing_all_xy)
    range_bearing_validated_error = error_m(range_bearing_validated_xy)
    range_bearing_validated_available = bool(np.count_nonzero(doa_valid_mask) >= 2 and np.all(np.isfinite(range_bearing_validated_xy)))

    # main_method 表示“希望优先使用哪个分支”；raw_method 记录真实落地分支。
    # 当某个 bearing 分支不可用时，这里会自动回退到 range_only，因此主结果必须看 raw_method / raw_error_m。
    if main_method == "range_bearing_validated" and range_bearing_validated_available:
        raw_method = "range_bearing_validated"
        raw_xy = range_bearing_validated_xy
        raw_error = range_bearing_validated_error
    elif main_method == "range_bearing_all" and np.all(np.isfinite(range_bearing_all_xy)):
        raw_method = "range_bearing_all"
        raw_xy = range_bearing_all_xy
        raw_error = range_bearing_all_error
    elif main_method == "auto" and range_bearing_validated_available:
        raw_method = "range_bearing_validated"
        raw_xy = range_bearing_validated_xy
        raw_error = range_bearing_validated_error
    elif main_method == "auto" and np.all(np.isfinite(range_bearing_all_xy)) and not np.all(np.isfinite(range_only_xy)):
        raw_method = "range_bearing_all"
        raw_xy = range_bearing_all_xy
        raw_error = range_bearing_all_error
    elif np.all(np.isfinite(range_only_xy)):
        raw_method = "range_only"
        raw_xy = range_only_xy
        raw_error = range_only_error
    elif np.all(np.isfinite(range_bearing_all_xy)):
        raw_method = "range_bearing_all"
        raw_xy = range_bearing_all_xy
        raw_error = range_bearing_all_error
    else:
        raw_method = "range_only"
        raw_xy = np.array([np.nan, np.nan], dtype=float)
        raw_error = np.nan
    bearing_used_in_raw = raw_method in {"range_bearing_validated", "range_bearing_all"}
    # canonical alias: main_error_m / selected_method_error_m 是当前主结果的清晰命名；
    # tof_doa_error_m / fusion_error_m 仅作为历史字段保留，避免旧 CSV / 分析脚本断裂。
    main_error = raw_error

    return pd.DataFrame(
        [
            {
                "x_true": float(true_xy[0]),
                "y_true": float(true_xy[1]),
                "lambda_doa": float(lambda_doa),
                "x_est_range_only": float(range_only_xy[0]),
                "y_est_range_only": float(range_only_xy[1]),
                "range_only_error_m": range_only_error,
                "x_est_doa_only": float(doa_only_xy[0]),
                "y_est_doa_only": float(doa_only_xy[1]),
                "doa_only_error_m": doa_only_error,
                "x_est_range_bearing_all": float(range_bearing_all_xy[0]),
                "y_est_range_bearing_all": float(range_bearing_all_xy[1]),
                "range_bearing_all_error_m": range_bearing_all_error,
                "x_est_range_bearing_validated": float(range_bearing_validated_xy[0]),
                "y_est_range_bearing_validated": float(range_bearing_validated_xy[1]),
                "range_bearing_validated_error_m": range_bearing_validated_error,
                "main_method": main_method,
                "raw_method": raw_method,
                "main_estimator_name": main_method,
                "selected_method_name": raw_method,
                "bearing_used_in_raw": bearing_used_in_raw,
                "bearing_used_in_ekf": bearing_used_in_raw,
                "range_bearing_validated_available": range_bearing_validated_available,
                "x_est_raw": float(raw_xy[0]),
                "y_est_raw": float(raw_xy[1]),
                "raw_error_m": raw_error,
                "main_error_m": main_error,
                "selected_method_error_m": main_error,
                # Backward-compatible tracking aliases.
                "x_est_tof": float(range_only_xy[0]),
                "y_est_tof": float(range_only_xy[1]),
                "tof_only_error_m": range_only_error,
                "x_est_doa": float(doa_only_xy[0]),
                "y_est_doa": float(doa_only_xy[1]),
                "x_est_tof_doa": float(raw_xy[0]),
                "y_est_tof_doa": float(raw_xy[1]),
                "tof_doa_error_m": main_error,
                "error_tof_m": range_only_error,
                "error_doa_m": doa_only_error,
                "error_tof_doa_m": main_error,
                "fusion_error_m": main_error,
            }
        ]
    )


def compute_observation_diagnostics(module_tof_df: pd.DataFrame, module_doa_df: pd.DataFrame) -> dict[str, float | bool]:
    """基于已有TOF/DOA观测计算失败诊断指标，不过滤数据。"""
    tof_valid = module_tof_df["range_error_m"].replace([np.inf, -np.inf], np.nan).dropna()
    raw_valid = module_tof_df["range_error_raw_m"].replace([np.inf, -np.inf], np.nan).dropna() if "range_error_raw_m" in module_tof_df else pd.Series(dtype=float)
    pslr = module_tof_df["pslr"].replace([np.inf, -np.inf], np.nan).dropna() if "pslr" in module_tof_df else pd.Series(dtype=float)

    if {"estimated_azimuth_deg", "true_azimuth_deg"}.issubset(module_doa_df.columns):
        doa_error_values = [
            angular_error_deg(estimated, true)
            for estimated, true in zip(module_doa_df["estimated_azimuth_deg"], module_doa_df["true_azimuth_deg"])
            if np.isfinite(estimated) and np.isfinite(true)
        ]
        doa_error = pd.Series(doa_error_values, dtype=float)
    elif "azimuth_error_deg" in module_doa_df:
        doa_error = module_doa_df["azimuth_error_deg"].replace([np.inf, -np.inf], np.nan).dropna()
    else:
        doa_error = pd.Series(dtype=float)
    doa_conf = module_doa_df["doa_confidence"].replace([np.inf, -np.inf], np.nan).dropna() if "doa_confidence" in module_doa_df else pd.Series(dtype=float)

    tof_success_ratio = float(np.isfinite(module_tof_df["range_est_m"]).mean()) if "range_est_m" in module_tof_df else 0.0
    doa_success_mask = np.isfinite(module_doa_df["estimated_azimuth_deg"]) & np.isfinite(module_doa_df["doa_confidence"])
    if "doa_confidence" in module_doa_df:
        doa_success_mask = doa_success_mask & (module_doa_df["doa_confidence"] >= DOA_CONFIDENCE_THRESHOLD)
    doa_success_ratio = float(doa_success_mask.mean()) if len(module_doa_df) else 0.0

    pslr_min = float(pslr.min()) if not pslr.empty else np.nan
    max_abs_corrected_error = float(np.nanmax(np.abs(tof_valid.to_numpy()))) if not tof_valid.empty else np.nan
    false_peak_flag = bool(
        (np.isfinite(pslr_min) and pslr_min < TOF_PSLR_THRESHOLD_DB)
        or (np.isfinite(max_abs_corrected_error) and max_abs_corrected_error > TOF_FALSE_PEAK_ERROR_THRESHOLD_M)
    )

    return {
        "range_error_mean_raw_m": float(raw_valid.mean()) if not raw_valid.empty else np.nan,
        "range_error_mean_corrected_m": float(tof_valid.mean()) if not tof_valid.empty else np.nan,
        "range_bias_mean_m": float(tof_valid.mean()) if not tof_valid.empty else np.nan,
        "range_abs_error_mean_m": float(np.mean(np.abs(tof_valid.to_numpy(dtype=float)))) if not tof_valid.empty else np.nan,
        "range_rmse_m": float(np.sqrt(np.mean(np.square(tof_valid.to_numpy(dtype=float))))) if not tof_valid.empty else np.nan,
        "range_error_std_m": float(tof_valid.std(ddof=0)) if len(tof_valid) > 1 else 0.0,
        "pslr_mean": float(pslr.mean()) if not pslr.empty else np.nan,
        "pslr_min": pslr_min,
        "tof_success_ratio": tof_success_ratio,
        "false_peak_flag": false_peak_flag,
        "azimuth_error_mean_deg": float(doa_error.mean()) if not doa_error.empty else np.nan,
        "azimuth_error_max_deg": float(doa_error.max()) if not doa_error.empty else np.nan,
        "doa_confidence_mean": float(doa_conf.mean()) if not doa_conf.empty else np.nan,
        "doa_confidence_min": float(doa_conf.min()) if not doa_conf.empty else np.nan,
        "doa_success_ratio": doa_success_ratio,
    }


def compute_fusion_residuals(
    module_centers: np.ndarray,
    module_tof_df: pd.DataFrame,
    module_doa_df: pd.DataFrame,
    point_xy: np.ndarray,
    lambda_doa: float,
) -> dict[str, float | int]:
    """计算融合解对TOF/DOA观测的残差，用于诊断失败来源。"""
    centers_xy = module_centers[:, :2]
    ranges = module_tof_df.sort_values("module_id")["range_est_m"].to_numpy(dtype=float)
    azimuths = module_doa_df.sort_values("module_id")["estimated_azimuth_deg"].to_numpy(dtype=float)
    point_xy = np.asarray(point_xy, dtype=float)

    valid_tof = np.isfinite(ranges)
    tof_residuals = np.linalg.norm(point_xy[None, :] - centers_xy[valid_tof], axis=1) - ranges[valid_tof] if np.any(valid_tof) else np.array([])
    tof_residual = float(np.sqrt(np.mean(tof_residuals**2))) if tof_residuals.size else np.nan

    doa_parts = []
    for center, azimuth in zip(centers_xy, azimuths):
        if not np.isfinite(azimuth):
            continue
        theta = np.deg2rad(float(azimuth))
        u = np.array([np.cos(theta), np.sin(theta)])
        rel = point_xy - center
        doa_parts.append(rel[0] * u[1] - rel[1] * u[0])
    doa_residuals = np.array(doa_parts, dtype=float)
    doa_residual = float(np.sqrt(np.mean(doa_residuals**2))) if doa_residuals.size else np.nan

    combined = []
    if tof_residuals.size:
        combined.extend(tof_residuals.tolist())
    if doa_residuals.size:
        combined.extend((math.sqrt(lambda_doa) * doa_residuals).tolist())
    fusion_residual = float(np.sqrt(np.mean(np.square(combined)))) if combined else np.nan

    return {
        "tof_residual": tof_residual,
        "doa_residual": doa_residual,
        "fusion_residual": fusion_residual,
        "valid_module_count": int(np.count_nonzero(valid_tof)),
    }


def build_anchor_quality_table(
    module_centers: np.ndarray,
    module_tof_df: pd.DataFrame,
    module_doa_df: pd.DataFrame,
    point_xy: np.ndarray,
    fs: int,
    pslr_threshold: float,
    doa_confidence_threshold: float,
    doa_peak_ratio_threshold: float,
    doa_peak_margin_threshold: float,
    doa_entropy_threshold: float | None,
    doa_residual_threshold: float,
    doa_mf_residual_threshold_us: float,
    doa_top2_residual_ratio_threshold: float,
    doa_topk_std_threshold_deg: float,
    doa_min_mic_count: int,
    range_residual_threshold: float,
) -> pd.DataFrame:
    """生成逐anchor观测质量表，不删除原始观测。"""
    tof = module_tof_df.sort_values("module_id").reset_index(drop=True)
    doa = module_doa_df.sort_values("module_id").reset_index(drop=True)
    point_xy = np.asarray(point_xy, dtype=float)

    rows = []
    for idx, center in enumerate(module_centers[:, :2]):
        tof_reasons: list[str] = []
        doa_reasons: list[str] = []
        range_est = float(tof.loc[idx, "range_est_m"]) if idx < len(tof) and "range_est_m" in tof else np.nan
        range_est_raw = float(tof.loc[idx, "range_est_raw_m"]) if idx < len(tof) and "range_est_raw_m" in tof else np.nan
        range_first = float(tof.loc[idx, "range_first_m"]) if idx < len(tof) and "range_first_m" in tof else np.nan
        range_global = float(tof.loc[idx, "range_global_m"]) if idx < len(tof) and "range_global_m" in tof else np.nan
        range_true = float(tof.loc[idx, "range_true_m"]) if idx < len(tof) and "range_true_m" in tof else np.nan
        range_error = float(tof.loc[idx, "range_error_m"]) if idx < len(tof) and "range_error_m" in tof else np.nan
        range_error_first = float(tof.loc[idx, "range_error_first_m"]) if idx < len(tof) and "range_error_first_m" in tof else np.nan
        range_error_global = float(tof.loc[idx, "range_error_global_m"]) if idx < len(tof) and "range_error_global_m" in tof else np.nan
        range_error_raw = float(tof.loc[idx, "range_error_raw_m"]) if idx < len(tof) and "range_error_raw_m" in tof else np.nan
        toa_true_s = float(range_true / SPEED_OF_SOUND) if np.isfinite(range_true) else np.nan
        peak_time_s = float(range_est_raw / SPEED_OF_SOUND) if np.isfinite(range_est_raw) else np.nan
        pslr = float(tof.loc[idx, "pslr"]) if idx < len(tof) and "pslr" in tof else np.nan
        selected_pslr = float(tof.loc[idx, "selected_pslr"]) if idx < len(tof) and "selected_pslr" in tof else np.nan
        first_peak_ratio = float(tof.loc[idx, "first_peak_ratio"]) if idx < len(tof) and "first_peak_ratio" in tof else np.nan
        selected_peak_type = str(tof.loc[idx, "selected_peak_type"]) if idx < len(tof) and "selected_peak_type" in tof else "none"
        false_peak = bool(tof.loc[idx, "false_peak"]) if idx < len(tof) and "false_peak" in tof else False
        peak_lag_samples = float(tof.loc[idx, "peak_lag_samples"]) if idx < len(tof) and "peak_lag_samples" in tof else np.nan
        azimuth = float(doa.loc[idx, "estimated_azimuth_deg"]) if idx < len(doa) and "estimated_azimuth_deg" in doa else np.nan
        true_azimuth = float(doa.loc[idx, "true_azimuth_deg"]) if idx < len(doa) and "true_azimuth_deg" in doa else np.nan
        azimuth_error = angular_error_deg(azimuth, true_azimuth) if np.isfinite(azimuth) and np.isfinite(true_azimuth) else np.nan
        confidence = float(doa.loc[idx, "doa_confidence"]) if idx < len(doa) and "doa_confidence" in doa else np.nan
        doa_peak_ratio = float(doa.loc[idx, "doa_peak_ratio"]) if idx < len(doa) and "doa_peak_ratio" in doa else np.nan
        doa_peak_margin = float(doa.loc[idx, "doa_peak_margin"]) if idx < len(doa) and "doa_peak_margin" in doa else np.nan
        doa_second_peak = float(doa.loc[idx, "doa_second_peak_deg"]) if idx < len(doa) and "doa_second_peak_deg" in doa else np.nan
        azimuth_error_full = float(doa.loc[idx, "azimuth_error_full_deg"]) if idx < len(doa) and "azimuth_error_full_deg" in doa else np.nan
        azimuth_error_gated = float(doa.loc[idx, "azimuth_error_gated_deg"]) if idx < len(doa) and "azimuth_error_gated_deg" in doa else np.nan
        azimuth_error_mf_peak = float(doa.loc[idx, "azimuth_error_mf_peak_deg"]) if idx < len(doa) and "azimuth_error_mf_peak_deg" in doa else np.nan
        doa_residual_full = float(doa.loc[idx, "doa_residual_full"]) if idx < len(doa) and "doa_residual_full" in doa else np.nan
        doa_residual_gated = float(doa.loc[idx, "doa_residual_gated"]) if idx < len(doa) and "doa_residual_gated" in doa else np.nan
        doa_residual_mf_peak = float(doa.loc[idx, "doa_residual_mf_peak"]) if idx < len(doa) and "doa_residual_mf_peak" in doa else np.nan
        doa_entropy = float(doa.loc[idx, "doa_response_entropy"]) if idx < len(doa) and "doa_response_entropy" in doa else np.nan
        doa_mode_value = str(doa.loc[idx, "doa_mode"]) if idx < len(doa) and "doa_mode" in doa else ""
        doa_selected_method = str(doa.loc[idx, "doa_selected_method"]) if idx < len(doa) and "doa_selected_method" in doa else ""
        doa_steering_model = str(doa.loc[idx, "doa_steering_model"]) if idx < len(doa) and "doa_steering_model" in doa else ""
        doa_window_ms = float(doa.loc[idx, "doa_window_ms"]) if idx < len(doa) and "doa_window_ms" in doa else np.nan
        doa_valid_mf_peak = bool(doa.loc[idx, "doa_valid_mf_peak"]) if idx < len(doa) and "doa_valid_mf_peak" in doa else False
        doa_mf_peak_time_residual = float(doa.loc[idx, "doa_mf_peak_time_residual"]) if idx < len(doa) and "doa_mf_peak_time_residual" in doa else np.nan
        doa_spherical_residual = float(doa.loc[idx, "doa_spherical_residual"]) if idx < len(doa) and "doa_spherical_residual" in doa else np.nan
        doa_top2_residual_ratio = float(doa.loc[idx, "doa_top2_residual_ratio"]) if idx < len(doa) and "doa_top2_residual_ratio" in doa else np.nan
        doa_topk_azimuth_std_deg = float(doa.loc[idx, "doa_topk_azimuth_std_deg"]) if idx < len(doa) and "doa_topk_azimuth_std_deg" in doa else np.nan
        doa_available_mic_count = int(doa.loc[idx, "doa_available_mic_count"]) if idx < len(doa) and "doa_available_mic_count" in doa and np.isfinite(doa.loc[idx, "doa_available_mic_count"]) else 0

        if np.all(np.isfinite(point_xy)) and np.isfinite(range_est):
            range_residual = float(abs(np.linalg.norm(point_xy - center) - range_est))
        else:
            range_residual = np.nan

        if np.all(np.isfinite(point_xy)) and np.isfinite(azimuth):
            predicted_azimuth = float(np.degrees(np.arctan2(point_xy[1] - center[1], point_xy[0] - center[0])) % 360.0)
            doa_residual = angular_error_deg(predicted_azimuth, azimuth)
        else:
            doa_residual = np.nan

        if selected_peak_type not in {"first", "hybrid"}:
            tof_reasons.append("selected_peak_type")
        if not np.isfinite(selected_pslr) or selected_pslr < pslr_threshold:
            tof_reasons.append("selected_pslr")
        if np.isfinite(range_residual) and range_residual > range_residual_threshold:
            tof_reasons.append("range_residual")
        # false_peak/range_error are simulation-only diagnostics and must not gate real observations.

        selected_doa_residual = {
            "full": doa_residual_full,
            "gated": doa_residual_gated,
            "mf_peak": doa_residual_mf_peak,
            "mf_peak_fallback": doa_residual_mf_peak,
        }.get(doa_selected_method, doa_residual)
        if "mf_peak" in doa_selected_method:
            if not doa_valid_mf_peak:
                doa_reasons.append("mf_no_response")
            if doa_available_mic_count < doa_min_mic_count:
                doa_reasons.append("mf_available_mic_count")
            if not np.isfinite(doa_mf_peak_time_residual) or doa_mf_peak_time_residual * 1e6 > doa_mf_residual_threshold_us:
                doa_reasons.append("mf_peak_time_residual")
            if not np.isfinite(doa_top2_residual_ratio) or doa_top2_residual_ratio < doa_top2_residual_ratio_threshold:
                doa_reasons.append("mf_top2_residual_ratio")
            if not np.isfinite(doa_topk_azimuth_std_deg) or doa_topk_azimuth_std_deg > doa_topk_std_threshold_deg:
                doa_reasons.append("mf_topk_azimuth_std")
            if doa_entropy_threshold is not None and (not np.isfinite(doa_entropy) or doa_entropy > doa_entropy_threshold):
                doa_reasons.append("doa_entropy")
        else:
            if not np.isfinite(confidence) or confidence < doa_confidence_threshold:
                doa_reasons.append("doa_confidence")
            if not np.isfinite(doa_peak_ratio) or doa_peak_ratio < doa_peak_ratio_threshold:
                doa_reasons.append("doa_peak_ratio")
            if not np.isfinite(doa_peak_margin) or doa_peak_margin < doa_peak_margin_threshold:
                doa_reasons.append("doa_peak_margin")
            if doa_entropy_threshold is not None and (not np.isfinite(doa_entropy) or doa_entropy > doa_entropy_threshold):
                doa_reasons.append("doa_entropy")
            if not np.isfinite(selected_doa_residual) or selected_doa_residual > doa_residual_threshold:
                doa_reasons.append("doa_residual")

        tof_valid = not tof_reasons
        doa_valid = not doa_reasons
        bearing_weight_used = 1.0 if doa_valid else 0.0
        reasons = [f"tof:{reason}" for reason in tof_reasons] + [f"doa:{reason}" for reason in doa_reasons]

        pslr_score = np.clip((selected_pslr - pslr_threshold) / max(abs(pslr_threshold), 1e-6), 0.0, 1.0) if np.isfinite(selected_pslr) else 0.0
        doa_score = np.clip((confidence - doa_confidence_threshold) / max(abs(doa_confidence_threshold), 1e-6), 0.0, 1.0) if np.isfinite(confidence) else 0.0
        range_score = np.clip(1.0 - range_residual / max(range_residual_threshold, 1e-6), 0.0, 1.0) if np.isfinite(range_residual) else 1.0
        quality_score = float(np.mean([pslr_score, doa_score, range_score]))

        rows.append(
            {
                "anchor_id": idx,
                "true_range_m": range_true,
                "range_first_m": range_first,
                "range_global_m": range_global,
                "range_raw_m": range_est_raw,
                "range_corrected_m": range_est,
                "range_error_m": range_error,
                "range_error_first_m": range_error_first,
                "range_error_global_m": range_error_global,
                "range_error_raw_m": range_error_raw,
                "true_azimuth_deg": true_azimuth,
                "estimated_azimuth_deg": azimuth,
                "azimuth_error_deg": azimuth_error,
                "doa_peak_ratio": doa_peak_ratio,
                "doa_peak_margin": doa_peak_margin,
                "doa_second_peak_deg": doa_second_peak,
                "azimuth_error_full_deg": azimuth_error_full,
                "azimuth_error_gated_deg": azimuth_error_gated,
                "azimuth_error_mf_peak_deg": azimuth_error_mf_peak,
                "doa_residual_full": doa_residual_full,
                "doa_residual_gated": doa_residual_gated,
                "doa_residual_mf_peak": doa_residual_mf_peak,
                "doa_response_entropy": doa_entropy,
                "doa_mode": doa_mode_value,
                "doa_window_ms": doa_window_ms,
                "doa_steering_model": doa_steering_model,
                "doa_selected_method": doa_selected_method,
                "doa_window_mode": str(doa.loc[idx, "doa_window_mode"]) if idx < len(doa) and "doa_window_mode" in doa else "",
                "doa_valid_mf_peak": doa_valid_mf_peak,
                "doa_mf_peak_time_residual": doa_mf_peak_time_residual,
                "doa_spherical_residual": doa_spherical_residual,
                "doa_top2_residual_ratio": doa_top2_residual_ratio,
                "doa_topk_azimuth_std_deg": doa_topk_azimuth_std_deg,
                "doa_available_mic_count": doa_available_mic_count,
                "doa_gating_reason": "|".join(doa_reasons) if doa_reasons else "none",
                "bearing_weight_used": bearing_weight_used,
                "pslr": pslr,
                "selected_pslr": selected_pslr,
                "first_peak_ratio": first_peak_ratio,
                "doa_confidence": confidence,
                "anchor_quality_score": quality_score,
                "tof_valid": tof_valid,
                "doa_valid": doa_valid,
                "anchor_valid": tof_valid and doa_valid,
                "tof_rejected_reason": "|".join(tof_reasons) if tof_reasons else "none",
                "doa_rejected_reason": "|".join(doa_reasons) if doa_reasons else "none",
                "rejected_reason": "|".join(reasons) if reasons else "none",
                "selected_peak_type": selected_peak_type,
                "false_peak": false_peak,
                "peak_time_s": peak_time_s,
                "true_toa_s": toa_true_s,
                "peak_lag_samples": peak_lag_samples,
                "range_residual_m": range_residual,
                "doa_residual_deg": doa_residual,
            }
        )
    return pd.DataFrame(rows)


def compute_anchor_quality_diagnostics(
    module_centers: np.ndarray,
    module_tof_df: pd.DataFrame,
    module_doa_df: pd.DataFrame,
    point_xy: np.ndarray,
    fs: int,
    pslr_threshold: float,
    doa_confidence_threshold: float,
    doa_peak_ratio_threshold: float,
    doa_peak_margin_threshold: float,
    doa_entropy_threshold: float | None,
    doa_residual_threshold: float,
    doa_mf_residual_threshold_us: float,
    doa_top2_residual_ratio_threshold: float,
    doa_topk_std_threshold_deg: float,
    doa_min_mic_count: int,
    range_residual_threshold: float,
) -> dict[str, float | int | str]:
    """按anchor观测质量做诊断门控，不删除原始观测。"""
    quality = build_anchor_quality_table(
        module_centers,
        module_tof_df,
        module_doa_df,
        point_xy,
        fs,
        pslr_threshold,
        doa_confidence_threshold,
        doa_peak_ratio_threshold,
        doa_peak_margin_threshold,
        doa_entropy_threshold,
        doa_residual_threshold,
        doa_mf_residual_threshold_us,
        doa_top2_residual_ratio_threshold,
        doa_topk_std_threshold_deg,
        doa_min_mic_count,
        range_residual_threshold,
    )
    flags = ["1" if bool(value) else "0" for value in quality["anchor_valid"].tolist()]
    tof_flags = ["1" if bool(value) else "0" for value in quality["tof_valid"].tolist()]
    doa_flags = ["1" if bool(value) else "0" for value in quality["doa_valid"].tolist()]
    rejected = [
        f"A{int(row.anchor_id)}:{row.rejected_reason}"
        for row in quality.itertuples()
        if not bool(row.anchor_valid)
    ]
    valid_count = flags.count("1")
    valid_range_count = tof_flags.count("1")
    valid_doa_count = doa_flags.count("1")
    return {
        "anchor_valid_flags": ",".join(flags),
        "tof_valid_flags": ",".join(tof_flags),
        "doa_valid_flags": ",".join(doa_flags),
        "valid_range_anchor_count": int(valid_range_count),
        "valid_doa_anchor_count": int(valid_doa_count),
        "valid_both_anchor_count": int(valid_count),
        "valid_anchor_count": int(valid_count),
        "rejected_anchor_count": int(len(flags) - valid_count),
        "rejected_range_anchor_count": int(len(tof_flags) - valid_range_count),
        "rejected_doa_anchor_count": int(len(doa_flags) - valid_doa_count),
        "rejected_reason": ";".join(rejected) if rejected else "none",
        "range_residual_max_m": float(quality["range_residual_m"].max(skipna=True)) if not quality.empty else np.nan,
        "doa_residual_max_deg": float(quality["doa_residual_deg"].max(skipna=True)) if not quality.empty else np.nan,
        "doa_valid_mf_peak": int(quality["doa_valid_mf_peak"].sum()) if "doa_valid_mf_peak" in quality else 0,
        "doa_mf_peak_time_residual": float(quality["doa_mf_peak_time_residual"].mean(skipna=True)) if "doa_mf_peak_time_residual" in quality else np.nan,
        "doa_spherical_residual": float(quality["doa_spherical_residual"].mean(skipna=True)) if "doa_spherical_residual" in quality else np.nan,
        "doa_top2_residual_ratio": float(quality["doa_top2_residual_ratio"].mean(skipna=True)) if "doa_top2_residual_ratio" in quality else np.nan,
        "doa_topk_azimuth_std_deg": float(quality["doa_topk_azimuth_std_deg"].mean(skipna=True)) if "doa_topk_azimuth_std_deg" in quality else np.nan,
        "doa_available_mic_count": float(quality["doa_available_mic_count"].mean(skipna=True)) if "doa_available_mic_count" in quality else np.nan,
        "doa_gating_reason": ";".join(f"A{int(row.anchor_id)}:{row.doa_gating_reason}" for row in quality.itertuples()) if "doa_gating_reason" in quality else "",
        "bearing_weight_used": float(quality["bearing_weight_used"].mean(skipna=True)) if "bearing_weight_used" in quality else np.nan,
    }


def srp_phat_grid(
    pair_data: dict[tuple[int, int], dict[str, np.ndarray | float]],
    mic_positions: np.ndarray,
    room_dim: tuple[float, float, float],
    source_z: float,
    grid_res: float,
    grid_margin: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """基于GCC-PHAT结果进行SRP-PHAT(Steered Response Power)空间栅格搜索。
    
    SRP-PHAT是一种音源定位算法，通过在空间中扫描所有可能的位置，
    计算该位置处的"导向响应功率"，找到最大值来估计声源位置。
    
    Args:
        pair_data: 每个麦克风对的GCC-PHAT数据
        mic_positions: 麦克风位置 (3, n_mics)
        room_dim: 房间尺寸 (L, W, H)
        source_z: 声源Z坐标（固定）[米]
        grid_res: 栅格分辨率 [米]
        grid_margin: 房间边界的搜索边距 [米]
    
    Returns:
        (xs, ys, scores, estimate_position):
        - xs: X坐标栅格
        - ys: Y坐标栅格
        - scores: 空间评分热力图 (len(ys), len(xs))
        - estimate_position: 最优位置 (x, y, z)
    
    Notes:
        SRP通过对所有麦克风对的GCC-PHAT曲线在各候选位置的预期TDOA处进行插值求和。
        高的评分表示该位置很可能是声源位置。
    """
    # 创建搜索栅格
    xs = np.arange(grid_margin, room_dim[0] - grid_margin + 1e-9, grid_res)
    ys = np.arange(grid_margin, room_dim[1] - grid_margin + 1e-9, grid_res)
    # 初始化评分热力图
    scores = np.zeros((len(ys), len(xs)), dtype=float)

    # 遍历栅格中的每个候选位置
    for yi, y in enumerate(ys):
        for xi, x in enumerate(xs):
            # 候选声源位置
            point = np.array([x, y, source_z])
            score = 0.0
            
            # 对每个麦克风对的GCC-PHAT曲线进行求和
            for (i, j), data in pair_data.items():
                # 计算该候选位置处的预期TDOA
                expected = true_tdoa(mic_positions[:, i], mic_positions[:, j], point)
                # 获取该麦克风对的GCC-PHAT数据
                lags = data["lags"]
                cc = data["cc"]
                assert isinstance(lags, np.ndarray)
                assert isinstance(cc, np.ndarray)
                # 在GCC-PHAT曲线上插值查找预期TDOA处的值
                # 这体现了"导向响应"的概念：如果该位置是真实声源，
                # 则预期TDOA应该与GCC-PHAT峰值一致
                score += float(np.interp(expected, lags, np.abs(cc), left=0.0, right=0.0))
            
            scores[yi, xi] = score

    # 找到最高评分的栅格点
    best_y, best_x = np.unravel_index(int(np.argmax(scores)), scores.shape)
    # 构造估计的声源位置
    estimate = np.array([xs[best_x], ys[best_y], source_z])
    
    return xs, ys, scores, estimate


def angular_error_deg(estimated: float, true: float) -> float:
    """计算0-360度角度的最小绝对误差。"""
    return float(abs((estimated - true + 180.0) % 360.0 - 180.0))


def true_azimuth_deg(source_pos: np.ndarray, array_center: tuple[float, float, float] | np.ndarray) -> float:
    """计算声源相对阵列中心的水平真实方位角。"""
    center = np.array(array_center, dtype=float)
    delta = np.array(source_pos, dtype=float) - center
    return float(np.degrees(np.arctan2(delta[1], delta[0])) % 360.0)


def doa_grid_search(
    pair_data: dict[tuple[int, int], dict[str, np.ndarray | float]],
    mic_positions: np.ndarray,
    array_center: tuple[float, float, float] | np.ndarray,
    angle_res_deg: float = 1.0,
    c: float = SPEED_OF_SOUND,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """对单个ring9阵列进行水平远场DOA角度扫描。"""
    _ = np.array(array_center, dtype=float)
    angle_grid = np.arange(0.0, 360.0, angle_res_deg)
    response = np.zeros_like(angle_grid, dtype=float)

    for ai, angle_deg in enumerate(angle_grid):
        theta = np.deg2rad(angle_deg)
        u = np.array([np.cos(theta), np.sin(theta), 0.0])
        score = 0.0
        for (i, j), data in pair_data.items():
            lags = data["lags"]
            cc = data["cc"]
            assert isinstance(lags, np.ndarray)
            assert isinstance(cc, np.ndarray)
            expected = -float(np.dot(mic_positions[:, i] - mic_positions[:, j], u)) / c
            score += float(np.interp(expected, lags, np.abs(cc), left=0.0, right=0.0))
        response[ai] = score

    best_idx = int(np.argmax(response))
    estimated_azimuth = float(angle_grid[best_idx])
    baseline = float(np.mean(response)) if response.size else 0.0
    doa_confidence = float(response[best_idx] / baseline) if baseline > 0 else 0.0
    return angle_grid, response, estimated_azimuth, doa_confidence


def doa_range_conditioned_search(
    pair_data: dict[tuple[int, int], dict[str, np.ndarray | float]],
    mic_positions: np.ndarray,
    array_center: tuple[float, float, float] | np.ndarray,
    range_est_m: float,
    angle_res_deg: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """在已估计range的圆周上做near-field azimuth扫描。"""
    center = np.asarray(array_center, dtype=float)
    angle_grid = np.arange(0.0, 360.0, angle_res_deg)
    response = np.zeros_like(angle_grid, dtype=float)
    if not np.isfinite(range_est_m) or range_est_m <= 0:
        return doa_grid_search(pair_data, mic_positions, array_center, angle_res_deg=angle_res_deg)

    for ai, angle_deg in enumerate(angle_grid):
        theta = np.deg2rad(angle_deg)
        point = center + np.array([range_est_m * np.cos(theta), range_est_m * np.sin(theta), 0.0])
        score = 0.0
        for (i, j), data in pair_data.items():
            lags = data["lags"]
            cc = data["cc"]
            assert isinstance(lags, np.ndarray)
            assert isinstance(cc, np.ndarray)
            expected = true_tdoa(mic_positions[:, i], mic_positions[:, j], point)
            score += float(np.interp(expected, lags, np.abs(cc), left=0.0, right=0.0))
        response[ai] = score

    best_idx = int(np.argmax(response))
    estimated_azimuth = float(angle_grid[best_idx])
    baseline = float(np.mean(response)) if response.size else 0.0
    doa_confidence = float(response[best_idx] / baseline) if baseline > 0 else 0.0
    return angle_grid, response, estimated_azimuth, doa_confidence


def response_entropy(response: np.ndarray) -> float:
    """归一化response熵，越高说明多峰/不尖锐。"""
    values = np.asarray(response, dtype=float)
    values = values - np.nanmin(values) if values.size else values
    total = float(np.nansum(values))
    if values.size == 0 or total <= 0:
        return np.nan
    p = values / total
    return float(-np.nansum(p * np.log(p + 1e-12)) / np.log(len(p)))


def response_residual(response: np.ndarray) -> float:
    """把response尖锐程度转成诊断残差，越小越好。"""
    diag = doa_response_diagnostics(np.arange(len(response), dtype=float), response)
    ratio = float(diag["doa_peak_ratio"]) if np.isfinite(diag["doa_peak_ratio"]) else 1.0
    return float(1.0 / max(ratio, 1e-6))


def doa_response_diagnostics(angle_grid: np.ndarray, response: np.ndarray) -> dict[str, float]:
    """提取DOA response的一阶/二阶峰诊断。"""
    if response.size == 0:
        return {"doa_peak_ratio": np.nan, "doa_peak_margin": np.nan, "doa_second_peak_deg": np.nan}
    best_idx = int(np.argmax(response))
    best = float(response[best_idx])
    masked = response.copy()
    guard = 5
    for offset in range(-guard, guard + 1):
        masked[(best_idx + offset) % len(masked)] = -np.inf
    second_idx = int(np.argmax(masked))
    second = float(masked[second_idx]) if np.isfinite(masked[second_idx]) else np.nan
    return {
        "doa_peak_ratio": float(best / (second + 1e-12)) if np.isfinite(second) else np.nan,
        "doa_peak_margin": float(best - second) if np.isfinite(second) else np.nan,
        "doa_second_peak_deg": float(angle_grid[second_idx]) if np.isfinite(second) else np.nan,
    }


def circular_std_deg(angles_deg: np.ndarray) -> float:
    """Circular standard deviation in degrees."""
    angles = np.asarray(angles_deg, dtype=float)
    angles = angles[np.isfinite(angles)]
    if angles.size == 0:
        return np.nan
    radians = np.deg2rad(angles)
    resultant = np.abs(np.mean(np.exp(1j * radians)))
    if resultant <= 0:
        return 180.0
    return float(np.rad2deg(np.sqrt(max(0.0, -2.0 * np.log(resultant)))))


def mf_peak_doa_diagnostics(angle_grid: np.ndarray, response: np.ndarray, peak_times_s: np.ndarray) -> dict[str, float | int | bool | str]:
    """Truth-free diagnostics for matched-filter peak-time DOA."""
    available = int(np.count_nonzero(np.isfinite(peak_times_s)))
    if response.size == 0 or not np.any(np.isfinite(response)) or np.nanmax(response) <= 0:
        return {
            "doa_valid_mf_peak": False,
            "doa_mf_peak_time_residual": np.nan,
            "doa_spherical_residual": np.nan,
            "doa_top2_residual_ratio": np.nan,
            "doa_topk_azimuth_std_deg": np.nan,
            "doa_available_mic_count": available,
            "doa_gating_reason": "no_response",
            "bearing_weight_used": 0.0,
        }
    best_idx = int(np.nanargmax(response))
    best_response = float(response[best_idx])
    best_residual_s = 1.0 / max(best_response, 1e-12)
    masked = response.copy()
    guard = 5
    for offset in range(-guard, guard + 1):
        masked[(best_idx + offset) % len(masked)] = -np.inf
    second = float(np.nanmax(masked)) if np.any(np.isfinite(masked)) else np.nan
    top2_ratio = float(best_response / (second + 1e-12)) if np.isfinite(second) and second > 0 else np.nan
    k = min(10, len(response))
    top_indices = np.argsort(response)[-k:]
    topk_std = circular_std_deg(angle_grid[top_indices])
    return {
        "doa_valid_mf_peak": True,
        "doa_mf_peak_time_residual": best_residual_s,
        "doa_spherical_residual": best_residual_s,
        "doa_top2_residual_ratio": top2_ratio,
        "doa_topk_azimuth_std_deg": topk_std,
        "doa_available_mic_count": available,
        "doa_gating_reason": "none",
        "bearing_weight_used": 1.0,
    }


def extract_mf_peak_times(
    local_signals: np.ndarray,
    tx_signal: np.ndarray,
    fs: int,
    center_toa_s: float,
    window_ms: float,
    threshold_ratio: float = 0.3,
) -> np.ndarray:
    """对anchor内每路mic在TOA附近提取matched-filter first peak time。"""
    times = []
    half_window_s = max(window_ms, 0.01) / 1e3
    for signal in local_signals:
        result = matched_filter_toa(signal, tx_signal, fs)
        lag_axis = result["lag_axis"]
        corr = result["correlation"]
        assert isinstance(lag_axis, np.ndarray)
        assert isinstance(corr, np.ndarray)
        abs_corr = np.abs(corr)
        mask = (lag_axis >= max(0.0, center_toa_s - half_window_s)) & (lag_axis <= center_toa_s + half_window_s)
        indices = np.flatnonzero(mask)
        if indices.size == 0:
            times.append(np.nan)
            continue
        win_corr = abs_corr[indices]
        threshold = threshold_ratio * float(np.max(win_corr))
        peaks, _ = find_peaks(win_corr, height=threshold)
        selected_idx = int(indices[int(peaks[0])]) if peaks.size else int(indices[int(np.argmax(win_corr))])
        times.append(float(lag_axis[selected_idx]))
    return np.asarray(times, dtype=float)


def doa_from_peak_times(
    peak_times_s: np.ndarray,
    local_positions: np.ndarray,
    module_center: np.ndarray,
    range_est_m: float,
    steering_model: str,
    c: float = SPEED_OF_SOUND,
    angle_res_deg: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """用9路matched-filter peak time相对时延做DOA扫描。"""
    angle_grid = np.arange(0.0, 360.0, angle_res_deg)
    valid = np.isfinite(peak_times_s)
    if np.count_nonzero(valid) < 3:
        return angle_grid, np.zeros_like(angle_grid), np.nan, 0.0
    obs = peak_times_s - np.nanmean(peak_times_s)
    response = np.zeros_like(angle_grid, dtype=float)
    center = np.asarray(module_center, dtype=float)
    for ai, angle_deg in enumerate(angle_grid):
        theta = np.deg2rad(angle_deg)
        if steering_model == "spherical" and np.isfinite(range_est_m) and range_est_m > 0:
            point = center + np.array([range_est_m * np.cos(theta), range_est_m * np.sin(theta), 0.0])
            pred = np.linalg.norm(local_positions.T - point[None, :], axis=1) / c
        else:
            u = np.array([np.cos(theta), np.sin(theta), 0.0])
            pred = -((local_positions.T - center[None, :]) @ u) / c
        pred = pred - np.nanmean(pred)
        residual = obs[valid] - pred[valid]
        rms = float(np.sqrt(np.mean(residual**2)))
        response[ai] = 1.0 / (rms + 1e-9)
    best_idx = int(np.argmax(response))
    estimated = float(angle_grid[best_idx])
    baseline = float(np.mean(response)) if response.size else 0.0
    confidence = float(response[best_idx] / baseline) if baseline > 0 else 0.0
    return angle_grid, response, estimated, confidence


def doa_sanity_test() -> bool:
    """检查方位角定义：+x/+y/-x/-y应对应0/90/180/270度。"""
    anchor = np.array([0.0, 0.0, 0.0])
    cases = [
        (np.array([1.0, 0.0, 0.0]), 0.0),
        (np.array([0.0, 1.0, 0.0]), 90.0),
        (np.array([-1.0, 0.0, 0.0]), 180.0),
        (np.array([0.0, -1.0, 0.0]), 270.0),
    ]
    return all(angular_error_deg(true_azimuth_deg(pos, anchor), expected) < 1e-9 for pos, expected in cases)


def plot_room_layout(
    out_path: Path,
    room_dim: tuple[float, float, float],
    source: np.ndarray,
    estimate: np.ndarray,
    mic_positions: np.ndarray,
    module_centers: np.ndarray | None = None,
) -> None:
    """绘制房间俯视布局图。
    
    显示：麦克风位置、真实声源位置、估计位置、房间边界
    """
    fig, ax = plt.subplots(figsize=(7, 5))
    # 绘制房间边界（矩形）
    ax.add_patch(plt.Rectangle((0, 0), room_dim[0], room_dim[1], fill=False, lw=2, color="black"))
    # 绘制麦克风阵列
    ax.scatter(mic_positions[0], mic_positions[1], c="#1f77b4", s=60, label="microphones")
    if module_centers is not None:
        ax.scatter(module_centers[:, 0], module_centers[:, 1], marker="s", c="#ff7f0e", s=75, label="module centers")
        for idx, (x, y) in enumerate(module_centers[:, :2]):
            ax.text(x + 0.05, y - 0.08, f"P{idx}", fontsize=9, color="#8c4b00")
    # 添加麦克风标签
    for idx, (x, y) in enumerate(zip(mic_positions[0], mic_positions[1])):
        ax.text(x + 0.04, y + 0.04, f"M{idx}", fontsize=9)
    # 绘制真实声源（红色五角星）
    ax.scatter(source[0], source[1], marker="*", c="#d62728", s=180, label="true source")
    # 绘制估计位置（绿色X标记）
    ax.scatter(estimate[0], estimate[1], marker="x", c="#2ca02c", s=120, label="SRP estimate")
    # 连接真实位置和估计位置，显示误差
    ax.plot([source[0], estimate[0]], [source[1], estimate[1]], "--", color="gray", lw=1)
    # 设置X和Y轴边界、标签和比例
    ax.set_xlim(0, room_dim[0])
    ax.set_ylim(0, room_dim[1])
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("Room layout")
    ax.legend(loc="best")
    fig.tight_layout()
    # 保存为图片文件
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_fusion_layout(out_path: Path, room_dim: tuple[float, float, float], module_centers: np.ndarray, source: np.ndarray, fusion_df: pd.DataFrame) -> None:
    """绘制4模组TOF/DOA融合定位结果。"""
    row = fusion_df.iloc[0]
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.add_patch(plt.Rectangle((0, 0), room_dim[0], room_dim[1], fill=False, lw=2, color="black"))
    ax.scatter(module_centers[:, 0], module_centers[:, 1], marker="s", c="#1f77b4", s=80, label="modules")
    ax.scatter(source[0], source[1], marker="*", c="#d62728", s=180, label="true source")
    ax.scatter(row["x_est_tof"], row["y_est_tof"], marker="o", c="#2ca02c", s=80, label="TOF-only")
    ax.scatter(row["x_est_doa"], row["y_est_doa"], marker="^", c="#9467bd", s=85, label="DOA-only")
    ax.scatter(row["x_est_tof_doa"], row["y_est_tof_doa"], marker="x", c="#111111", s=110, label="TOF+DOA")
    ax.set_xlim(0, room_dim[0])
    ax.set_ylim(0, room_dim[1])
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("Four-module fusion layout")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def anchor_bbox(module_centers: np.ndarray) -> dict[str, float]:
    """计算anchor中心点bounding box。"""
    return {
        "anchor_x_min": float(np.min(module_centers[:, 0])),
        "anchor_x_max": float(np.max(module_centers[:, 0])),
        "anchor_y_min": float(np.min(module_centers[:, 1])),
        "anchor_y_max": float(np.max(module_centers[:, 1])),
    }


def anchor_geometry_diagnostics(module_centers: np.ndarray, target_xy: np.ndarray | tuple[float, float]) -> dict[str, float | bool]:
    """计算target相对anchor bounding box的几何关系。"""
    bbox = anchor_bbox(module_centers)
    x, y = float(target_xy[0]), float(target_xy[1])
    inside = bbox["anchor_x_min"] <= x <= bbox["anchor_x_max"] and bbox["anchor_y_min"] <= y <= bbox["anchor_y_max"]
    return {**bbox, "target_inside_anchor_box": bool(inside)}


def plot_anchor_target_layout(
    out_path: Path,
    module_centers: np.ndarray,
    target_points: np.ndarray,
    room_dim: tuple[float, float, float] | None = None,
) -> None:
    """绘制anchor矩形和target点分布。"""
    bbox = anchor_bbox(module_centers)
    fig, ax = plt.subplots(figsize=(7, 5.5))
    if room_dim is not None:
        ax.add_patch(plt.Rectangle((0, 0), room_dim[0], room_dim[1], fill=False, lw=1.5, color="black", label="room"))
    rect = plt.Rectangle(
        (bbox["anchor_x_min"], bbox["anchor_y_min"]),
        bbox["anchor_x_max"] - bbox["anchor_x_min"],
        bbox["anchor_y_max"] - bbox["anchor_y_min"],
        fill=False,
        lw=2.0,
        ls="--",
        color="#ff7f0e",
        label="anchor box",
    )
    ax.add_patch(rect)
    ax.scatter(module_centers[:, 0], module_centers[:, 1], marker="s", s=95, c="#1f77b4", label="anchors")
    for idx, (x, y) in enumerate(module_centers[:, :2]):
        ax.text(x + 0.04, y + 0.04, f"A{idx}", fontsize=9)
    if target_points.size:
        ax.scatter(target_points[:, 0], target_points[:, 1], marker="*", s=80, c="#d62728", label="targets")
        if target_points.shape[0] > 1:
            ax.plot(target_points[:, 0], target_points[:, 1], color="#d62728", alpha=0.55, lw=1.0)
    pad = 0.5
    all_xy = module_centers[:, :2] if not target_points.size else np.vstack([module_centers[:, :2], target_points[:, :2]])
    ax.set_xlim(float(np.min(all_xy[:, 0]) - pad), float(np.max(all_xy[:, 0]) + pad))
    ax.set_ylim(float(np.min(all_xy[:, 1]) - pad), float(np.max(all_xy[:, 1]) + pad))
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("Anchor-target layout")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_waveforms(out_path: Path, signals: np.ndarray, fs: int) -> None:
    """绘制多通道信号波形图。
    
    显示每个麦克风接收到的波形，不同频率风的信号垂直偏移显示，便于比较。
    """
    # 计算时间轴
    t = np.arange(signals.shape[1]) / fs
    fig, ax = plt.subplots(figsize=(9, 4.8))
    # 计算不同通道为例算的偏移量（为了便于显示）
    offset = 1.2 * np.max(np.abs(signals)) if np.max(np.abs(signals)) > 0 else 1.0
    # 遍历每个麦克风通道，各自绘制一条曲线
    for m in range(signals.shape[0]):
        ax.plot(t, signals[m] + m * offset, lw=0.8, label=f"M{m}")
    # 设置轴标签
    ax.set_xlabel("time [s]")
    ax.set_ylabel("amplitude + offset")
    ax.set_title("Multichannel microphone signals")
    ax.legend(ncol=min(signals.shape[0], 4), fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_gcc_curves(out_path: Path, pair_data: dict[tuple[int, int], dict[str, np.ndarray | float]]) -> None:
    """绘制所有麦克风对的GCC-PHAT曲线。
    
    每个GCC-PHAT曲线中，软线表示估计的TDOA，质线表示真实的TDOA。
    """
    # 计算垂直每列数量
    n_pairs = len(pair_data)
    ncols = min(3, n_pairs)
    nrows = int(math.ceil(n_pairs / ncols))
    # 创建子查询
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 3.0 * nrows), squeeze=False)
    # 默认关闭all子查
    for ax in axes.ravel():
        ax.axis("off")
    # 遍历每个麦克风对
    for ax, ((i, j), data) in zip(axes.ravel(), pair_data.items()):
        # 打开当前ax
        ax.axis("on")
        # 提取GCC-PHAT数据
        lags = data["lags"]
        cc = data["cc"]
        tau = float(data["tau"])
        true_tau = float(data["true_tau"])
        assert isinstance(lags, np.ndarray)
        assert isinstance(cc, np.ndarray)
        # 绘制GCC-PHAT曲线（水平轴转换为ms）
        ax.plot(lags * 1e3, cc, lw=1.0)
        # 标记估计TDOA（红色、实线）
        ax.axvline(tau * 1e3, color="#d62728", ls="-", lw=1.2, label="estimated")
        # 标记真实TDOA（绿色、虚线）
        ax.axvline(true_tau * 1e3, color="#2ca02c", ls="--", lw=1.2, label="true")
        # 设置下一个ax
        ax.set_title(f"M{i}-M{j}")
        ax.set_xlabel("TDOA [ms]")
        ax.set_ylabel("GCC-PHAT")
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_matched_filter_example(out_path: Path, rx: np.ndarray, tx: np.ndarray, fs: int, mic_idx: int = 0) -> None:
    """保存单通道matched filter相关峰示例图。"""
    result = matched_filter_toa(rx, tx, fs)
    lag_axis = result["lag_axis"]
    corr = result["correlation"]
    assert isinstance(lag_axis, np.ndarray)
    assert isinstance(corr, np.ndarray)
    toa_est_s = float(result["toa_est_s"])

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(lag_axis * 1e3, np.abs(corr), lw=1.0)
    if bool(result["success"]):
        ax.axvline(toa_est_s * 1e3, color="#d62728", lw=1.4, label="estimated TOA")
    ax.set_xlabel("lag [ms]")
    ax.set_ylabel("|correlation|")
    ax.set_title(f"Matched filter TOA example M{mic_idx}")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_srp_heatmap(
    out_path: Path,
    xs: np.ndarray,
    ys: np.ndarray,
    scores: np.ndarray,
    source: np.ndarray,
    estimate: np.ndarray,
    mic_positions: np.ndarray,
) -> None:
    """绘制SRP-PHAT空间评分热力图。
    
    每个像素的亮度表示该位置的SRP评分。
    原点表示真实声源，交叉表示估计声源。
    """
    fig, ax = plt.subplots(figsize=(7, 5.5))
    # 显示评分热力图（使用viridis配色方案）
    im = ax.imshow(scores, origin="lower", extent=[xs[0], xs[-1], ys[0], ys[-1]], aspect="auto", cmap="viridis")
    # 绘制麦克风位置（白色点）
    ax.scatter(mic_positions[0], mic_positions[1], c="white", edgecolor="black", s=55, label="microphones")
    # 绘制真实声源（红色五角星）
    ax.scatter(source[0], source[1], marker="*", c="#ff4444", edgecolor="white", s=190, label="true source")
    # 绘制估计位置（白色X）
    ax.scatter(estimate[0], estimate[1], marker="x", c="white", s=130, label="SRP estimate")
    # 设置轴标签和下一个
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("SRP-PHAT spatial score")
    # 添加颜色条以反映评分值
    fig.colorbar(im, ax=ax, label="score")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_doa_response(
    out_path: Path,
    angle_grid: np.ndarray,
    response: np.ndarray,
    true_angle: float,
    estimated_angle: float,
) -> None:
    """绘制ring9 DOA角度响应曲线。"""
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(angle_grid, response, lw=1.4)
    ax.axvline(true_angle, color="#2ca02c", ls="--", lw=1.4, label="true azimuth")
    ax.axvline(estimated_angle, color="#d62728", ls="-", lw=1.4, label="estimated azimuth")
    ax.set_xlim(0, 360)
    ax.set_xlabel("azimuth [deg]")
    ax.set_ylabel("GCC response score")
    ax.set_title("Ring9 DOA response")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_sweep_heatmap(out_path: Path, df: pd.DataFrame) -> None:
    """绘制参数扫描结果的热力图。
    
    X轴是SNR、Y轴是RT60、像素值表示定位误差[米]。
    """
    # 整理数据，以RT60为行、SNR为列、错误为值
    value_col = "srp_spatial_search_error_m" if "srp_spatial_search_error_m" in df.columns else "srp_error_m"
    pivot = df.pivot(index="rt60", columns="snr_db", values=value_col).sort_index(ascending=True)
    fig, ax = plt.subplots(figsize=(7, 4.8))
    # 绘制热力图（使用magma配色方案，亮表示大错误）
    im = ax.imshow(pivot.values, origin="lower", aspect="auto", cmap="magma")
    # 设置X轴（SNR）
    ax.set_xticks(np.arange(len(pivot.columns)))
    ax.set_xticklabels([f"{x:g}" for x in pivot.columns])
    # 设置Y轴（RT60）
    ax.set_yticks(np.arange(len(pivot.index)))
    ax.set_yticklabels([f"{x:g}" for x in pivot.index])
    # 设置轴标签
    ax.set_xlabel("SNR [dB]")
    ax.set_ylabel("RT60 [s]")
    ax.set_title("Single-module SRP-PHAT spatial-search error")
    fig.colorbar(im, ax=ax, label="error [m]")
    # 在每个像素中转换数值（帮助阅读）
    for yi in range(pivot.shape[0]):
        for xi in range(pivot.shape[1]):
            ax.text(xi, yi, f"{pivot.values[yi, xi]:.2f}", ha="center", va="center", color="white", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def run_single(cfg: SimulationConfig, out_dir: Path, make_plots: bool = True) -> dict[str, float | str | bool]:
    """执行单次房间仿真和声源定位。
    
    完整流程：
    1. 生成麦克风阵列和源信号
    2. 执行房间声学仿真
    3. 添加噪声
    4. 计算所有麦克风对的GCC-PHAT
    5. 进行SRP-PHAT栅格搜索定位
    6. 生成可视化和统计数据
    
    Args:
        cfg: 模拟配置
        out_dir: 输出目录
        make_plots: 是否生成可视化图表
    
    Returns:
        包含定位结果的字典
    """
    # 创建输出目录
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # 准备声源和阵列
    source = np.array(cfg.source_pos, dtype=float)
    mic_positions, module_centers, mic_to_module = get_array_metadata(cfg)
    
    # 生成源信号
    source_sig = make_source_signal(cfg.source_signal, cfg.fs, cfg.duration, cfg.seed, cfg.f_low, cfg.f_high)
    
    # 执行房间声学仿真
    room = build_room(cfg, mic_positions, source_sig)
    
    # 提取有效信号段（含初期反射但避免过长的尾部）
    stop = min(room.mic_array.signals.shape[1], len(source_sig) + int(0.35 * cfg.fs))
    
    # 添加噪声到仿真信号
    signals = apply_noise(room.mic_array.signals[:, :stop], cfg)

    # 计算所有麦克风对的GCC-PHAT时延
    pair_indices = make_pair_indices(mic_positions.shape[1], mic_to_module, cfg.pair_mode)
    pair_data, tdoa_df = compute_gcc_pairs(signals, mic_positions, source, cfg.fs, pair_indices=pair_indices)
    
    # 进行SRP-PHAT栅格搜索
    xs, ys, scores, estimate = srp_phat_grid(pair_data, mic_positions, cfg.room_dim, cfg.source_pos[2], cfg.grid_res, cfg.grid_margin)
    
    # 计算定位误差（欧氏距离）
    srp_error = float(np.linalg.norm(estimate - source))

    doa_result = None
    if cfg.array_geometry == "ring9":
        angle_grid, doa_response, estimated_azimuth, doa_confidence = doa_grid_search(pair_data, mic_positions, cfg.array_center)
        true_azimuth = true_azimuth_deg(source, cfg.array_center)
        azimuth_error = angular_error_deg(estimated_azimuth, true_azimuth)
        doa_result = {
            "angle_grid": angle_grid,
            "response": doa_response,
            "true_azimuth_deg": true_azimuth,
            "estimated_azimuth_deg": estimated_azimuth,
            "azimuth_error_deg": azimuth_error,
            "doa_confidence": doa_confidence,
        }

    tof_df = None
    module_tof_df = None
    if cfg.source_signal == "ultrasonic_chirp":
        tof_df, module_tof_df = estimate_module_tof_all(
            signals,
            source_sig,
            mic_positions,
            mic_to_module,
            source,
            cfg.fs,
            tof_offset_s=effective_tof_offset_s(cfg),
            auto_tof_offset=cfg.auto_tof_offset,
        )
        tof_out_df = tof_df.copy()
        tof_out_df["module_id"] = mic_to_module
        tof_out_df["array_geometry"] = cfg.array_geometry
        tof_out_df["f_low"] = cfg.f_low
        tof_out_df["f_high"] = cfg.f_high
        tof_out_df["noise_type"] = cfg.noise_type
        tof_out_df["sir_db"] = cfg.sir_db
        tof_out_df.to_csv(out_dir / "tof_metrics.csv", index=False)
        module_tof_df["noise_type"] = cfg.noise_type
        module_tof_df["sir_db"] = cfg.sir_db
        module_tof_df.to_csv(out_dir / "module_tof_metrics.csv", index=False)

    module_doa_df = None
    fusion_df = None
    if cfg.array_geometry == "four_ring9" and module_centers is not None:
        module_doa_df = estimate_module_doa_all(
            signals,
            mic_positions,
            mic_to_module,
            module_centers,
            source,
            cfg.fs,
            module_tof_df=module_tof_df,
            tx_signal=source_sig,
            doa_mode=cfg.doa_mode,
            doa_window_ms=cfg.doa_window_ms,
            doa_window_mode=cfg.doa_window_mode,
            doa_steering_model=cfg.doa_steering_model,
        )
        module_doa_df["noise_type"] = cfg.noise_type
        module_doa_df.to_csv(out_dir / "module_doa_metrics.csv", index=False)
        if module_tof_df is not None:
            fusion_df = compute_fusion_metrics(module_centers, module_tof_df, module_doa_df, source)
            fusion_df["noise_type"] = cfg.noise_type
            fusion_df["sir_db"] = cfg.sir_db
            fusion_df.to_csv(out_dir / "fusion_metrics.csv", index=False)

    # 将定位结果和仿真参数添加到DataFrame
    tdoa_df["srp_est_x"] = estimate[0]
    tdoa_df["srp_est_y"] = estimate[1]
    tdoa_df["srp_est_z"] = estimate[2]
    tdoa_df["srp_error_m"] = srp_error
    tdoa_df["srp_spatial_search_error_m"] = srp_error
    tdoa_df["rt60"] = cfg.rt60
    tdoa_df["snr_db"] = cfg.snr_db
    tdoa_df["array_geometry"] = cfg.array_geometry
    tdoa_df["mic_spacing_m"] = cfg.mic_spacing
    tdoa_df["pair_mode"] = cfg.pair_mode
    tdoa_df["noise_type"] = cfg.noise_type
    tdoa_df["sir_db"] = cfg.sir_db
    if doa_result is not None:
        tdoa_df["true_azimuth_deg"] = doa_result["true_azimuth_deg"]
        tdoa_df["estimated_azimuth_deg"] = doa_result["estimated_azimuth_deg"]
        tdoa_df["azimuth_error_deg"] = doa_result["azimuth_error_deg"]
        tdoa_df["doa_confidence"] = doa_result["doa_confidence"]
    
    # 保存详细指标到CSV
    tdoa_df.to_csv(out_dir / "metrics_single.csv", index=False)

    # 生成可视化图表
    if make_plots:
        # 房间布局（俯视图）：显示麦克风、声源和定位结果
        plot_room_layout(out_dir / "01_room_layout.png", cfg.room_dim, source, estimate, mic_positions, module_centers)
        # 多通道波形：显示各麦克风的接收信号
        plot_waveforms(out_dir / "02_multichannel_waveform.png", signals, cfg.fs)
        # GCC-PHAT曲线：显示每对麦克风的时延估计结果
        plot_gcc_curves(out_dir / "03_gcc_phat_curves.png", pair_data)
        # SRP-PHAT热力图：显示空间评分分布
        plot_srp_heatmap(out_dir / "04_srp_phat_heatmap.png", xs, ys, scores, source, estimate, mic_positions)
        if doa_result is not None:
            plot_doa_response(
                out_dir / "05_doa_response.png",
                doa_result["angle_grid"],
                doa_result["response"],
                float(doa_result["true_azimuth_deg"]),
                float(doa_result["estimated_azimuth_deg"]),
            )
        if tof_df is not None:
            plot_matched_filter_example(out_dir / "06_matched_filter_example.png", signals[0], source_sig, cfg.fs, mic_idx=0)
        if fusion_df is not None and module_centers is not None:
            plot_fusion_layout(out_dir / "fusion_layout.png", cfg.room_dim, module_centers, source, fusion_df)

    # 返回单次仿真的摘要结果
    summary = {
        "rt60": cfg.rt60,
        "snr_db": cfg.snr_db,
        "srp_est_x": float(estimate[0]),
        "srp_est_y": float(estimate[1]),
        "srp_est_z": float(estimate[2]),
        "srp_error_m": srp_error,
        "srp_spatial_search_error_m": srp_error,
        "array_geometry": cfg.array_geometry,
        "mic_spacing_m": cfg.mic_spacing,
        "fs": cfg.fs,
        "hybrid": cfg.hybrid,
        "pair_mode": cfg.pair_mode,
        "noise_type": cfg.noise_type,
        "sir_db": cfg.sir_db,
    }
    if doa_result is not None:
        summary.update(
            {
                "true_azimuth_deg": float(doa_result["true_azimuth_deg"]),
                "estimated_azimuth_deg": float(doa_result["estimated_azimuth_deg"]),
                "azimuth_error_deg": float(doa_result["azimuth_error_deg"]),
                "doa_confidence": float(doa_result["doa_confidence"]),
            }
        )
    if module_tof_df is not None and not module_tof_df.empty:
        first_tof = module_tof_df.iloc[0]
        summary.update(
            {
                "range_est_m": float(first_tof["range_est_m"]),
                "range_true_m": float(first_tof["range_true_m"]),
                "range_error_m": float(first_tof["range_error_m"]),
                "range_error_raw_m": float(first_tof["range_error_raw_m"]) if "range_error_raw_m" in first_tof else np.nan,
                "tof_offset_s": float(first_tof["tof_offset_s"]) if "tof_offset_s" in first_tof else effective_tof_offset_s(cfg),
                "tof_offset_samples": float(first_tof["tof_offset_samples"]) if "tof_offset_samples" in first_tof else effective_tof_offset_s(cfg) * cfg.fs,
            }
        )
    if fusion_df is not None and not fusion_df.empty:
        first_fusion = fusion_df.iloc[0]
        summary.update(
            {
                "tof_only_error_m": float(first_fusion["tof_only_error_m"]),
                "doa_only_error_m": float(first_fusion["doa_only_error_m"]),
                "tof_doa_error_m": float(first_fusion["tof_doa_error_m"]),
                # Backward-compatible duplicate alias of tof_doa_error_m.
                "fusion_error_m": float(first_fusion["fusion_error_m"]),
            }
        )
    return summary


def config_from_args(args: argparse.Namespace, rt60: float | None = None, snr_db: float | None = None) -> SimulationConfig:
    """从命令行参数构造配置对象。
    
    Args:
        args: 命令行参数对象
        rt60: 可选，覆盖命令行中rt60参数
        snr_db: 可选，覆盖命令行中snr_db参数
    
    Returns:
        配置对象
    """
    return SimulationConfig(
        room_dim=args.room_dim,
        source_pos=args.source_pos,
        array_center=args.array_center,
        array_geometry=args.array_geometry,
        mic_spacing=args.mic_spacing,
        fs=args.fs,
        rt60=args.rt60 if rt60 is None else rt60,
        snr_db=args.snr_db if snr_db is None else snr_db,
        duration=args.duration,
        hybrid=args.hybrid,
        seed=args.seed,
        grid_res=args.grid_res,
        grid_margin=args.grid_margin,
        source_signal=args.source_signal,
        f_low=args.f_low,
        f_high=args.f_high,
        module_layout=args.module_layout,
        pair_mode=args.pair_mode,
        listen_window=args.listen_window,
        tof_offset_s=args.tof_offset_s,
        tof_offset_samples=args.tof_offset_samples,
        auto_tof_offset=args.auto_tof_offset,
        lambda_doa=args.lambda_doa,
        lambda_doa_list=parse_optional_float_tuple(args.lambda_doa_list),
        tof_peak_mode=args.tof_peak_mode,
        tof_search_margin_m=args.tof_search_margin_m,
        tof_first_peak_threshold=args.tof_first_peak_threshold,
        doa_mode=args.doa_mode,
        doa_window_ms=args.doa_window_ms,
        doa_window_mode=args.doa_window_mode,
        doa_steering_model=args.doa_steering_model,
        pslr_threshold=args.pslr_threshold,
        doa_confidence_threshold=args.doa_confidence_threshold,
        doa_peak_ratio_threshold=args.doa_peak_ratio_threshold,
        doa_peak_margin_threshold=args.doa_peak_margin_threshold,
        doa_entropy_threshold=args.doa_entropy_threshold,
        doa_residual_threshold=args.doa_residual_threshold,
        doa_mf_residual_threshold_us=args.doa_mf_residual_threshold_us,
        doa_top2_residual_ratio_threshold=args.doa_top2_residual_ratio_threshold,
        doa_topk_std_threshold_deg=args.doa_topk_std_threshold_deg,
        doa_min_mic_count=args.doa_min_mic_count,
        range_residual_threshold=args.range_residual_threshold,
        gate_threshold=args.gate_threshold,
        algorithm_version=args.algorithm_version,
        main_method=args.main_method,
        noise_type=args.noise_type,
        sir_db=args.sir_db,
        wind_cutoff=args.wind_cutoff,
        fan_f0=args.fan_f0,
        pump_f0=args.pump_f0,
        impulse_rate=args.impulse_rate,
        impulse_amp=args.impulse_amp,
    )


def build_parser() -> argparse.ArgumentParser:
    """构建命令行帮助不输出帮划（parser）。
    
    Returns:
        ArgumentParser对象、定义所有可用的命令行选项
    """
    parser = argparse.ArgumentParser(description="GCC-PHAT + SRP-PHAT room simulation")
    
    # 主要模式：单次模拟或参数扫描
    parser.add_argument("--mode", choices=["single", "sweep", "ring9_doa", "tof_ranging", "fusion4", "greenhouse_noise", "tracking5", "tracking5_batch"], default="single")
    # 输出目录
    # 新实验统一写入声场仿真结果区，避免再次在仓库根目录生成零散的 out_* 目录。
    parser.add_argument("--out", default="results/acoustic_simulation/current/single")
    parser.add_argument("--overwrite", action="store_true", help="allow overwriting an existing --out/results.csv")
    
    # 房间几何参数
    parser.add_argument("--room-dim", type=parse_xyz, default=(6.0, 5.0, 3.0), help="room dimensions L,W,H in meters")
    parser.add_argument("--source-pos", type=parse_xyz, default=(4.7, 3.8, 1.4), help="source position x,y,z in meters")
    parser.add_argument("--array-center", type=parse_xyz, default=(2.2, 2.0, 1.4), help="array center x,y,z in meters")
    
    # 麦克风阵列配置
    # Debug example:
    # python code/acoustic_simulation/gcc_srp_room_sim.py --mode single --array-geometry ring9 --mic-spacing 0.02 --fs 192000 --out results/acoustic_simulation/current/ring9_geometry
    parser.add_argument("--array-geometry", choices=["linear2", "linear4", "square4", "cross5", "ring9", "four_ring9"], default="square4")
    parser.add_argument("--mic-spacing", type=float, default=0.08)
    parser.add_argument("--module-layout", type=parse_xy, default=(0.5, 0.4), help="fusion4/four_ring9 legacy small module layout Lx,Ly in meters")
    parser.add_argument("--pair-mode", choices=["intra_module", "all", "none"], default="intra_module", help="GCC pair selection mode")
    
    # 信号处理参数
    parser.add_argument("--fs", type=int, default=16000)
    parser.add_argument("--duration", type=float, default=1.0)
    parser.add_argument("--source-signal", choices=["chirp", "noise", "speechlike", "ultrasonic_chirp"], default="chirp")
    parser.add_argument("--f-low", type=float, default=23000.0, help="ultrasonic chirp start frequency in Hz")
    parser.add_argument("--f-high", type=float, default=27000.0, help="ultrasonic chirp end frequency in Hz")
    parser.add_argument("--listen-window", type=float, default=0.08, help="extra receive window after tx signal in seconds")
    parser.add_argument("--tof-offset-s", type=float, default=0.0, help="fixed TOF offset correction in seconds")
    parser.add_argument("--tof-offset-samples", type=float, default=None, help="fixed TOF offset correction in samples; overrides --tof-offset-s")
    parser.add_argument("--auto-tof-offset", action="store_true", help="diagnostic only: estimate TOF offset from simulated true ranges")
    parser.add_argument("--lambda-doa", type=float, default=0.1, help="DOA residual weight in TOF+DOA fusion")
    parser.add_argument("--lambda-doa-list", default=None, help="comma-separated lambda_doa values for fusion4 sweep")
    parser.add_argument("--tof-peak-mode", choices=["first", "global", "hybrid"], default="hybrid", help="TOF peak selection mode for anchor-level matched filter")
    parser.add_argument("--tof-search-margin-m", type=float, default=0.5, help="TOF first/global peak search margin around reference range in meters")
    parser.add_argument("--tof-first-peak-threshold", type=float, default=0.3, help="first-arrival peak threshold relative to search-window global peak")
    parser.add_argument("--doa-mode", choices=["full", "gated", "mf_peak"], default="gated", help="DOA observation extraction mode")
    parser.add_argument("--doa-window-ms", type=float, default=0.3, help="half-width of gated DOA window around selected TOA in milliseconds")
    parser.add_argument("--doa-window-mode", choices=["selected_toa", "first_peak", "global_peak"], default="selected_toa", help="TOA reference for gated DOA window")
    parser.add_argument("--doa-steering-model", choices=["plane", "spherical"], default="spherical", help="DOA steering model for mf_peak mode")
    parser.add_argument("--pslr-threshold", type=float, default=3.0, help="anchor quality gate: minimum matched-filter PSLR in dB")
    parser.add_argument("--doa-confidence-threshold", type=float, default=DOA_CONFIDENCE_THRESHOLD, help="anchor quality gate: minimum DOA confidence")
    parser.add_argument("--doa-peak-ratio-threshold", type=float, default=1.10, help="DOA quality gate: minimum response peak ratio")
    parser.add_argument("--doa-peak-margin-threshold", type=float, default=0.004, help="DOA quality gate: minimum response peak margin")
    parser.add_argument("--doa-entropy-threshold", type=float, default=None, help="DOA quality gate: maximum response entropy; unset disables entropy gate")
    parser.add_argument("--doa-residual-threshold", type=float, default=1.0, help="DOA quality gate: maximum selected DOA residual")
    parser.add_argument("--doa-mf-residual-threshold-us", type=float, default=50.0, help="mf_peak DOA gate: maximum peak-time steering residual in microseconds")
    parser.add_argument("--doa-top2-residual-ratio-threshold", type=float, default=1.02, help="mf_peak DOA gate: minimum top2 residual ratio")
    parser.add_argument("--doa-topk-std-threshold-deg", type=float, default=60.0, help="mf_peak DOA gate: maximum top-k azimuth spread")
    parser.add_argument("--doa-min-mic-count", type=int, default=5, help="mf_peak DOA gate: minimum valid mic-level peaks")
    parser.add_argument("--range-residual-threshold", type=float, default=TOF_FALSE_PEAK_ERROR_THRESHOLD_M, help="anchor quality gate: maximum range residual in meters")
    parser.add_argument("--gate-threshold", type=float, default=2.0, help="EKF update gate threshold in meters")
    parser.add_argument("--algorithm-version", default="ekffix_v2", help="experiment algorithm version string saved to run_config/results")
    parser.add_argument("--main-method", choices=["range_only", "range_bearing_validated", "range_bearing_all", "auto"], default="range_only", help="tracking5 raw/localization method used as main result")
    
    # 房间声学参数
    parser.add_argument("--rt60", type=float, default=0.35)
    parser.add_argument("--hybrid", action="store_true", help="enable ISM + ray tracing hybrid simulation")
    
    # 噪声参数
    parser.add_argument("--snr-db", type=float, default=20.0)
    parser.add_argument("--noise-type", choices=["clean", "awgn", "wind", "fan", "pump", "impulse", "mixed"], default="awgn")
    parser.add_argument("--sir-db", type=float, default=10.0)
    parser.add_argument("--wind-cutoff", type=float, default=300.0)
    parser.add_argument("--fan-f0", type=float, default=120.0)
    parser.add_argument("--pump-f0", type=float, default=80.0)
    parser.add_argument("--impulse-rate", type=float, default=20.0)
    parser.add_argument("--impulse-amp", type=float, default=1.0)
    
    # SRP栅格搜索参数
    parser.add_argument("--grid-res", type=float, default=0.08)
    parser.add_argument("--grid-margin", type=float, default=0.35)
    
    # 随机数种子
    parser.add_argument("--seed", type=int, default=7)
    
    # 扫描模式参数：RT60和SNR的整个参数范围
    parser.add_argument("--rt60-list", default="0.15,0.35,0.60,0.90")
    parser.add_argument("--snr-list", default="30,20,10,5,0")
    parser.add_argument("--keep-case-plots", action="store_true", help="save all per-case plots during sweep")
    parser.add_argument("--save-case-plots", action="store_true", help="save representative per-case plots during experiment modes")
    parser.add_argument("--max-experiment-cases", type=int, default=0, help="limit experiment cases for smoke tests; 0 runs the full design")
    parser.add_argument("--max-cases", type=int, default=None, help="limit experiment cases; preferred for experiment modes")
    parser.add_argument("--max-frames", type=int, default=None, help="limit tracking frames")
    parser.add_argument("--smoke", action="store_true", help="run a tiny smoke-test experiment")
    parser.add_argument("--progress-every", type=int, default=1, help="print progress every N cases")
    parser.add_argument("--legacy-gcc-srp", action="store_true", help="use full legacy run_single path in fusion4 debugging")

    # tracking5参数：4个固定anchor ring9 + 1个移动tag
    parser.add_argument("--anchor-layout", choices=["rectangle"], default="rectangle")
    parser.add_argument("--anchor-size", type=parse_xy, default=(4.0, 3.0), help="tracking5 fixed-anchor rectangle size Lx,Ly in meters; set near room size for corner anchors")
    parser.add_argument("--trajectory", choices=["line", "circle", "rectangle", "s_curve"], default="line")
    parser.add_argument("--trajectory-duration", type=float, default=5.0)
    parser.add_argument("--tracking-rate", type=float, default=5.0)
    parser.add_argument("--tag-speed", type=float, default=0.5)
    parser.add_argument("--use-ekf", action="store_true")
    parser.add_argument("--jump-threshold", type=float, default=0.5, help="tracking summary: raw-estimate frame-to-frame jump threshold in meters")
    parser.add_argument("--debug-anchor-plots", action="store_true", help="save per-anchor matched-filter and DOA diagnostic plots for tracking5")
    parser.add_argument("--debug-frame-ids", default="", help="comma-separated tracking5 frame ids for anchor debug plots, e.g. 0,5,10,15")
    parser.add_argument("--auto-select-debug-frames", action="store_true", help="auto-select min/max/median/corner tracking5 frames for anchor debug plots")
    parser.add_argument("--batch-type", choices=["long", "speed", "trajectory", "environment", "noise", "all"], default="all", help="tracking5_batch design to run")
    parser.add_argument("--batch-frames", type=int, default=50, help="frames per non-long tracking5 batch case")
    parser.add_argument("--batch-long-frames", type=int, default=200, help="frames for long-run tracking5 batch case")
    
    return parser


def run_sweep(args: argparse.Namespace) -> None:
    """执行参数扫描，遍历RT60和SNR的多个组合。
    
    用于评估算法在不同混响和噪声条件下的性能。
    
    Args:
        args: 命令行参数，包含rt60_list和snr_list
    """
    # 创建输出目录
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []  # 存储所有仿真结果
    
    # 遍历RT60和SNR的所有组合
    for rt60 in parse_float_list(args.rt60_list):
        for snr_db in parse_float_list(args.snr_list):
            # 为这个参数组合创建配置
            cfg = config_from_args(args, rt60=rt60, snr_db=snr_db)
            # 为该组合创建子目录
            subdir = out_dir / f"rt60_{rt60:g}_snr_{snr_db:g}"
            # 执行单次仿真
            row = run_single(cfg, subdir, make_plots=args.keep_case_plots)
            rows.append(row)
            # 实时输出进度
            print(f"rt60={rt60:g}, snr={snr_db:g} dB, error={row['srp_error_m']:.3f} m")
    
    # 汇总所有结果到DataFrame
    df = pd.DataFrame(rows)
    # 保存汇总结果
    df.to_csv(out_dir / "sweep_summary.csv", index=False)
    # 生成性能热力图（RT60 vs SNR vs 定位误差）
    plot_sweep_heatmap(out_dir / "sweep_error_heatmap.png", df)


def should_stop_experiment(count: int, args: argparse.Namespace) -> bool:
    """用于烟测时限制实验case数量；默认0表示不限制。"""
    if args.max_cases is not None:
        return count >= args.max_cases
    return args.max_experiment_cases > 0 and count >= args.max_experiment_cases


def save_line_plot(out_path: Path, x: list[float], y: list[float], xlabel: str, ylabel: str, title: str) -> None:
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.plot(x, y, marker="o")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def run_ring9_doa_experiment(args: argparse.Namespace) -> None:
    # 专项模式也必须遵守统一结果根目录，避免绕过 --out 默认值后污染仓库根目录。
    out_dir = Path("results/acoustic_simulation/current/ring9_doa")
    out_dir.mkdir(parents=True, exist_ok=True)
    base = config_from_args(args)
    rows = []
    count = 0
    center = (4.0, 4.0, 1.2)
    for azimuth in range(0, 360, 30):
        for distance in [1.0, 2.0, 3.0]:
            for rt60 in [0.15, 0.30]:
                for snr in [40.0, 20.0, 10.0]:
                    for repeat_idx in range(10):
                        if should_stop_experiment(count, args):
                            break
                        theta = math.radians(azimuth)
                        source = (center[0] + distance * math.cos(theta), center[1] + distance * math.sin(theta), center[2])
                        cfg = replace(
                            base,
                            room_dim=(8.0, 8.0, 3.0),
                            array_geometry="ring9",
                            mic_spacing=0.02,
                            fs=192000,
                            duration=0.05,
                            source_signal="ultrasonic_chirp",
                            array_center=center,
                            source_pos=source,
                            rt60=rt60,
                            snr_db=snr,
                            noise_type="awgn",
                            seed=base.seed + count,
                        )
                        row = run_single(cfg, out_dir / f"case_{count:05d}", make_plots=args.save_case_plots)
                        row.update({"condition_id": f"az{azimuth}_d{distance:g}_rt{rt60:g}_snr{snr:g}", "seed": cfg.seed, "azimuth": azimuth, "distance": distance})
                        rows.append(row)
                        count += 1
                    if should_stop_experiment(count, args):
                        break
                if should_stop_experiment(count, args):
                    break
            if should_stop_experiment(count, args):
                break
        if should_stop_experiment(count, args):
            break
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "results.csv", index=False)
    if not df.empty:
        rmse = df.groupby("snr_db")["azimuth_error_deg"].apply(lambda s: float(np.sqrt(np.mean(s**2)))).reset_index(name="doa_rmse_deg")
        save_line_plot(out_dir / "fig_doa_rmse_vs_snr.png", rmse["snr_db"].tolist(), rmse["doa_rmse_deg"].tolist(), "SNR [dB]", "DOA RMSE [deg]", "Ring9 DOA RMSE vs SNR")
        by_angle = df.groupby("azimuth")["azimuth_error_deg"].mean().reset_index()
        save_line_plot(out_dir / "fig_doa_error_vs_angle.png", by_angle["azimuth"].tolist(), by_angle["azimuth_error_deg"].tolist(), "azimuth [deg]", "mean DOA error [deg]", "Ring9 DOA error vs angle")


def run_tof_ranging_experiment(args: argparse.Namespace) -> None:
    out_dir = Path("results/acoustic_simulation/current/tof_ranging")
    out_dir.mkdir(parents=True, exist_ok=True)
    base = config_from_args(args)
    rows = []
    count = 0
    center = (3.0, 2.5, 1.2)
    for distance in [0.5, 1.0, 2.0, 3.0, 5.0]:
        for snr in [40.0, 20.0, 10.0, 0.0]:
            for rt60 in [0.15, 0.30]:
                for repeat_idx in range(20):
                    if should_stop_experiment(count, args):
                        break
                    source = (center[0] + distance, center[1], center[2])
                    cfg = replace(base, array_geometry="ring9", mic_spacing=0.02, fs=192000, duration=0.05, source_signal="ultrasonic_chirp", array_center=center, source_pos=source, rt60=rt60, snr_db=snr, noise_type="awgn", seed=base.seed + count)
                    row = run_single(cfg, out_dir / f"case_{count:05d}", make_plots=args.save_case_plots)
                    row.update({"condition_id": f"d{distance:g}_rt{rt60:g}_snr{snr:g}", "seed": cfg.seed, "distance": distance})
                    rows.append(row)
                    count += 1
                if should_stop_experiment(count, args):
                    break
            if should_stop_experiment(count, args):
                break
        if should_stop_experiment(count, args):
            break
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "results.csv", index=False)
    if not df.empty:
        fig, ax = plt.subplots(figsize=(5, 5))
        ax.scatter(df["range_true_m"], df["range_est_m"], s=24)
        lim = [float(df["range_true_m"].min()), float(df["range_true_m"].max())]
        ax.plot(lim, lim, "--", color="gray")
        ax.set_xlabel("true range [m]")
        ax.set_ylabel("estimated range [m]")
        ax.set_title("TOF true vs estimated range")
        fig.tight_layout()
        fig.savefig(out_dir / "fig_range_true_vs_est.png", dpi=180)
        plt.close(fig)
        rmse = df.groupby("snr_db")["range_error_m"].apply(lambda s: float(np.sqrt(np.mean(s**2)))).reset_index(name="range_rmse_m")
        save_line_plot(out_dir / "fig_range_rmse_vs_snr.png", rmse["snr_db"].tolist(), rmse["range_rmse_m"].tolist(), "SNR [dB]", "range RMSE [m]", "TOF range RMSE vs SNR")


def run_fusion4_case(cfg: SimulationConfig, out_dir: Path, make_plots: bool = False) -> list[dict[str, float | str | bool]]:
    """轻量four_ring9 case：跳过legacy GCC/SRP，只计算TOF、模组DOA和融合。"""
    if cfg.array_geometry != "four_ring9":
        raise ValueError("run_fusion4_case requires array_geometry='four_ring9'")
    if cfg.source_signal != "ultrasonic_chirp":
        raise ValueError("run_fusion4_case requires source_signal='ultrasonic_chirp'")
    if cfg.pair_mode == "all":
        raise ValueError("fusion4 lightweight path does not allow pair_mode='all'; use --legacy-gcc-srp for debugging")

    out_dir.mkdir(parents=True, exist_ok=True)
    source = np.array(cfg.source_pos, dtype=float)
    mic_positions, module_centers, mic_to_module = get_array_metadata(cfg)
    if module_centers is None:
        raise ValueError("four_ring9 metadata missing module centers")

    source_sig = make_source_signal(cfg.source_signal, cfg.fs, cfg.duration, cfg.seed, cfg.f_low, cfg.f_high)
    room = build_room(cfg, mic_positions, source_sig)
    stop = min(room.mic_array.signals.shape[1], len(source_sig) + int(cfg.listen_window * cfg.fs))
    signals = apply_noise(room.mic_array.signals[:, :stop], cfg)

    tof_df, module_tof_df = estimate_module_tof_all(
        signals,
        source_sig,
        mic_positions,
        mic_to_module,
        source,
        cfg.fs,
        tof_offset_s=effective_tof_offset_s(cfg),
        auto_tof_offset=cfg.auto_tof_offset,
        module_centers=module_centers,
        peak_mode=cfg.tof_peak_mode,
        search_margin_m=cfg.tof_search_margin_m,
        first_peak_threshold=cfg.tof_first_peak_threshold,
    )
    tof_df["array_geometry"] = cfg.array_geometry
    tof_df["noise_type"] = cfg.noise_type
    module_tof_df["noise_type"] = cfg.noise_type

    if cfg.pair_mode == "none":
        module_doa_df = pd.DataFrame(
            {
                "module_id": np.arange(len(module_centers), dtype=int),
                "true_azimuth_deg": [true_azimuth_deg(source, c) for c in module_centers],
                "estimated_azimuth_deg": np.nan,
                "azimuth_error_deg": np.nan,
                "doa_confidence": np.nan,
                "noise_type": cfg.noise_type,
            }
        )
    else:
        module_doa_df = estimate_module_doa_all(
            signals,
            mic_positions,
            mic_to_module,
            module_centers,
            source,
            cfg.fs,
            module_tof_df=module_tof_df,
            tx_signal=source_sig,
            doa_mode=cfg.doa_mode,
            doa_window_ms=cfg.doa_window_ms,
            doa_window_mode=cfg.doa_window_mode,
            doa_steering_model=cfg.doa_steering_model,
        )
        module_doa_df["noise_type"] = cfg.noise_type

    pre_quality_table = build_anchor_quality_table(
        module_centers,
        module_tof_df,
        module_doa_df,
        np.array([np.nan, np.nan], dtype=float),
        cfg.fs,
        cfg.pslr_threshold,
        cfg.doa_confidence_threshold,
        cfg.doa_peak_ratio_threshold,
        cfg.doa_peak_margin_threshold,
        cfg.doa_entropy_threshold,
        cfg.doa_residual_threshold,
        cfg.doa_mf_residual_threshold_us,
        cfg.doa_top2_residual_ratio_threshold,
        cfg.doa_topk_std_threshold_deg,
        cfg.doa_min_mic_count,
        cfg.range_residual_threshold,
    )
    tof_valid_mask = pre_quality_table.sort_values("anchor_id")["tof_valid"].to_numpy(dtype=bool)
    doa_valid_mask = pre_quality_table.sort_values("anchor_id")["doa_valid"].to_numpy(dtype=bool)
    lambda_values = cfg.lambda_doa_list if cfg.lambda_doa_list is not None else (cfg.lambda_doa,)
    fusion_frames = [
        compute_fusion_metrics(
            module_centers,
            module_tof_df,
            module_doa_df,
            source,
            lambda_doa=lambda_doa,
            tof_valid_mask=tof_valid_mask,
            doa_valid_mask=doa_valid_mask,
        )
        for lambda_doa in lambda_values
    ]
    fusion_df = pd.concat(fusion_frames, ignore_index=True)
    fusion_df["rt60"] = cfg.rt60
    fusion_df["snr_db"] = cfg.snr_db
    fusion_df["sir_db"] = cfg.sir_db
    fusion_df["noise_type"] = cfg.noise_type
    fusion_df["pair_mode"] = cfg.pair_mode
    fusion_df["listen_window"] = cfg.listen_window
    fusion_df["array_geometry"] = cfg.array_geometry
    fusion_df["tof_offset_s"] = float(module_tof_df["tof_offset_s"].iloc[0]) if "tof_offset_s" in module_tof_df else effective_tof_offset_s(cfg)
    fusion_df["tof_offset_samples"] = fusion_df["tof_offset_s"] * cfg.fs
    fusion_df["range_error_mean_raw_m"] = float(module_tof_df["range_error_raw_m"].mean())
    fusion_df["range_error_mean_corrected_m"] = float(module_tof_df["range_error_m"].mean())

    if make_plots:
        tof_df.to_csv(out_dir / "tof_metrics.csv", index=False)
        module_tof_df.to_csv(out_dir / "module_tof_metrics.csv", index=False)
        module_doa_df.to_csv(out_dir / "module_doa_metrics.csv", index=False)
        fusion_df.to_csv(out_dir / "fusion_metrics.csv", index=False)
        plot_waveforms(out_dir / "02_multichannel_waveform.png", signals, cfg.fs)
        plot_matched_filter_example(out_dir / "06_matched_filter_example.png", signals[0], source_sig, cfg.fs, mic_idx=0)
        plot_fusion_layout(out_dir / "fusion_layout.png", cfg.room_dim, module_centers, source, fusion_df)

    rows = []
    observation_diagnostics = compute_observation_diagnostics(module_tof_df, module_doa_df)
    common = {
        "range_error_mean_raw_m": float(module_tof_df["range_error_raw_m"].mean()),
        "range_error_mean_m": float(module_tof_df["range_error_m"].mean()),
        "range_error_mean_corrected_m": float(module_tof_df["range_error_m"].mean()),
        "range_bias_mean_m": float(module_tof_df["range_error_m"].mean()),
        "range_abs_error_mean_m": float(np.mean(np.abs(module_tof_df["range_error_m"].to_numpy(dtype=float)))),
        "range_rmse_m": float(np.sqrt(np.mean(np.square(module_tof_df["range_error_m"].to_numpy(dtype=float))))),
        "tof_offset_s": float(module_tof_df["tof_offset_s"].iloc[0]) if "tof_offset_s" in module_tof_df else effective_tof_offset_s(cfg),
        "tof_offset_samples": (float(module_tof_df["tof_offset_s"].iloc[0]) if "tof_offset_s" in module_tof_df else effective_tof_offset_s(cfg)) * cfg.fs,
    }
    common.update(observation_diagnostics)
    for _, fusion_row in fusion_df.iterrows():
        row = fusion_row.to_dict()
        row.update(
            compute_fusion_residuals(
                module_centers,
                module_tof_df,
                module_doa_df,
                np.array([row["x_est_tof_doa"], row["y_est_tof_doa"]], dtype=float),
                float(row["lambda_doa"]),
            )
        )
        row.update(common)
        rows.append(row)
    return rows


def run_fusion4_experiment(args: argparse.Namespace) -> None:
    # 未显式指定 --out 时使用 fusion4 专属目录；显式路径仍由调用者决定。
    default_out = "results/acoustic_simulation/current/single"
    out_dir = Path(args.out) if args.out != default_out else Path("results/acoustic_simulation/current/fusion4")
    out_dir.mkdir(parents=True, exist_ok=True)
    base = config_from_args(args)
    rows = []
    partial_path = out_dir / "results_partial.csv"
    if partial_path.exists():
        partial_path.unlink()

    if args.smoke:
        target_positions = [(1.0, 0.0)]
        snr_values = [30.0]
        rt60_values = [0.15]
        repeat_values = [0]
        make_case_plots = False
        listen_window = 0.03
    else:
        target_positions = [(x, y) for x in [1.0, 2.0, 3.0, 4.0, 5.0] for y in [-1.0, -0.5, 0.0, 0.5, 1.0]]
        snr_values = [30.0, 20.0, 10.0]
        rt60_values = [0.15, 0.30]
        repeat_values = list(range(10))
        make_case_plots = args.save_case_plots
        listen_window = args.listen_window

    cases = [
        {"x": x, "y": y, "snr": snr, "rt60": rt60, "repeat_idx": repeat_idx}
        for x, y in target_positions
        for snr in snr_values
        for rt60 in rt60_values
        for repeat_idx in repeat_values
    ]
    max_cases = args.max_cases if args.max_cases is not None else (args.max_experiment_cases or None)
    if max_cases is not None:
        cases = cases[:max_cases]
    total_cases = len(cases)
    start_total = time.perf_counter()

    if args.pair_mode == "all" and not args.legacy_gcc_srp:
        raise ValueError("fusion4 lightweight path does not allow --pair-mode all; add --legacy-gcc-srp for legacy debugging")
    fusion_module_centers = make_four_ring9_modules((0.0, 0.0, 1.2), (0.5, 0.4), 0.02)[0]

    for count, case in enumerate(cases, start=1):
        x = case["x"]
        y = case["y"]
        snr = case["snr"]
        rt60 = case["rt60"]
        repeat_idx = case["repeat_idx"]
        geom_diag = anchor_geometry_diagnostics(fusion_module_centers, (x, y))
        region = "inside" if geom_diag["target_inside_anchor_box"] else "outside"
        if args.progress_every <= 1 or count == 1 or count % args.progress_every == 0:
            print(f"[fusion4] case {count}/{total_cases} | x={x:g} y={y:g} region={region} snr={snr:g} rt60={rt60:g} repeat={repeat_idx}", flush=True)
        case_start = time.perf_counter()
        cfg = replace(
            base,
            room_dim=(8.0, 6.0, 3.0),
            array_geometry="four_ring9",
            mic_spacing=0.02,
            module_layout=(0.5, 0.4),
            fs=192000,
            duration=0.05,
            source_signal="ultrasonic_chirp",
            array_center=(0.0, 0.0, 1.2),
            source_pos=(x, y, 1.2),
            rt60=rt60,
            snr_db=snr,
            noise_type="awgn",
            seed=base.seed + count - 1,
            listen_window=listen_window,
        )
        if args.legacy_gcc_srp:
            row = run_single(cfg, out_dir / f"case_{count - 1:05d}", make_plots=make_case_plots)
            case_rows = [row]
        else:
            case_rows = run_fusion4_case(cfg, out_dir / f"case_{count - 1:05d}", make_plots=make_case_plots)
        for row in case_rows:
            row.update({"condition_id": f"x{x:g}_y{y:g}_rt{rt60:g}_snr{snr:g}", "seed": cfg.seed, "target_x": x, "target_y": y, "repeat": repeat_idx})
            row.update(geom_diag)
        rows.extend(case_rows)
        pd.DataFrame(case_rows).to_csv(partial_path, mode="a", header=not partial_path.exists(), index=False)

        elapsed_case = time.perf_counter() - case_start
        elapsed_total = time.perf_counter() - start_total
        eta = (elapsed_total / count) * (total_cases - count) if count else 0.0
        error_tof_doa = float(np.nanmin([row.get("tof_doa_error_m", np.nan) for row in case_rows]))
        if args.progress_every <= 1 or count == total_cases or count % args.progress_every == 0:
            print(
                f"elapsed_case={elapsed_case:.2f}s | elapsed_total={elapsed_total:.2f}s | eta={eta:.2f}s | error_tof_doa={float(error_tof_doa):.3f}m",
                flush=True,
            )

    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "results.csv", index=False)
    if not df.empty:
        if "tof_doa_error_m" in df.columns:
            df.sort_values("tof_doa_error_m", ascending=False).head(20).to_csv(out_dir / "worst_cases.csv", index=False)
        if {"rt60", "lambda_doa"}.issubset(df.columns):
            summary_cols = [
                "tof_only_error_m",
                "doa_only_error_m",
                "tof_doa_error_m",
                "range_error_mean_raw_m",
                "range_error_mean_corrected_m",
                "range_error_std_m",
                "pslr_mean",
                "pslr_min",
                "tof_success_ratio",
                "azimuth_error_mean_deg",
                "azimuth_error_max_deg",
                "doa_confidence_mean",
                "doa_confidence_min",
                "doa_success_ratio",
                "tof_residual",
                "doa_residual",
                "fusion_residual",
                "valid_module_count",
            ]
            summary_cols = [col for col in summary_cols if col in df.columns]
            if summary_cols:
                summary_df = df.groupby(["rt60", "lambda_doa"])[summary_cols].agg(["mean", "std", "max"])
                summary_df.columns = ["_".join(col).strip() for col in summary_df.columns.to_flat_index()]
                summary_df.reset_index().to_csv(out_dir / "summary_by_rt60_lambda.csv", index=False)

        fig, ax = plt.subplots(figsize=(6, 5))
        ax.scatter(df["target_x"], df["target_y"], marker="*", label="true")
        if {"x_est_tof_doa", "y_est_tof_doa"}.issubset(df.columns):
            ax.scatter(df["x_est_tof_doa"], df["y_est_tof_doa"], s=20, label="TOF+DOA")
        ax.set_xlabel("x [m]")
        ax.set_ylabel("y [m]")
        ax.set_title("Fusion4 localization scatter")
        ax.legend()
        fig.tight_layout()
        fig.savefig(out_dir / "fig_localization_scatter.png", dpi=180)
        plt.close(fig)
        errors = np.sort(df["tof_doa_error_m"].dropna().to_numpy())
        if errors.size:
            save_line_plot(out_dir / "fig_error_cdf.png", errors.tolist(), (np.arange(1, errors.size + 1) / errors.size).tolist(), "fusion error [m]", "CDF", "Fusion error CDF")
        method_cols = ["tof_only_error_m", "doa_only_error_m", "tof_doa_error_m"]
        means = [float(df[col].mean()) for col in method_cols if col in df]
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.bar([c.replace("_error_m", "") for c in method_cols if c in df], means)
        ax.set_ylabel("mean error [m]")
        ax.set_title("Fusion method comparison")
        fig.tight_layout()
        fig.savefig(out_dir / "fig_method_comparison.png", dpi=180)
        plt.close(fig)
        if {"target_x", "target_y"}.issubset(df.columns):
            target_points = df[["target_x", "target_y"]].drop_duplicates().to_numpy(dtype=float)
            plot_anchor_target_layout(out_dir / "anchor_target_layout.png", fusion_module_centers, target_points, room_dim=(8.0, 6.0, 3.0))
        if "lambda_doa" in df.columns and df["lambda_doa"].nunique(dropna=True) > 1:
            lambda_summary = df.groupby("lambda_doa", as_index=False)["tof_doa_error_m"].mean().sort_values("lambda_doa")
            fig, ax = plt.subplots(figsize=(7, 4.5))
            ax.plot(lambda_summary["lambda_doa"], lambda_summary["tof_doa_error_m"], marker="o")
            ax.set_xscale("symlog", linthresh=0.01)
            ax.set_xlabel("lambda_doa")
            ax.set_ylabel("mean TOF+DOA error [m]")
            ax.set_title("TOF+DOA lambda_doa sweep")
            fig.tight_layout()
            fig.savefig(out_dir / "fig_lambda_doa_sweep.png", dpi=180)
            plt.close(fig)


def run_greenhouse_noise_experiment(args: argparse.Namespace) -> None:
    out_dir = Path("results/acoustic_simulation/current/greenhouse_noise")
    out_dir.mkdir(parents=True, exist_ok=True)
    base = config_from_args(args)
    rows = []
    count = 0
    for distance in [2.0, 5.0, 10.0]:
        for noise_type in ["clean", "awgn", "wind", "fan", "pump", "impulse", "mixed"]:
            for strength in [20.0, 10.0, 0.0]:
                for repeat_idx in range(20):
                    if should_stop_experiment(count, args):
                        break
                    cfg = replace(base, room_dim=(30.0, 8.0, 3.5), array_geometry="four_ring9", mic_spacing=0.02, module_layout=(0.5, 0.4), fs=192000, duration=0.05, source_signal="ultrasonic_chirp", array_center=(2.0, 4.0, 1.2), source_pos=(2.0 + distance, 4.0, 1.2), rt60=0.30, snr_db=strength, sir_db=strength, noise_type=noise_type, seed=base.seed + count)
                    row = run_single(cfg, out_dir / f"case_{count:05d}", make_plots=args.save_case_plots)
                    row.update({"condition_id": f"d{distance:g}_{noise_type}_{strength:g}", "seed": cfg.seed, "distance": distance, "strength_db": strength})
                    rows.append(row)
                    count += 1
                if should_stop_experiment(count, args):
                    break
            if should_stop_experiment(count, args):
                break
        if should_stop_experiment(count, args):
            break
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "results.csv", index=False)
    if not df.empty:
        grouped = df.groupby("noise_type")["tof_doa_error_m"].mean().reset_index()
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar(grouped["noise_type"], grouped["tof_doa_error_m"])
        ax.set_ylabel("mean TOF+DOA error [m]")
        ax.set_title("Noise type error bar")
        fig.tight_layout()
        fig.savefig(out_dir / "fig_noise_type_error_bar.png", dpi=180)
        plt.close(fig)
        fail = df.assign(failed=df["tof_doa_error_m"].isna() | (df["tof_doa_error_m"] > 1.0)).groupby("noise_type")["failed"].mean().reset_index()
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar(fail["noise_type"], fail["failed"])
        ax.set_ylabel("failure rate")
        ax.set_title("Greenhouse noise failure rate")
        fig.tight_layout()
        fig.savefig(out_dir / "fig_failure_rate.png", dpi=180)
        plt.close(fig)


class ConstantVelocityEKF:
    """二维常速度EKF，用TOF+DOA位置观测做轨迹平滑。"""

    def __init__(self, initial_xy: np.ndarray, dt: float) -> None:
        self.x = np.array([initial_xy[0], initial_xy[1], 0.0, 0.0], dtype=float)
        self.p = np.diag([0.01, 0.01, 1.0, 1.0])
        self.dt = dt
        self.q = np.diag([0.002, 0.002, 0.2, 0.2])
        self.initialized = True

    def predict(self) -> np.ndarray:
        f = np.array(
            [
                [1.0, 0.0, self.dt, 0.0],
                [0.0, 1.0, 0.0, self.dt],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ]
        )
        self.x = f @ self.x
        self.p = f @ self.p @ f.T + self.q
        return self.x[:2].copy()

    def set_velocity_from_measurements(self, previous_xy: np.ndarray, current_xy: np.ndarray) -> None:
        """Initialize velocity from the first two raw measurements when available."""
        if self.dt > 0 and np.all(np.isfinite(previous_xy)) and np.all(np.isfinite(current_xy)):
            velocity = (current_xy - previous_xy) / self.dt
            self.x[2:] = velocity

    def update(
        self,
        z_xy: np.ndarray,
        gate_threshold: float,
        measurement_std_m: float,
        allow_update: bool,
        reject_reason: str,
        update_source: str,
    ) -> dict[str, float | bool | str]:
        pred_xy = self.predict()
        innovation_m = float(np.linalg.norm(z_xy - pred_xy)) if np.all(np.isfinite(z_xy)) else np.nan
        accepted = bool(allow_update and np.all(np.isfinite(z_xy)) and innovation_m <= gate_threshold)
        reason = reject_reason if not allow_update else "none"
        if not np.all(np.isfinite(z_xy)):
            reason = "invalid_observation"
        elif innovation_m > gate_threshold:
            reason = "ekf_gate"

        if accepted:
            h = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])
            y = z_xy - h @ self.x
            r = np.eye(2) * float(max(measurement_std_m, 1e-4) ** 2)
            s = h @ self.p @ h.T + r
            k = self.p @ h.T @ np.linalg.inv(s)
            self.x = self.x + k @ y
            self.p = (np.eye(4) - k @ h) @ self.p
            if measurement_std_m <= 0.005:
                self.x[:2] = z_xy

        return {
            "x_pred": float(pred_xy[0]),
            "y_pred": float(pred_xy[1]),
            "x_est_ekf": float(self.x[0]),
            "y_est_ekf": float(self.x[1]),
            "innovation_m": innovation_m,
            "accepted_update": accepted,
            "ekf_initialized": bool(self.initialized),
            "ekf_used_measurement": accepted,
            "ekf_update_source": update_source if accepted else "predict_only",
            "ekf_rejected_reason": reason,
        }


def tracking5_ekf_measurement_policy(row: dict[str, float | str | bool], gate_threshold: float) -> dict[str, float | bool | str]:
    """Choose EKF measurement usage from range validity and raw localization quality.

    这里的判断只看几何/数值质量，不看任何“真值标签”或 nlos 标签。
    这样才能保证 EKF 诊断和真实接管逻辑一致。
    """
    raw_xy = np.array([row.get("x_est_raw", np.nan), row.get("y_est_raw", np.nan)], dtype=float)
    valid_range_count = int(row.get("valid_range_anchor_count", 0) or 0)
    valid_doa_count = int(row.get("valid_doa_anchor_count", 0) or 0)
    raw_method = str(row.get("raw_method", "unknown"))
    range_rmse = float(row.get("range_rmse_m", np.nan))
    raw_error = float(row.get("raw_error_m", np.nan))

    allow_update = bool(valid_range_count >= 3 and np.all(np.isfinite(raw_xy)))
    reject_reason = "none"
    if valid_range_count < 3:
        reject_reason = "insufficient_valid_range_anchors"
    elif not np.all(np.isfinite(raw_xy)):
        reject_reason = "invalid_raw_measurement"
    elif np.isfinite(raw_error) and raw_error > gate_threshold:
        allow_update = False
        reject_reason = "raw_error_gate"

    # raw_method 是当前主结果真正对应的定位分支，因此 EKF 的测量噪声应围绕它来估计。
    if raw_method == "range_only":
        if np.isfinite(range_rmse) and range_rmse < 0.03:
            measurement_std_m = max(0.005, 2.0 * range_rmse)
        else:
            measurement_std_m = 0.05
        update_source = "range_only"
    elif raw_method == "range_bearing_validated":
        if valid_doa_count >= 2:
            measurement_std_m = max(0.01, 2.0 * range_rmse) if np.isfinite(range_rmse) else 0.08
        else:
            measurement_std_m = max(0.02, 3.0 * range_rmse) if np.isfinite(range_rmse) else 0.10
        update_source = "range_bearing_validated"
    else:
        measurement_std_m = 0.15
        update_source = "range_bearing_all"
    innovation_gate_m = float(gate_threshold)
    if allow_update and valid_range_count >= 3 and np.isfinite(range_rmse) and range_rmse < 0.03:
        # When range-only multilateration is millimeter/centimeter quality, do not let
        # a stale constant-velocity prediction reject a good measurement.
        innovation_gate_m = max(float(gate_threshold), 20.0)

    return {
        "allow_update": allow_update,
        "reject_reason": reject_reason,
        "measurement_std_m": float(measurement_std_m),
        "innovation_gate_m": innovation_gate_m,
        "update_source": update_source,
    }


def make_tracking5_geometry(
    room_dim: tuple[float, float, float],
    anchor_size: tuple[float, float],
    ring_diameter: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """生成 tracking5 的 4 个固定 anchor 及 36 路麦克风。

    这里的 anchor_size 表示四个声学模组中心构成的矩形边长，不是单个 ring9 模组的麦间距。
    真实场地里，4 个 anchor 应理解为放在有效定位区域四角附近的 4 个声学模组。
    """
    center = (room_dim[0] / 2.0, room_dim[1] / 2.0, 1.2)
    module_centers, mic_positions, _transducers, mic_to_module = make_four_ring9_modules(center, anchor_size, ring_diameter)
    return module_centers, mic_positions, mic_to_module


def tracking_position(
    trajectory: str,
    time_s: float,
    duration: float,
    module_centers: np.ndarray,
    tag_speed: float,
) -> np.ndarray:
    """生成 tracking5 当前帧 tag 真实位置。

    轨迹只在 anchor 外接矩形内部留出安全边距，便于人工检查 range / DOA / EKF 是否在合理区域内工作。
    """
    center = np.mean(module_centers, axis=0)
    min_xy = np.min(module_centers[:, :2], axis=0)
    max_xy = np.max(module_centers[:, :2], axis=0)
    margin = 0.35
    lo = min_xy + margin
    hi = max_xy - margin
    span = np.maximum(hi - lo, 0.2)
    phase = (time_s * tag_speed / max(np.linalg.norm(span), 1e-6)) if duration <= 0 else time_s / max(duration, 1e-6)
    phase = phase % 1.0

    if trajectory == "line":
        xy = lo + phase * span
    elif trajectory == "circle":
        radius = 0.35 * min(max_xy[0] - min_xy[0], max_xy[1] - min_xy[1])
        theta = 2.0 * np.pi * phase
        xy = center[:2] + radius * np.array([np.cos(theta), np.sin(theta)])
    elif trajectory == "rectangle":
        corners = np.array([lo, [hi[0], lo[1]], hi, [lo[0], hi[1]]], dtype=float)
        u = phase * 4.0
        idx = int(np.floor(u)) % 4
        frac = u - np.floor(u)
        xy = corners[idx] * (1.0 - frac) + corners[(idx + 1) % 4] * frac
    elif trajectory == "s_curve":
        x = lo[0] + phase * span[0]
        y = center[1] + 0.35 * span[1] * np.sin(2.0 * np.pi * phase)
        xy = np.array([x, y])
    else:
        raise ValueError(f"unsupported trajectory: {trajectory}")
    return np.array([float(xy[0]), float(xy[1]), float(center[2])])


def tracking_velocity(
    trajectory: str,
    time_s: float,
    duration: float,
    module_centers: np.ndarray,
    tag_speed: float,
    dt: float,
) -> np.ndarray:
    """Numerically estimate true tag velocity for diagnostics."""
    h = max(min(dt * 0.5, 0.05), 1e-3)
    p_prev = tracking_position(trajectory, max(0.0, time_s - h), duration, module_centers, tag_speed)
    p_next = tracking_position(trajectory, time_s + h, duration, module_centers, tag_speed)
    denom = (time_s + h) - max(0.0, time_s - h)
    return (p_next - p_prev) / max(denom, 1e-9)


def estimate_tracking_speed_stats(
    trajectory: str,
    duration: float,
    tracking_rate: float,
    total_frames: int,
    module_centers: np.ndarray,
    tag_speed: float,
) -> dict[str, float]:
    """Estimate true speed statistics from generated trajectory samples."""
    if total_frames <= 0:
        return {"speed_true_mean_mps": np.nan, "speed_true_max_mps": np.nan}
    dt = 1.0 / tracking_rate
    speeds = []
    for frame_id in range(total_frames):
        time_s = frame_id * dt
        velocity = tracking_velocity(trajectory, time_s, duration, module_centers, tag_speed, dt)
        speeds.append(float(np.linalg.norm(velocity[:2])))
    values = np.asarray(speeds, dtype=float)
    return {
        "speed_true_mean_mps": float(np.nanmean(values)),
        "speed_true_max_mps": float(np.nanmax(values)),
    }


def run_tracking5_frame(
    cfg: SimulationConfig,
    module_centers: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    tag_pos: np.ndarray,
) -> tuple[dict[str, float | str | bool], pd.DataFrame, pd.DataFrame, dict[str, object]]:
    """运行 tracking5 单帧，不调用 run_single，不生成大图。

    这一层只负责：生成观测 -> 计算主结果 -> 计算 EKF 诊断 -> 产出逐帧 row。
    它不会改变主方法分支，也不会把 raw_method 结果“改写成” TOF+DOA 融合。
    """
    source_sig = make_source_signal("ultrasonic_chirp", cfg.fs, cfg.duration, cfg.seed, cfg.f_low, cfg.f_high)
    frame_cfg = replace(cfg, source_pos=tuple(tag_pos), source_signal="ultrasonic_chirp")
    room = build_room(frame_cfg, mic_positions, source_sig)
    stop = min(room.mic_array.signals.shape[1], len(source_sig) + int(cfg.listen_window * cfg.fs))
    signals = apply_noise(room.mic_array.signals[:, :stop], frame_cfg)

    tof_df, module_tof_df = estimate_module_tof_all(
        signals,
        source_sig,
        mic_positions,
        mic_to_module,
        tag_pos,
        cfg.fs,
        tof_offset_s=effective_tof_offset_s(cfg),
        auto_tof_offset=cfg.auto_tof_offset,
        module_centers=module_centers,
        peak_mode=cfg.tof_peak_mode,
        search_margin_m=cfg.tof_search_margin_m,
        first_peak_threshold=cfg.tof_first_peak_threshold,
    )
    module_doa_df = estimate_module_doa_all(
        signals,
        mic_positions,
        mic_to_module,
        module_centers,
        tag_pos,
        cfg.fs,
        module_tof_df=module_tof_df,
        tx_signal=source_sig,
        doa_mode=cfg.doa_mode,
        doa_window_ms=cfg.doa_window_ms,
        doa_window_mode=cfg.doa_window_mode,
        doa_steering_model=cfg.doa_steering_model,
    )
    pre_quality_table = build_anchor_quality_table(
        module_centers,
        module_tof_df,
        module_doa_df,
        np.array([np.nan, np.nan], dtype=float),
        cfg.fs,
        cfg.pslr_threshold,
        cfg.doa_confidence_threshold,
        cfg.doa_peak_ratio_threshold,
        cfg.doa_peak_margin_threshold,
        cfg.doa_entropy_threshold,
        cfg.doa_residual_threshold,
        cfg.doa_mf_residual_threshold_us,
        cfg.doa_top2_residual_ratio_threshold,
        cfg.doa_topk_std_threshold_deg,
        cfg.doa_min_mic_count,
        cfg.range_residual_threshold,
    )
    tof_valid_mask = pre_quality_table.sort_values("anchor_id")["tof_valid"].to_numpy(dtype=bool)
    doa_valid_mask = pre_quality_table.sort_values("anchor_id")["doa_valid"].to_numpy(dtype=bool)
    fusion_df = compute_tracking5_localization_metrics(
        module_centers,
        module_tof_df,
        module_doa_df,
        tag_pos,
        lambda_doa=cfg.lambda_doa,
        tof_valid_mask=tof_valid_mask,
        doa_valid_mask=doa_valid_mask,
        main_method=cfg.main_method,
    )
    obs_diag = compute_observation_diagnostics(module_tof_df, module_doa_df)
    row = fusion_df.iloc[0].to_dict()
    raw_xy = np.array([row["x_est_raw"], row["y_est_raw"]], dtype=float)
    quality_diag = compute_anchor_quality_diagnostics(
        module_centers,
        module_tof_df,
        module_doa_df,
        raw_xy,
        cfg.fs,
        cfg.pslr_threshold,
        cfg.doa_confidence_threshold,
        cfg.doa_peak_ratio_threshold,
        cfg.doa_peak_margin_threshold,
        cfg.doa_entropy_threshold,
        cfg.doa_residual_threshold,
        cfg.doa_mf_residual_threshold_us,
        cfg.doa_top2_residual_ratio_threshold,
        cfg.doa_topk_std_threshold_deg,
        cfg.doa_min_mic_count,
        cfg.range_residual_threshold,
    )
    quality_table = build_anchor_quality_table(
        module_centers,
        module_tof_df,
        module_doa_df,
        raw_xy,
        cfg.fs,
        cfg.pslr_threshold,
        cfg.doa_confidence_threshold,
        cfg.doa_peak_ratio_threshold,
        cfg.doa_peak_margin_threshold,
        cfg.doa_entropy_threshold,
        cfg.doa_residual_threshold,
        cfg.doa_mf_residual_threshold_us,
        cfg.doa_top2_residual_ratio_threshold,
        cfg.doa_topk_std_threshold_deg,
        cfg.doa_min_mic_count,
        cfg.range_residual_threshold,
    )
    anchor_wide: dict[str, float | str | bool] = {}
    for quality_row in quality_table.itertuples(index=False):
        anchor_id = int(quality_row.anchor_id)
        anchor_wide.update(
            {
                f"true_range_a{anchor_id}": float(quality_row.true_range_m),
                f"range_first_a{anchor_id}": float(quality_row.range_first_m),
                f"range_global_a{anchor_id}": float(quality_row.range_global_m),
                f"range_selected_a{anchor_id}": float(quality_row.range_corrected_m),
                f"range_error_first_a{anchor_id}": float(quality_row.range_error_first_m),
                f"range_error_global_a{anchor_id}": float(quality_row.range_error_global_m),
                f"range_error_selected_a{anchor_id}": float(quality_row.range_error_m),
                f"selected_peak_type_a{anchor_id}": str(quality_row.selected_peak_type),
                f"pslr_a{anchor_id}": float(quality_row.pslr),
                f"selected_pslr_a{anchor_id}": float(quality_row.selected_pslr),
                f"first_peak_ratio_a{anchor_id}": float(quality_row.first_peak_ratio),
                f"peak_lag_samples_a{anchor_id}": float(quality_row.peak_lag_samples),
                f"false_peak_a{anchor_id}": bool(quality_row.false_peak),
                f"true_azimuth_a{anchor_id}": float(quality_row.true_azimuth_deg),
                f"estimated_azimuth_a{anchor_id}": float(quality_row.estimated_azimuth_deg),
                f"azimuth_error_a{anchor_id}": float(quality_row.azimuth_error_deg),
                f"azimuth_error_full_a{anchor_id}": float(quality_row.azimuth_error_full_deg),
                f"azimuth_error_gated_a{anchor_id}": float(quality_row.azimuth_error_gated_deg),
                f"azimuth_error_mf_peak_a{anchor_id}": float(quality_row.azimuth_error_mf_peak_deg),
                f"doa_residual_full_a{anchor_id}": float(quality_row.doa_residual_full),
                f"doa_residual_gated_a{anchor_id}": float(quality_row.doa_residual_gated),
                f"doa_residual_mf_peak_a{anchor_id}": float(quality_row.doa_residual_mf_peak),
                f"doa_response_entropy_a{anchor_id}": float(quality_row.doa_response_entropy),
                f"doa_peak_ratio_a{anchor_id}": float(quality_row.doa_peak_ratio),
                f"doa_peak_margin_a{anchor_id}": float(quality_row.doa_peak_margin),
                f"doa_confidence_a{anchor_id}": float(quality_row.doa_confidence),
                f"doa_second_peak_a{anchor_id}": float(quality_row.doa_second_peak_deg),
                f"doa_selected_method_a{anchor_id}": str(quality_row.doa_selected_method),
                f"doa_window_mode_a{anchor_id}": str(quality_row.doa_window_mode),
                f"doa_valid_mf_peak_a{anchor_id}": bool(quality_row.doa_valid_mf_peak),
                f"doa_mf_peak_time_residual_a{anchor_id}": float(quality_row.doa_mf_peak_time_residual),
                f"doa_spherical_residual_a{anchor_id}": float(quality_row.doa_spherical_residual),
                f"doa_top2_residual_ratio_a{anchor_id}": float(quality_row.doa_top2_residual_ratio),
                f"doa_topk_azimuth_std_deg_a{anchor_id}": float(quality_row.doa_topk_azimuth_std_deg),
                f"doa_available_mic_count_a{anchor_id}": int(quality_row.doa_available_mic_count),
                f"doa_gating_reason_a{anchor_id}": str(quality_row.doa_gating_reason),
                f"bearing_weight_used_a{anchor_id}": float(quality_row.bearing_weight_used),
                f"anchor_quality_score_a{anchor_id}": float(quality_row.anchor_quality_score),
                f"tof_valid_a{anchor_id}": bool(quality_row.tof_valid),
                f"doa_valid_a{anchor_id}": bool(quality_row.doa_valid),
                f"anchor_valid_a{anchor_id}": bool(quality_row.anchor_valid),
                f"tof_rejected_reason_a{anchor_id}": str(quality_row.tof_rejected_reason),
                f"doa_rejected_reason_a{anchor_id}": str(quality_row.doa_rejected_reason),
                f"anchor_rejected_reason_a{anchor_id}": str(quality_row.rejected_reason),
            }
        )
    row.update(obs_diag)
    row.update(quality_diag)
    row.update(anchor_wide)
    row.update(
        {
            "range_error_mean_m": float(module_tof_df["range_error_m"].mean()),
            "range_error_mean_raw_m": float(module_tof_df["range_error_raw_m"].mean()),
            "range_error_mean_corrected_m": float(module_tof_df["range_error_m"].mean()),
            "range_bias_mean_m": float(module_tof_df["range_error_m"].mean()),
            "range_abs_error_mean_m": float(np.mean(np.abs(module_tof_df["range_error_m"].to_numpy(dtype=float)))),
            "range_rmse_m": float(np.sqrt(np.mean(np.square(module_tof_df["range_error_m"].to_numpy(dtype=float))))),
            "tof_offset_s": float(module_tof_df["tof_offset_s"].iloc[0]) if "tof_offset_s" in module_tof_df else effective_tof_offset_s(cfg),
            "tof_offset_samples": float(module_tof_df["tof_offset_samples"].iloc[0]) if "tof_offset_samples" in module_tof_df else effective_tof_offset_s(cfg) * cfg.fs,
            "pslr_mean": float(module_tof_df["pslr"].mean()),
            "doa_confidence_mean": float(module_doa_df["doa_confidence"].mean()),
        }
    )
    debug_packet = {
        "signals": signals,
        "source_sig": source_sig,
        "tag_pos": tag_pos,
        "module_tof_df": module_tof_df,
        "module_doa_df": module_doa_df,
        "fs": cfg.fs,
        "pslr_threshold": cfg.pslr_threshold,
        "doa_confidence_threshold": cfg.doa_confidence_threshold,
        "doa_peak_ratio_threshold": cfg.doa_peak_ratio_threshold,
        "doa_peak_margin_threshold": cfg.doa_peak_margin_threshold,
        "doa_entropy_threshold": cfg.doa_entropy_threshold,
        "doa_residual_threshold": cfg.doa_residual_threshold,
        "doa_mf_residual_threshold_us": cfg.doa_mf_residual_threshold_us,
        "doa_top2_residual_ratio_threshold": cfg.doa_top2_residual_ratio_threshold,
        "doa_topk_std_threshold_deg": cfg.doa_topk_std_threshold_deg,
        "doa_min_mic_count": cfg.doa_min_mic_count,
        "range_residual_threshold": cfg.range_residual_threshold,
    }
    return row, module_tof_df, module_doa_df, debug_packet


def plot_tracking_outputs(out_dir: Path, df: pd.DataFrame, module_centers: np.ndarray) -> None:
    """生成tracking5 summary图。"""
    fig, ax = plt.subplots(figsize=(7, 5.5))
    ax.plot(df["x_true"], df["y_true"], "-k", label="true")
    ax.plot(df["x_est_tof"], df["y_est_tof"], ".-", label="TOF-only")
    ax.plot(df["x_est_doa"], df["y_est_doa"], ".-", label="DOA-only")
    ax.plot(df["x_est_tof_doa"], df["y_est_tof_doa"], ".-", label="TOF+DOA")
    if "x_est_ekf" in df and df["x_est_ekf"].notna().any():
        ax.plot(df["x_est_ekf"], df["y_est_ekf"], ".-", label="EKF")
    ax.scatter(module_centers[:, 0], module_centers[:, 1], marker="s", c="tab:orange", label="anchors")
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("tracking5 trajectory")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "tracking_trajectory.png", dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(df["time_s"], df["tof_only_error_m"], label="TOF-only")
    ax.plot(df["time_s"], df["doa_only_error_m"], label="DOA-only")
    main_error_col = "main_error_m" if "main_error_m" in df else "tof_doa_error_m"
    ax.plot(df["time_s"], df[main_error_col], label="selected main method")
    if "ekf_error_m" in df and df["ekf_error_m"].notna().any():
        ax.plot(df["time_s"], df["ekf_error_m"], label="EKF")
    ax.set_xlabel("time [s]")
    ax.set_ylabel("error [m]")
    ax.set_title("tracking error vs time")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "tracking_error_vs_time.png", dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(module_centers[:, 0], module_centers[:, 1], marker="s", s=100, label="anchors")
    for idx, (x, y) in enumerate(module_centers[:, :2]):
        ax.text(x + 0.05, y + 0.05, f"A{idx}")
    ax.plot(df["x_true"], df["y_true"], "-k", label="tag path")
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("anchor layout")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "anchor_layout.png", dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(df[main_error_col].dropna(), bins=min(20, max(3, len(df))), alpha=0.85)
    ax.set_xlabel("selected main method error [m]")
    ax.set_ylabel("count")
    ax.set_title("tracking error histogram")
    fig.tight_layout()
    fig.savefig(out_dir / "error_histogram.png", dpi=180)
    plt.close(fig)

    lost_rate = float((df["valid_anchor_count"] < 3).mean())
    fig, ax = plt.subplots(figsize=(5, 4))
    ax.bar(["lost frames"], [lost_rate])
    ax.set_ylim(0, 1)
    ax.set_ylabel("rate")
    ax.set_title("lost frame rate summary")
    fig.tight_layout()
    fig.savefig(out_dir / "lost_frame_rate_summary.png", dpi=180)
    plt.close(fig)


def finite_series(df: pd.DataFrame, col: str) -> pd.Series:
    """Return finite numeric values for a CSV column."""
    if col not in df:
        return pd.Series(dtype=float)
    values = pd.to_numeric(df[col], errors="coerce")
    return values[np.isfinite(values)]


def series_stats(values: pd.Series) -> dict[str, float]:
    """Compute compact tracking stability statistics."""
    if values.empty:
        return {"mean": np.nan, "std": np.nan, "median": np.nan, "p90": np.nan, "p95": np.nan, "p99": np.nan, "max": np.nan}
    return {
        "mean": float(values.mean()),
        "std": float(values.std(ddof=0)),
        "median": float(values.median()),
        "p90": float(values.quantile(0.90)),
        "p95": float(values.quantile(0.95)),
        "p99": float(values.quantile(0.99)),
        "max": float(values.max()),
    }


def tracking_jump_count(df: pd.DataFrame, threshold_m: float) -> int:
    """Count frame-to-frame jumps in raw TOF+DOA estimates."""
    if not {"x_est_raw", "y_est_raw"}.issubset(df.columns) or len(df) < 2:
        return 0
    xy = df[["x_est_raw", "y_est_raw"]].to_numpy(dtype=float)
    valid = np.all(np.isfinite(xy), axis=1)
    jumps = 0
    for idx in range(1, len(xy)):
        if valid[idx] and valid[idx - 1]:
            jumps += int(np.linalg.norm(xy[idx] - xy[idx - 1]) > threshold_m)
    return jumps


def write_tracking5_summary_outputs(out_dir: Path, df: pd.DataFrame, args: argparse.Namespace) -> None:
    """Write stability and ablation summary CSVs for tracking5 runs."""
    raw_stats = series_stats(finite_series(df, "raw_error_m"))
    ekf_stats = series_stats(finite_series(df, "ekf_error_m"))
    valid_distribution = ""
    if "valid_anchor_count" in df:
        counts = df["valid_anchor_count"].value_counts(dropna=False).sort_index()
        valid_distribution = ";".join(f"{int(k)}:{int(v)}" for k, v in counts.items() if np.isfinite(k))

    accepted_update_rate = np.nan
    if "accepted_update" in df:
        accepted_update_rate = float(df["accepted_update"].astype(bool).mean())
    jump_threshold_m = float(getattr(args, "jump_threshold", 0.5))
    jump_count = tracking_jump_count(df, jump_threshold_m)

    summary = {
        "frame_count": int(len(df)),
        "raw_error_m_mean": raw_stats["mean"],
        "raw_error_m_std": raw_stats["std"],
        "raw_error_m_median": raw_stats["median"],
        "raw_error_m_p90": raw_stats["p90"],
        "raw_error_m_p95": raw_stats["p95"],
        "raw_error_m_p99": raw_stats["p99"],
        "raw_error_m_max": raw_stats["max"],
        "ekf_error_m_mean": ekf_stats["mean"],
        "ekf_error_m_std": ekf_stats["std"],
        "ekf_error_m_median": ekf_stats["median"],
        "ekf_error_m_p90": ekf_stats["p90"],
        "ekf_error_m_p95": ekf_stats["p95"],
        "ekf_error_m_p99": ekf_stats["p99"],
        "ekf_error_m_max": ekf_stats["max"],
        "range_abs_error_mean_m": float(finite_series(df, "range_abs_error_mean_m").mean()) if not finite_series(df, "range_abs_error_mean_m").empty else np.nan,
        "azimuth_error_mean_deg": float(finite_series(df, "azimuth_error_mean_deg").mean()) if not finite_series(df, "azimuth_error_mean_deg").empty else np.nan,
        "valid_range_anchor_count_mean": float(finite_series(df, "valid_range_anchor_count").mean()) if not finite_series(df, "valid_range_anchor_count").empty else np.nan,
        "valid_doa_anchor_count_mean": float(finite_series(df, "valid_doa_anchor_count").mean()) if not finite_series(df, "valid_doa_anchor_count").empty else np.nan,
        "valid_anchor_count_distribution": valid_distribution,
        "accepted_update_rate": accepted_update_rate,
        "jump_count": int(jump_count),
        "jump_threshold_m": jump_threshold_m,
    }
    pd.DataFrame([summary]).to_csv(out_dir / "tracking_summary.csv", index=False)

    ablation = {
        "method_name": f"tracking5_{args.tof_peak_mode}_{args.doa_mode}_{args.doa_steering_model}",
        "tof_peak_mode": args.tof_peak_mode,
        "doa_mode": args.doa_mode,
        "doa_steering_model": args.doa_steering_model,
        "tof_offset_samples": float(args.tof_offset_samples) if args.tof_offset_samples is not None else float(args.tof_offset_s * 192000.0),
        "range_abs_error_mean_m": summary["range_abs_error_mean_m"],
        "azimuth_error_mean_deg": summary["azimuth_error_mean_deg"],
        "raw_error_mean_m": raw_stats["mean"],
        "raw_error_95_m": raw_stats["p95"],
        "valid_anchor_count_mean": float(finite_series(df, "valid_anchor_count").mean()) if not finite_series(df, "valid_anchor_count").empty else np.nan,
    }
    pd.DataFrame([ablation]).to_csv(out_dir / "ablation_summary.csv", index=False)


def select_debug_frame_ids(df: pd.DataFrame) -> list[int]:
    """自动选择tracking5诊断帧：最小/最大/中位误差和轨迹角点附近帧。"""
    frame_ids: set[int] = set()
    if df.empty or "raw_error_m" not in df:
        return []
    valid = df[np.isfinite(df["raw_error_m"])].copy()
    if valid.empty:
        return []
    frame_ids.add(int(valid.loc[valid["raw_error_m"].idxmin(), "frame_id"]))
    frame_ids.add(int(valid.loc[valid["raw_error_m"].idxmax(), "frame_id"]))
    median_error = float(valid["raw_error_m"].median())
    median_idx = (valid["raw_error_m"] - median_error).abs().idxmin()
    frame_ids.add(int(valid.loc[median_idx, "frame_id"]))

    true_xy = df[["x_true", "y_true"]].to_numpy(dtype=float)
    corners = np.array(
        [
            [np.nanmin(true_xy[:, 0]), np.nanmin(true_xy[:, 1])],
            [np.nanmax(true_xy[:, 0]), np.nanmin(true_xy[:, 1])],
            [np.nanmax(true_xy[:, 0]), np.nanmax(true_xy[:, 1])],
            [np.nanmin(true_xy[:, 0]), np.nanmax(true_xy[:, 1])],
        ],
        dtype=float,
    )
    for corner in corners:
        distances = np.linalg.norm(true_xy - corner[None, :], axis=1)
        frame_ids.add(int(df.iloc[int(np.nanargmin(distances))]["frame_id"]))
    return sorted(frame_ids)


def plot_debug_matched_filter(
    out_path: Path,
    signals: np.ndarray,
    source_sig: np.ndarray,
    mic_to_module: np.ndarray,
    anchor_id: int,
    fs: int,
    quality_row: pd.Series,
) -> None:
    """保存单anchor平均matched-filter相关曲线诊断图。"""
    mic_idx = np.flatnonzero(mic_to_module == anchor_id)
    lag_axis = None
    corr_parts = []
    for idx in mic_idx:
        result = matched_filter_toa(signals[idx], source_sig, fs)
        if lag_axis is None:
            lag_axis = result["lag_axis"]
        corr = result["correlation"]
        assert isinstance(corr, np.ndarray)
        corr_parts.append(np.abs(corr))
    if lag_axis is None or not corr_parts:
        return
    assert isinstance(lag_axis, np.ndarray)
    mean_corr = np.mean(np.vstack(corr_parts), axis=0)
    peak_time_s = float(quality_row["peak_time_s"])
    true_toa_s = float(quality_row["true_toa_s"])
    true_range_m = float(quality_row["true_range_m"])
    first_range_m = float(quality_row["range_first_m"])
    global_range_m = float(quality_row["range_global_m"])
    selected_range_m = float(quality_row["range_corrected_m"])
    first_toa_s = first_range_m / SPEED_OF_SOUND if np.isfinite(first_range_m) else np.nan
    global_toa_s = global_range_m / SPEED_OF_SOUND if np.isfinite(global_range_m) else np.nan
    selected_toa_s = selected_range_m / SPEED_OF_SOUND if np.isfinite(selected_range_m) else np.nan
    peak_value = float(np.nanmax(mean_corr)) if mean_corr.size else np.nan
    first_candidate_s = np.nan
    if np.isfinite(peak_value) and peak_value > 0:
        valid_idx = np.flatnonzero((lag_axis >= 0.0) & (mean_corr >= 0.5 * peak_value))
        if valid_idx.size:
            first_candidate_s = float(lag_axis[int(valid_idx[0])])

    fig, ax = plt.subplots(figsize=(9, 4.8))
    ax.plot(lag_axis * 1e3, mean_corr, lw=1.0, label="matched-filter correlation")
    if np.isfinite(true_toa_s):
        ax.axvline(true_toa_s * 1e3, color="tab:green", lw=1.4, label=f"true TOA / range={true_range_m:.3f} m")
    if np.isfinite(first_toa_s):
        ax.axvline(first_toa_s * 1e3, color="tab:purple", lw=1.2, ls="--", label=f"first peak / range={first_range_m:.3f} m")
    if np.isfinite(global_toa_s):
        ax.axvline(global_toa_s * 1e3, color="tab:orange", lw=1.2, ls=":", label=f"global peak / range={global_range_m:.3f} m")
    if np.isfinite(selected_toa_s):
        ax.axvline(selected_toa_s * 1e3, color="tab:red", lw=1.4, label=f"selected {quality_row['selected_peak_type']} / range={selected_range_m:.3f} m")
    if np.isfinite(first_candidate_s):
        ax.axvline(first_candidate_s * 1e3, color="tab:purple", lw=1.2, ls="--", label="first-arrival candidate")
    text = (
        f"global PSLR={float(quality_row['pslr']):.2f} dB\n"
        f"selected PSLR={float(quality_row['selected_pslr']):.2f} dB\n"
        f"first/global={float(quality_row['first_peak_ratio']):.2f}\n"
        f"range residual={float(quality_row['range_error_m']):.3f} m\n"
        f"selected={quality_row['selected_peak_type']}\n"
        f"tof_valid={bool(quality_row['tof_valid'])}\n"
        f"doa_valid={bool(quality_row['doa_valid'])}\n"
        f"anchor_valid={bool(quality_row['anchor_valid'])}\n"
        f"rejected={quality_row['rejected_reason']}"
    )
    ax.text(0.99, 0.96, text, transform=ax.transAxes, ha="right", va="top", fontsize=9, bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "0.7"})
    ax.set_xlabel("lag [ms]")
    ax.set_ylabel("mean |correlation|")
    ax.set_title(f"Frame {int(quality_row['frame_id'])} anchor {anchor_id} matched filter")
    ax.legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_debug_doa_response(
    out_path: Path,
    signals: np.ndarray,
    source_sig: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    module_centers: np.ndarray,
    source_pos: np.ndarray,
    anchor_id: int,
    fs: int,
    quality_row: pd.Series,
) -> None:
    """保存单anchor DOA response诊断图。"""
    mic_idx = np.flatnonzero(mic_to_module == anchor_id)
    local_signals_full = signals[mic_idx]
    local_positions = mic_positions[:, mic_idx]
    range_est = float(quality_row["range_corrected_m"])
    steering_model = str(quality_row.get("doa_steering_model", "spherical"))

    def gcc_curve(input_signals: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
        pair_data, _ = compute_gcc_pairs(input_signals, local_positions, source_pos, fs)
        if steering_model == "spherical":
            return doa_range_conditioned_search(pair_data, local_positions, module_centers[anchor_id], range_est)
        return doa_grid_search(pair_data, local_positions, module_centers[anchor_id])

    full_angle, full_response, full_est, full_conf = gcc_curve(local_signals_full)

    center_toa = float(quality_row["peak_time_s"]) if "peak_time_s" in quality_row and np.isfinite(quality_row["peak_time_s"]) else np.nan
    if str(quality_row.get("doa_window_mode", "selected_toa")) == "first_peak" and np.isfinite(quality_row.get("range_first_m", np.nan)):
        center_toa = float(quality_row["range_first_m"]) / SPEED_OF_SOUND
    elif str(quality_row.get("doa_window_mode", "selected_toa")) == "global_peak" and np.isfinite(quality_row.get("range_global_m", np.nan)):
        center_toa = float(quality_row["range_global_m"]) / SPEED_OF_SOUND

    gated_signals = local_signals_full
    if np.isfinite(center_toa):
        half = int(round((float(quality_row.get("doa_window_ms", 0.3)) / 1e3) * fs))
        center_sample = int(round(center_toa * fs))
        start = max(0, center_sample - half)
        stop = min(local_signals_full.shape[1], center_sample + half + 1)
        if stop > start + 8:
            gated_signals = local_signals_full[:, start:stop]
    gated_angle, gated_response, gated_est, gated_conf = gcc_curve(gated_signals)

    mf_angle = np.arange(0.0, 360.0, 1.0)
    mf_response = np.zeros_like(mf_angle)
    mf_est = np.nan
    mf_conf = 0.0
    if np.isfinite(center_toa):
        peak_times = extract_mf_peak_times(local_signals_full, source_sig, fs, center_toa, float(quality_row.get("doa_window_ms", 0.3)))
        mf_angle, mf_response, mf_est, mf_conf = doa_from_peak_times(peak_times, local_positions, module_centers[anchor_id], range_est, steering_model)

    true_az = true_azimuth_deg(source_pos, module_centers[anchor_id])

    fig, ax = plt.subplots(figsize=(9, 4.8))
    ax.plot(full_angle, full_response / (np.nanmax(full_response) + 1e-12), lw=1.0, label=f"full est={full_est:.1f}")
    ax.plot(gated_angle, gated_response / (np.nanmax(gated_response) + 1e-12), lw=1.0, label=f"gated est={gated_est:.1f}")
    if np.any(mf_response):
        ax.plot(mf_angle, mf_response / (np.nanmax(mf_response) + 1e-12), lw=1.0, label=f"mf_peak est={mf_est:.1f}")
    ax.axvline(true_az, color="tab:green", lw=1.4, label=f"true azimuth={true_az:.1f} deg")
    for est, color, name in [(full_est, "tab:blue", "full"), (gated_est, "tab:red", "gated"), (mf_est, "tab:purple", "mf")]:
        if np.isfinite(est):
            ax.axvline(est, color=color, lw=1.0, ls="--", alpha=0.8)
    selected = str(quality_row.get("doa_selected_method", ""))
    selected_error = float(quality_row["azimuth_error_deg"])
    text = (
        f"selected={selected}, err={selected_error:.2f} deg\n"
        f"full err={float(quality_row['azimuth_error_full_deg']):.2f}\n"
        f"gated err={float(quality_row['azimuth_error_gated_deg']):.2f}\n"
        f"mf err={float(quality_row['azimuth_error_mf_peak_deg']):.2f}\n"
        f"ratio={float(quality_row['doa_peak_ratio']):.3f}, margin={float(quality_row['doa_peak_margin']):.3g}\n"
        f"entropy={float(quality_row['doa_response_entropy']):.3f}"
    )
    ax.text(0.99, 0.96, text, transform=ax.transAxes, ha="right", va="top", fontsize=9, bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "0.7"})
    ax.set_xlim(0, 359)
    ax.set_xlabel("azimuth [deg]")
    ax.set_ylabel("response")
    ax.set_title(f"Frame {int(quality_row['frame_id'])} anchor {anchor_id} DOA response")
    ax.legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_debug_frame_layout(out_path: Path, row: pd.Series, module_centers: np.ndarray, room_dim: tuple[float, float, float]) -> None:
    """保存tracking5 debug帧布局图。"""
    true_xy = np.array([row["x_true"], row["y_true"]], dtype=float)
    raw_xy = np.array([row["x_est_raw"], row["y_est_raw"]], dtype=float)
    pred_xy = np.array([row["x_pred"], row["y_pred"]], dtype=float)
    ekf_xy = np.array([row["x_est_ekf"], row["y_est_ekf"]], dtype=float)
    flags = str(row.get("anchor_valid_flags", "")).split(",")

    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    for idx, center in enumerate(module_centers[:, :2]):
        valid = idx < len(flags) and flags[idx] == "1"
        color = "tab:orange" if valid else "0.65"
        linestyle = "-" if valid else "--"
        ax.plot([center[0], true_xy[0]], [center[1], true_xy[1]], color=color, ls=linestyle, lw=1.2)
        ax.scatter(center[0], center[1], marker="s", s=90, color=color)
        ax.text(center[0] + 0.04, center[1] + 0.04, f"A{idx}")
    ax.scatter(true_xy[0], true_xy[1], c="k", s=70, label="true tag")
    if np.all(np.isfinite(raw_xy)):
        ax.scatter(raw_xy[0], raw_xy[1], c="tab:red", marker="x", s=80, label="raw TOF+DOA")
    if np.all(np.isfinite(pred_xy)):
        ax.scatter(pred_xy[0], pred_xy[1], c="tab:purple", marker="^", s=70, label="EKF prediction")
    if np.all(np.isfinite(ekf_xy)):
        ax.scatter(ekf_xy[0], ekf_xy[1], c="tab:blue", marker="o", s=55, label="EKF estimate")
    ax.set_xlim(0, room_dim[0])
    ax.set_ylim(0, room_dim[1])
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title(f"Debug frame {int(row['frame_id'])} layout")
    ax.legend(loc="best", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def write_tracking5_anchor_debug_outputs(
    out_dir: Path,
    df: pd.DataFrame,
    debug_packets: dict[int, dict[str, object]],
    module_centers: np.ndarray,
    mic_positions: np.ndarray,
    mic_to_module: np.ndarray,
    args: argparse.Namespace,
) -> None:
    """输出tracking5逐anchor诊断表和图。"""
    if not debug_packets:
        return
    frame_ids: set[int] = set(parse_int_list(args.debug_frame_ids)) if args.debug_frame_ids else set()
    if args.auto_select_debug_frames:
        frame_ids.update(select_debug_frame_ids(df))
    frame_ids = {frame_id for frame_id in frame_ids if frame_id in debug_packets}
    if not frame_ids:
        return

    table_parts = []
    for frame_id in sorted(frame_ids):
        packet = debug_packets[frame_id]
        row = df.loc[df["frame_id"] == frame_id].iloc[0]
        quality = build_anchor_quality_table(
            module_centers,
            packet["module_tof_df"],
            packet["module_doa_df"],
            np.array([row["x_est_raw"], row["y_est_raw"]], dtype=float),
            int(packet["fs"]),
            packet["pslr_threshold"],
            packet["doa_confidence_threshold"],
            packet["doa_peak_ratio_threshold"],
            packet["doa_peak_margin_threshold"],
            packet["doa_entropy_threshold"],
            packet["doa_residual_threshold"],
            packet["doa_mf_residual_threshold_us"],
            packet["doa_top2_residual_ratio_threshold"],
            packet["doa_topk_std_threshold_deg"],
            packet["doa_min_mic_count"],
            packet["range_residual_threshold"],
        )
        quality.insert(0, "frame_id", frame_id)
        quality["valid_range_anchor_count"] = int(quality["tof_valid"].sum())
        quality["valid_doa_anchor_count"] = int(quality["doa_valid"].sum())
        quality["valid_both_anchor_count"] = int(quality["anchor_valid"].sum())
        table_parts.append(quality)
        plot_debug_frame_layout(out_dir / f"debug_frame_{frame_id}_layout.png", row, module_centers, args.room_dim)
        for anchor_id in range(module_centers.shape[0]):
            quality_row = quality.loc[quality["anchor_id"] == anchor_id].iloc[0]
            plot_debug_matched_filter(
                out_dir / f"debug_frame_{frame_id}_anchor_{anchor_id}_matched_filter.png",
                packet["signals"],
                packet["source_sig"],
                mic_to_module,
                anchor_id,
                int(packet["fs"]),
                quality_row,
            )
            plot_debug_doa_response(
                out_dir / f"debug_frame_{frame_id}_anchor_{anchor_id}_doa_response.png",
                packet["signals"],
                packet["source_sig"],
                mic_positions,
                mic_to_module,
                module_centers,
                packet["tag_pos"],
                anchor_id,
                int(packet["fs"]),
                quality_row,
            )
    pd.concat(table_parts, ignore_index=True).to_csv(out_dir / "debug_anchor_table.csv", index=False)


def tracking5_run_config(
    args: argparse.Namespace,
    total_frames: int,
    fs: int,
    duration: float,
    run_metadata: dict[str, object],
    module_centers: np.ndarray,
) -> dict[str, object]:
    """Return run-level tracking5 configuration for CSV rows and JSON metadata."""
    tof_offset_samples = float(args.tof_offset_samples) if args.tof_offset_samples is not None else float(args.tof_offset_s * fs)
    speed_stats = estimate_tracking_speed_stats(args.trajectory, args.trajectory_duration, args.tracking_rate, total_frames, module_centers, args.tag_speed)
    config = {
        "run_id": run_metadata["run_id"],
        "run_datetime": run_metadata["run_datetime"],
        "datetime": run_metadata["datetime"],
        "code_version": run_metadata["code_version"],
        "git_commit": run_metadata["git_commit"],
        "git_commit_hash": run_metadata["git_commit_hash"],
        "git_commit_short": run_metadata["git_commit_short"],
        "git_dirty": run_metadata["git_dirty"],
        "python_version": run_metadata["python_version"],
        "command_line": run_metadata["command_line"],
        "mode": "tracking5",
        "trajectory": args.trajectory,
        "trajectory_duration": float(args.trajectory_duration),
        "tracking_rate": float(args.tracking_rate),
        "max_frames": int(args.max_frames) if args.max_frames is not None else None,
        "total_frames": int(total_frames),
        "anchor_layout": args.anchor_layout,
        "anchor_size_x_m": float(args.anchor_size[0]),
        "anchor_size_y_m": float(args.anchor_size[1]),
        "tag_speed": float(args.tag_speed),
        "trajectory_speed_control": "trajectory_duration" if args.trajectory_duration > 0 else "tag_speed",
        **speed_stats,
        "rt60": float(args.rt60),
        "snr_db": float(args.snr_db),
        "noise_type": args.noise_type,
        "tof_peak_mode": args.tof_peak_mode,
        "tof_offset_s": float(args.tof_offset_s),
        "tof_offset_samples": tof_offset_samples,
        "auto_tof_offset": bool(args.auto_tof_offset),
        "doa_mode": args.doa_mode,
        "doa_window_ms": float(args.doa_window_ms),
        "doa_window_mode": args.doa_window_mode,
        "doa_steering_model": args.doa_steering_model,
        "lambda_doa": float(args.lambda_doa),
        "use_ekf": bool(args.use_ekf),
        "gate_threshold": float(args.gate_threshold),
        "algorithm_version": args.algorithm_version,
        "main_method": args.main_method,
        "fs": int(fs),
        "duration": float(duration),
        "chirp_f_low_hz": 23000.0,
        "chirp_f_high_hz": 27000.0,
        "chirp_frequency_band_hz": "23000-27000",
        "random_seed": int(args.seed),
        "listen_window": float(args.listen_window),
        "tof_search_margin_m": float(args.tof_search_margin_m),
        "tof_first_peak_threshold": float(args.tof_first_peak_threshold),
        "pslr_threshold": float(args.pslr_threshold),
        "doa_confidence_threshold": float(args.doa_confidence_threshold),
        "doa_peak_ratio_threshold": float(args.doa_peak_ratio_threshold),
        "doa_peak_margin_threshold": float(args.doa_peak_margin_threshold),
        "doa_entropy_threshold": None if args.doa_entropy_threshold is None else float(args.doa_entropy_threshold),
        "doa_residual_threshold": float(args.doa_residual_threshold),
        "doa_mf_residual_threshold_us": float(args.doa_mf_residual_threshold_us),
        "doa_top2_residual_ratio_threshold": float(args.doa_top2_residual_ratio_threshold),
        "doa_topk_std_threshold_deg": float(args.doa_topk_std_threshold_deg),
        "doa_min_mic_count": int(args.doa_min_mic_count),
        "range_residual_threshold": float(args.range_residual_threshold),
    }
    config["argv"] = run_metadata["argv"]
    config["args"] = run_metadata["args"]
    config["key_algorithm_config"] = {
        "algorithm_version": config["algorithm_version"],
        "tof_peak_mode": config["tof_peak_mode"],
        "tof_offset_samples": config["tof_offset_samples"],
        "doa_mode": config["doa_mode"],
        "doa_steering_model": config["doa_steering_model"],
        "lambda_doa": config["lambda_doa"],
        "use_ekf": config["use_ekf"],
        "main_method": config["main_method"],
        "fs": config["fs"],
        "chirp_f_low_hz": config["chirp_f_low_hz"],
        "chirp_f_high_hz": config["chirp_f_high_hz"],
        "noise_type": config["noise_type"],
        "rt60": config["rt60"],
        "snr_db": config["snr_db"],
    }
    return config


def run_tracking5(args: argparse.Namespace) -> None:
    """tracking5: 4个固定anchor接收1个移动tag的主动超声chirp。"""
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    partial_path = out_dir / "results_partial.csv"
    if partial_path.exists():
        partial_path.unlink()

    module_centers, mic_positions, mic_to_module = make_tracking5_geometry(args.room_dim, args.anchor_size, 0.02)
    fs = 192000
    duration = 0.05
    total_frames = max(1, int(round(args.trajectory_duration * args.tracking_rate)))
    if args.max_frames is not None:
        total_frames = min(total_frames, args.max_frames)
    run_metadata = make_run_metadata(args)
    run_config = tracking5_run_config(args, total_frames, fs, duration, run_metadata, module_centers)
    with (out_dir / "run_config.json").open("w", encoding="utf-8") as f:
        json.dump(run_config, f, indent=2, ensure_ascii=False)
    dt = 1.0 / args.tracking_rate
    base = config_from_args(args)
    rows = []
    ekf = None
    previous_raw_xy = np.array([np.nan, np.nan], dtype=float)
    ekf_velocity_initialized = False
    debug_packets: dict[int, dict[str, object]] = {}
    start = time.perf_counter()

    for frame_id in range(total_frames):
        frame_start = time.perf_counter()
        time_s = frame_id * dt
        tag_pos = tracking_position(args.trajectory, time_s, args.trajectory_duration, module_centers, args.tag_speed)
        velocity_true = tracking_velocity(args.trajectory, time_s, args.trajectory_duration, module_centers, args.tag_speed, dt)
        speed_true = float(np.linalg.norm(velocity_true[:2]))
        motion_during_tof_m = np.nan
        doppler_shift_est_hz = ((23000.0 + 27000.0) * 0.5) * speed_true / SPEED_OF_SOUND
        geom_diag = anchor_geometry_diagnostics(module_centers, tag_pos[:2])
        region = "inside" if geom_diag["target_inside_anchor_box"] else "outside"
        if args.progress_every <= 1 or frame_id == 0 or (frame_id + 1) % args.progress_every == 0:
            print(f"[tracking5] frame {frame_id + 1}/{total_frames} | t={time_s:.3f}s | x={tag_pos[0]:.3f} y={tag_pos[1]:.3f} region={region}", flush=True)

        cfg = replace(
            base,
            room_dim=args.room_dim,
            array_geometry="four_ring9",
            mic_spacing=0.02,
            module_layout=args.anchor_size,
            fs=fs,
            duration=duration,
            source_signal="ultrasonic_chirp",
            f_low=23000.0,
            f_high=27000.0,
            source_pos=tuple(tag_pos),
            array_center=tuple(np.mean(module_centers, axis=0)),
            seed=base.seed + frame_id,
            listen_window=args.listen_window,
        )
        row, _module_tof_df, _module_doa_df, debug_packet = run_tracking5_frame(cfg, module_centers, mic_positions, mic_to_module, tag_pos)
        selected_ranges = [float(row.get(f"range_selected_a{anchor_id}", np.nan)) for anchor_id in range(module_centers.shape[0])]
        selected_range_mean = float(np.nanmean(selected_ranges)) if np.any(np.isfinite(selected_ranges)) else np.nan
        motion_during_tof_m = speed_true * selected_range_mean / SPEED_OF_SOUND if np.isfinite(selected_range_mean) else np.nan
        if args.debug_anchor_plots:
            debug_packets[frame_id] = debug_packet
        meas_xy = np.array([row["x_est_raw"], row["y_est_raw"]], dtype=float)
        # EKF 是主结果之后的可选平滑器：它读取 row 里的 raw/main 方法输出，但不反向修改这些主字段。
        if args.use_ekf:
            if ekf is None:
                init_xy = meas_xy if np.all(np.isfinite(meas_xy)) else tag_pos[:2]
                ekf = ConstantVelocityEKF(init_xy, dt)
                ekf_diag = {
                    "x_pred": float(init_xy[0]),
                    "y_pred": float(init_xy[1]),
                    "x_est_ekf": float(init_xy[0]),
                    "y_est_ekf": float(init_xy[1]),
                    "innovation_m": 0.0,
                    "accepted_update": True,
                    "ekf_initialized": True,
                    "ekf_used_measurement": bool(np.all(np.isfinite(meas_xy))),
                    "ekf_update_source": "initial_raw_measurement",
                    "ekf_rejected_reason": "none",
                }
            else:
                if not ekf_velocity_initialized and np.all(np.isfinite(previous_raw_xy)) and np.all(np.isfinite(meas_xy)):
                    # Keep the initial velocity at zero for now. Sparse rectangle samples
                    # can look like discontinuous jumps, and a bad finite difference makes
                    # the EKF worse than the raw millimeter-level measurements.
                    ekf_velocity_initialized = True
                ekf_policy = tracking5_ekf_measurement_policy(row, args.gate_threshold)
                ekf_diag = ekf.update(
                    meas_xy,
                    float(ekf_policy["innovation_gate_m"]),
                    float(ekf_policy["measurement_std_m"]),
                    bool(ekf_policy["allow_update"]),
                    str(ekf_policy["reject_reason"]),
                    str(ekf_policy["update_source"]),
                )
            ekf_xy = np.array([ekf_diag["x_est_ekf"], ekf_diag["y_est_ekf"]], dtype=float)
            ekf_error = float(np.linalg.norm(ekf_xy - tag_pos[:2])) if np.all(np.isfinite(ekf_xy)) else np.nan
        else:
            ekf_xy = np.array([np.nan, np.nan])
            ekf_error = np.nan
            ekf_diag = {
                "x_pred": np.nan,
                "y_pred": np.nan,
                "x_est_ekf": np.nan,
                "y_est_ekf": np.nan,
                "innovation_m": np.nan,
                "accepted_update": False,
                "ekf_initialized": False,
                "ekf_used_measurement": False,
                "ekf_update_source": "ekf_disabled",
                "ekf_rejected_reason": "ekf_disabled",
            }
        raw_minus_ekf = float(np.linalg.norm(meas_xy - ekf_xy)) if np.all(np.isfinite(meas_xy)) and np.all(np.isfinite(ekf_xy)) else np.nan
        row["bearing_used_in_ekf"] = str(ekf_diag["ekf_update_source"]) in {"range_bearing_validated", "range_bearing_all"}
        row.update(
            {
                # 下面这些字段是逐帧 results.csv 的核心主结果字段。
                # raw_error_m / main_error_m / selected_method_error_m 是当前真实主结果；
                # tof_doa_error_m 仅为旧字段别名，便于历史脚本继续读取。
                "frame_id": frame_id,
                "time_s": time_s,
                "x_true": float(tag_pos[0]),
                "y_true": float(tag_pos[1]),
                "vx_true_mps": float(velocity_true[0]),
                "vy_true_mps": float(velocity_true[1]),
                "speed_true_mps": speed_true,
                "speed_max_mps": float(run_config.get("speed_true_max_mps", speed_true)),
                "speed_mean_mps": float(run_config.get("speed_true_mean_mps", speed_true)),
                "mach_number": speed_true / SPEED_OF_SOUND,
                "motion_during_tof_m": motion_during_tof_m,
                "doppler_shift_est_hz": doppler_shift_est_hz,
                "x_pred": float(ekf_diag["x_pred"]),
                "y_pred": float(ekf_diag["y_pred"]),
                "x_est_ekf": float(ekf_diag["x_est_ekf"]),
                "y_est_ekf": float(ekf_diag["y_est_ekf"]),
                "ekf_error_m": ekf_error,
                "innovation_m": float(ekf_diag["innovation_m"]) if np.isfinite(ekf_diag["innovation_m"]) else np.nan,
                "accepted_update": bool(ekf_diag["accepted_update"]),
                "ekf_initialized": bool(ekf_diag["ekf_initialized"]),
                "ekf_used_measurement": bool(ekf_diag["ekf_used_measurement"]),
                "ekf_update_source": str(ekf_diag["ekf_update_source"]),
                "ekf_rejected_reason": str(ekf_diag["ekf_rejected_reason"]),
                "raw_minus_ekf_m": raw_minus_ekf,
                "rt60": cfg.rt60,
                "snr_db": cfg.snr_db,
                "noise_type": cfg.noise_type,
                "seed": cfg.seed,
            }
        )
        actual_tof_offset_s = row.get("tof_offset_s", np.nan)
        actual_tof_offset_samples = row.get("tof_offset_samples", np.nan)
        row.update({key: value for key, value in run_config.items() if not isinstance(value, (dict, list, tuple))})
        row["tof_offset_s"] = actual_tof_offset_s
        row["tof_offset_samples"] = actual_tof_offset_samples
        row["seed"] = cfg.seed
        row.update(geom_diag)
        rows.append(row)
        previous_raw_xy = meas_xy.copy()
        pd.DataFrame([row]).to_csv(partial_path, mode="a", header=not partial_path.exists(), index=False)

        elapsed = time.perf_counter() - start
        eta = elapsed / (frame_id + 1) * (total_frames - frame_id - 1)
        if args.progress_every <= 1 or frame_id == total_frames - 1 or (frame_id + 1) % args.progress_every == 0:
            main_error = float(row.get("main_error_m", row.get("raw_error_m", np.nan)))
            print(
                f"elapsed_frame={time.perf_counter() - frame_start:.2f}s | elapsed_total={elapsed:.2f}s | eta={eta:.2f}s | main_error={main_error:.3f}m | main_method={row['main_method']} | raw_method={row['raw_method']}",
                flush=True,
            )

    df = pd.DataFrame(rows)
    if "accepted_update" in df:
        df["accepted_update_rate"] = float(df["accepted_update"].astype(bool).mean())
    column_order = [
        "run_id",
        "run_datetime",
        "datetime",
        "code_version",
        "git_commit_hash",
        "git_commit_short",
        "git_dirty",
        "python_version",
        "command_line",
        "mode",
        "trajectory",
        "trajectory_duration",
        "tracking_rate",
        "max_frames",
        "total_frames",
        "anchor_layout",
        "anchor_size_x_m",
        "anchor_size_y_m",
        "tag_speed",
        "trajectory_speed_control",
        "speed_true_mean_mps",
        "speed_true_max_mps",
        "rt60",
        "snr_db",
        "noise_type",
        "tof_peak_mode",
        "tof_offset_samples",
        "tof_offset_s",
        "auto_tof_offset",
        "doa_mode",
        "doa_window_ms",
        "doa_window_mode",
        "doa_steering_model",
        "lambda_doa",
        "use_ekf",
        "algorithm_version",
        "fs",
        "duration",
        "chirp_f_low_hz",
        "chirp_f_high_hz",
        "chirp_frequency_band_hz",
        "random_seed",
        "seed",
        "frame_id",
        "time_s",
        "x_true",
        "y_true",
        "vx_true_mps",
        "vy_true_mps",
        "speed_true_mps",
        "speed_max_mps",
        "speed_mean_mps",
        "mach_number",
        "motion_during_tof_m",
        "doppler_shift_est_hz",
        "main_method",
        "raw_method",
        "bearing_used_in_raw",
        "bearing_used_in_ekf",
        "range_bearing_validated_available",
        "x_est_range_only",
        "y_est_range_only",
        "range_only_error_m",
        "x_est_doa_only",
        "y_est_doa_only",
        "doa_only_error_m",
        "x_est_range_bearing_all",
        "y_est_range_bearing_all",
        "range_bearing_all_error_m",
        "x_est_range_bearing_validated",
        "y_est_range_bearing_validated",
        "range_bearing_validated_error_m",
        "x_est_raw",
        "y_est_raw",
        "raw_error_m",
        "main_error_m",
        "selected_method_error_m",
        "main_estimator_name",
        "selected_method_name",
        "x_est_tof",
        "y_est_tof",
        "tof_only_error_m",
        "x_est_doa",
        "y_est_doa",
        "x_est_tof_doa",
        "y_est_tof_doa",
        "tof_doa_error_m",
        "x_pred",
        "y_pred",
        "x_est_ekf",
        "y_est_ekf",
        "ekf_error_m",
        "ekf_initialized",
        "ekf_used_measurement",
        "ekf_update_source",
        "accepted_update",
        "accepted_update_rate",
        "innovation_m",
        "raw_minus_ekf_m",
        "ekf_rejected_reason",
        "valid_range_anchor_count",
        "valid_doa_anchor_count",
        "valid_both_anchor_count",
        "valid_anchor_count",
        "tof_valid_flags",
        "doa_valid_flags",
        "anchor_valid_flags",
        "rejected_range_anchor_count",
        "rejected_doa_anchor_count",
        "rejected_anchor_count",
        "rejected_reason",
        "range_residual_max_m",
        "doa_residual_max_deg",
        "doa_valid_mf_peak",
        "doa_mf_peak_time_residual",
        "doa_spherical_residual",
        "doa_top2_residual_ratio",
        "doa_topk_azimuth_std_deg",
        "doa_available_mic_count",
        "doa_gating_reason",
        "bearing_weight_used",
        "anchor_x_min",
        "anchor_x_max",
        "anchor_y_min",
        "anchor_y_max",
        "target_inside_anchor_box",
        "range_error_mean_m",
        "range_error_mean_raw_m",
        "range_error_mean_corrected_m",
        "range_bias_mean_m",
        "range_abs_error_mean_m",
        "range_rmse_m",
        "azimuth_error_mean_deg",
        "azimuth_error_max_deg",
        "pslr_mean",
        "doa_confidence_mean",
    ]
    remaining = [col for col in df.columns if col not in column_order]
    df = df[[col for col in column_order if col in df.columns] + remaining]
    df.to_csv(out_dir / "results.csv", index=False)
    plot_tracking_outputs(out_dir, df, module_centers)
    plot_anchor_target_layout(out_dir / "anchor_target_layout.png", module_centers, df[["x_true", "y_true"]].to_numpy(dtype=float), room_dim=args.room_dim)
    write_tracking5_summary_outputs(out_dir, df, args)
    if args.debug_anchor_plots:
        write_tracking5_anchor_debug_outputs(out_dir, df, debug_packets, module_centers, mic_positions, mic_to_module, args)


def clone_args(args: argparse.Namespace, **updates: object) -> argparse.Namespace:
    """Copy argparse namespace with selected overrides."""
    data = vars(args).copy()
    data.update(updates)
    return argparse.Namespace(**data)


def tracking5_batch_cases(args: argparse.Namespace) -> list[tuple[str, dict[str, object]]]:
    """Build predefined tracking5 batch cases."""
    base = {
        "trajectory": "rectangle",
        "trajectory_duration": 5.0,
        "tracking_rate": 10.0,
        "max_frames": int(args.batch_frames),
        "rt60": 0.35,
        "snr_db": 20.0,
        "noise_type": "awgn",
        "tof_peak_mode": "hybrid",
        "doa_mode": "mf_peak",
        "doa_steering_model": "spherical",
        "tof_offset_samples": -38.0,
        "use_ekf": True,
        "main_method": "range_only",
        "progress_every": max(1, int(args.progress_every)),
        "debug_anchor_plots": False,
        "auto_select_debug_frames": False,
    }
    cases: list[tuple[str, dict[str, object]]] = []
    requested = {args.batch_type} if args.batch_type != "all" else {"long", "speed", "trajectory", "environment", "noise"}
    if "long" in requested:
        cfg = base.copy()
        cfg.update({"max_frames": int(args.batch_long_frames), "trajectory_duration": max(5.0, int(args.batch_long_frames) / 10.0)})
        cases.append(("long_200frames", cfg))
    if "speed" in requested:
        for speed in [0.5, 1.5, 3.0]:
            cfg = base.copy()
            cfg.update({"tag_speed": speed, "trajectory_duration": 0.0})
            cases.append((f"speed_{speed:g}mps", cfg))
    if "trajectory" in requested:
        for trajectory in ["line", "rectangle", "s_curve"]:
            cfg = base.copy()
            cfg.update({"trajectory": trajectory})
            cases.append((f"trajectory_{trajectory}", cfg))
    if "environment" in requested:
        for rt60 in [0.15, 0.35, 0.50]:
            for snr_db in [30.0, 20.0, 10.0]:
                cfg = base.copy()
                cfg.update({"rt60": rt60, "snr_db": snr_db})
                cases.append((f"env_rt60_{rt60:g}_snr_{snr_db:g}", cfg))
    if "noise" in requested:
        for noise_type in ["awgn", "fan", "wind", "pump"]:
            cfg = base.copy()
            cfg.update({"noise_type": noise_type})
            cases.append((f"noise_{noise_type}", cfg))
    return cases


def run_tracking5_batch(args: argparse.Namespace) -> None:
    """Run reproducible tracking5 batch experiments into independent directories."""
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    cases = tracking5_batch_cases(args)
    summary_rows = []
    for idx, (case_name, updates) in enumerate(cases, start=1):
        case_out = root / case_name
        if (case_out / "results.csv").exists() and not args.overwrite:
            raise SystemExit(
                f"batch case already has results.csv: {case_out / 'results.csv'}\n"
                "请更换 --out/--batch-type，或显式传入 --overwrite。"
            )
        print(f"[tracking5_batch] case {idx}/{len(cases)} | {case_name}", flush=True)
        case_args = clone_args(args, mode="tracking5", out=str(case_out), **updates)
        run_tracking5(case_args)
        summary_path = case_out / "tracking_summary.csv"
        ablation_path = case_out / "ablation_summary.csv"
        row: dict[str, object] = {"case_name": case_name, "out_dir": str(case_out)}
        if summary_path.exists():
            row.update(pd.read_csv(summary_path).iloc[0].to_dict())
        if ablation_path.exists():
            ablation = pd.read_csv(ablation_path).iloc[0].to_dict()
            for key, value in ablation.items():
                row[f"ablation_{key}"] = value
        row.update({key: value for key, value in updates.items() if isinstance(value, (str, int, float, bool)) or value is None})
        summary_rows.append(row)
        pd.DataFrame(summary_rows).to_csv(root / "batch_summary_partial.csv", index=False)
    pd.DataFrame(summary_rows).to_csv(root / "batch_summary.csv", index=False)


def main() -> None:
    """主程序入口点。
    
    根据命令行参数选择执行单次模拟或参数扫描。
    """
    # 解析命令行参数
    args = build_parser().parse_args()
    protect_output_dir(args)
    
    if args.mode == "single":
        # 单次仿真模式：执行一个完整的房间模拟和声源定位
        summary = run_single(config_from_args(args), Path(args.out), make_plots=True)
        print("Single simulation complete")
        print(pd.Series(summary).to_string())
    elif args.mode == "sweep":
        # 扫描模式：遍历多个参数组合
        run_sweep(args)
        print(f"Sweep complete: {Path(args.out) / 'sweep_summary.csv'}")
    elif args.mode == "ring9_doa":
        run_ring9_doa_experiment(args)
        print("ring9_doa experiment complete: results/acoustic_simulation/current/ring9_doa/results.csv")
    elif args.mode == "tof_ranging":
        run_tof_ranging_experiment(args)
        print("tof_ranging experiment complete: results/acoustic_simulation/current/tof_ranging/results.csv")
    elif args.mode == "fusion4":
        run_fusion4_experiment(args)
        default_out = "results/acoustic_simulation/current/single"
        fusion_out = Path(args.out) if args.out != default_out else Path("results/acoustic_simulation/current/fusion4")
        print(f"fusion4 experiment complete: {fusion_out / 'results.csv'}")
    elif args.mode == "greenhouse_noise":
        run_greenhouse_noise_experiment(args)
        print("greenhouse_noise experiment complete: results/acoustic_simulation/current/greenhouse_noise/results.csv")
    elif args.mode == "tracking5":
        run_tracking5(args)
        print(f"tracking5 complete: {Path(args.out) / 'results.csv'}")
    elif args.mode == "tracking5_batch":
        run_tracking5_batch(args)
        print(f"tracking5_batch complete: {Path(args.out) / 'batch_summary.csv'}")


if __name__ == "__main__":
    main()
