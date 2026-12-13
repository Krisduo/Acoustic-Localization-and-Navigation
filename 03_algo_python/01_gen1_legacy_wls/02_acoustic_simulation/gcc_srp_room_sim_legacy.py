#!/usr/bin/env python3
"""房间声学模拟和GCC-PHAT及SRP-PHAT声源定位程序。

本程序使用pyroomacoustics库进行房间声学模拟和多通道信号生成。
GCC-PHAT（广义互相关-相位变换）和SRP-PHAT（Steered Response Power-相位变换）
算法已在此实现，可以直接检查和修改中间曲线和空间评分图。

主要功能：
  - 单次模拟模式：生成单个场景的房间模拟和声源定位
  - 扫描模式：遍历RT60和SNR参数组合，生成性能评估
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import matplotlib

# 设置matplotlib后端为非交互模式（用于无界面环境）
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.signal import chirp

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
    source_signal: str                             # 源信号类型: chirp/noise/speechlike


def parse_float_list(text: str) -> list[float]:
    """解析逗号分隔的浮点数字符串为列表。
    
    Args:
        text: 逗号分隔的数字字符串，如 "0.1,0.2,0.3"
    
    Returns:
        浮点数列表
    """
    return [float(x.strip()) for x in text.split(",") if x.strip()]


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


def make_array_geometry(geometry: str, center: tuple[float, float, float], spacing: float) -> np.ndarray:
    """生成麦克风阵列的三维坐标。
    
    Args:
        geometry: 阵列配置 (linear2/linear4/square4/cross5)
        center: 阵列中心位置 (x, y, z)
        spacing: 麦克风间距 [米]
    
    Returns:
        形状为(3, n_mics)的numpy数组，其中每列是一个麦克风的(x, y, z)坐标
    
    Notes:
        - linear2: 水平线性阵列，2个麦克风
        - linear4: 水平线性阵列，4个麦克风
        - square4: 正方形阵列，4个麦克风
        - cross5: 十字形阵列，5个麦克风（中心+上下左右）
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
    else:
        raise ValueError(f"unsupported array geometry: {geometry}")

    # 根据间距缩放偏移，然后平移到阵列中心
    coords = np.array(offsets, dtype=float) * spacing + np.array([[cx, cy, cz]])
    return coords.T  # 转置为(3, n_mics)的形状


def make_source_signal(kind: str, fs: int, duration: float, seed: int) -> np.ndarray:
    """生成声源信号。
    
    Args:
        kind: 信号类型 (chirp/noise/speechlike)
        fs: 采样率 [Hz]
        duration: 信号持续时间 [秒]
        seed: 随机数种子（对于随机信号）
    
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
    
    # 根据RT60和房间尺寸反算吸收系数和镜像源阶数
    absorption, max_order = pra.inverse_sabine(cfg.rt60, cfg.room_dim)
    
    # 混合仿真模式下限制镜像源阶数，加快计算
    if cfg.hybrid:
        max_order = min(max_order, 3)

    # 创建ShoeBox房间对象
    room = pra.ShoeBox(
        cfg.room_dim,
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
    room.add_source(cfg.source_pos, signal=source_signal)
    # 添加麦克风阵列
    room.add_microphone_array(mic_positions)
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


def compute_gcc_pairs(
    signals: np.ndarray,
    mic_positions: np.ndarray,
    source_pos: np.ndarray,
    fs: int,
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
    
    # 第一步：确定最大可能的时延
    max_distance = 0.0
    for i, j in combinations(range(mic_positions.shape[1]), 2):
        # 找到任意两个麦克风之间的最大距离
        max_distance = max(max_distance, float(np.linalg.norm(mic_positions[:, i] - mic_positions[:, j])))
    # 最大时延 = 最大距离 / 声速
    max_tau = max_distance / SPEED_OF_SOUND

    # 第二步：对每对麦克风计算GCC-PHAT
    for i, j in combinations(range(mic_positions.shape[1]), 2):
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


def plot_room_layout(
    out_path: Path,
    room_dim: tuple[float, float, float],
    source: np.ndarray,
    estimate: np.ndarray,
    mic_positions: np.ndarray,
) -> None:
    """绘制房间俯视布局图。
    
    显示：麦克风位置、真实声源位置、估计位置、房间边界
    """
    fig, ax = plt.subplots(figsize=(7, 5))
    # 绘制房间边界（矩形）
    ax.add_patch(plt.Rectangle((0, 0), room_dim[0], room_dim[1], fill=False, lw=2, color="black"))
    # 绘制麦克风阵列
    ax.scatter(mic_positions[0], mic_positions[1], c="#1f77b4", s=60, label="microphones")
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


def plot_sweep_heatmap(out_path: Path, df: pd.DataFrame) -> None:
    """绘制参数扫描结果的热力图。
    
    X轴是SNR、Y轴是RT60、像素值表示定位误差[米]。
    """
    # 整理数据，以RT60为行、SNR为列、错误为值
    pivot = df.pivot(index="rt60", columns="snr_db", values="srp_error_m").sort_index(ascending=True)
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
    ax.set_title("SRP-PHAT localization error")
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
    mic_positions = make_array_geometry(cfg.array_geometry, cfg.array_center, cfg.mic_spacing)
    
    # 生成源信号
    source_sig = make_source_signal(cfg.source_signal, cfg.fs, cfg.duration, cfg.seed)
    
    # 执行房间声学仿真
    room = build_room(cfg, mic_positions, source_sig)
    
    # 提取有效信号段（含初期反射但避免过长的尾部）
    stop = min(room.mic_array.signals.shape[1], len(source_sig) + int(0.35 * cfg.fs))
    
    # 添加噪声到仿真信号
    signals = add_awgn(room.mic_array.signals[:, :stop], cfg.snr_db, cfg.seed + 1)

    # 计算所有麦克风对的GCC-PHAT时延
    pair_data, tdoa_df = compute_gcc_pairs(signals, mic_positions, source, cfg.fs)
    
    # 进行SRP-PHAT栅格搜索
    xs, ys, scores, estimate = srp_phat_grid(pair_data, mic_positions, cfg.room_dim, cfg.source_pos[2], cfg.grid_res, cfg.grid_margin)
    
    # 计算定位误差（欧氏距离）
    srp_error = float(np.linalg.norm(estimate - source))

    # 将定位结果和仿真参数添加到DataFrame
    tdoa_df["srp_est_x"] = estimate[0]
    tdoa_df["srp_est_y"] = estimate[1]
    tdoa_df["srp_est_z"] = estimate[2]
    tdoa_df["srp_error_m"] = srp_error
    tdoa_df["rt60"] = cfg.rt60
    tdoa_df["snr_db"] = cfg.snr_db
    tdoa_df["array_geometry"] = cfg.array_geometry
    tdoa_df["mic_spacing_m"] = cfg.mic_spacing
    
    # 保存详细指标到CSV
    tdoa_df.to_csv(out_dir / "metrics_single.csv", index=False)

    # 生成可视化图表
    if make_plots:
        # 房间布局（俯视图）：显示麦克风、声源和定位结果
        plot_room_layout(out_dir / "01_room_layout.png", cfg.room_dim, source, estimate, mic_positions)
        # 多通道波形：显示各麦克风的接收信号
        plot_waveforms(out_dir / "02_multichannel_waveform.png", signals, cfg.fs)
        # GCC-PHAT曲线：显示每对麦克风的时延估计结果
        plot_gcc_curves(out_dir / "03_gcc_phat_curves.png", pair_data)
        # SRP-PHAT热力图：显示空间评分分布
        plot_srp_heatmap(out_dir / "04_srp_phat_heatmap.png", xs, ys, scores, source, estimate, mic_positions)

    # 返回单次仿真的摘要结果
    return {
        "rt60": cfg.rt60,
        "snr_db": cfg.snr_db,
        "srp_est_x": float(estimate[0]),
        "srp_est_y": float(estimate[1]),
        "srp_est_z": float(estimate[2]),
        "srp_error_m": srp_error,
        "array_geometry": cfg.array_geometry,
        "mic_spacing_m": cfg.mic_spacing,
        "fs": cfg.fs,
        "hybrid": cfg.hybrid,
    }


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
    )


def build_parser() -> argparse.ArgumentParser:
    """构建命令行帮助不输出帮划（parser）。
    
    Returns:
        ArgumentParser对象、定义所有可用的命令行选项
    """
    parser = argparse.ArgumentParser(description="GCC-PHAT + SRP-PHAT room simulation")
    
    # 主要模式：单次模拟或参数扫描
    parser.add_argument("--mode", choices=["single", "sweep"], default="single")
    # 输出目录
    # legacy 结果仍进入独立分区，避免和当前算法的正式结果混在一起。
    parser.add_argument("--out", default="results/acoustic_simulation/legacy_runs/out_single")
    
    # 房间几何参数
    parser.add_argument("--room-dim", type=parse_xyz, default=(6.0, 5.0, 3.0), help="room dimensions L,W,H in meters")
    parser.add_argument("--source-pos", type=parse_xyz, default=(4.7, 3.8, 1.4), help="source position x,y,z in meters")
    parser.add_argument("--array-center", type=parse_xyz, default=(2.2, 2.0, 1.4), help="array center x,y,z in meters")
    
    # 麦克风阵列配置
    parser.add_argument("--array-geometry", choices=["linear2", "linear4", "square4", "cross5"], default="square4")
    parser.add_argument("--mic-spacing", type=float, default=0.08)
    
    # 信号处理参数
    parser.add_argument("--fs", type=int, default=16000)
    parser.add_argument("--duration", type=float, default=1.0)
    parser.add_argument("--source-signal", choices=["chirp", "noise", "speechlike"], default="chirp")
    
    # 房间声学参数
    parser.add_argument("--rt60", type=float, default=0.35)
    parser.add_argument("--hybrid", action="store_true", help="enable ISM + ray tracing hybrid simulation")
    
    # 噪声参数
    parser.add_argument("--snr-db", type=float, default=20.0)
    
    # SRP栅格搜索参数
    parser.add_argument("--grid-res", type=float, default=0.08)
    parser.add_argument("--grid-margin", type=float, default=0.35)
    
    # 随机数种子
    parser.add_argument("--seed", type=int, default=7)
    
    # 扫描模式参数：RT60和SNR的整个参数范围
    parser.add_argument("--rt60-list", default="0.15,0.35,0.60,0.90")
    parser.add_argument("--snr-list", default="30,20,10,5,0")
    parser.add_argument("--keep-case-plots", action="store_true", help="save all per-case plots during sweep")
    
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


def main() -> None:
    """主程序入口点。
    
    根据命令行参数选择执行单次模拟或参数扫描。
    """
    # 解析命令行参数
    args = build_parser().parse_args()
    
    if args.mode == "single":
        # 单次仿真模式：执行一个完整的房间模拟和声源定位
        summary = run_single(config_from_args(args), Path(args.out), make_plots=True)
        print("Single simulation complete")
        print(pd.Series(summary).to_string())
    else:
        # 扫描模式：遍历多个参数组合
        run_sweep(args)
        print(f"Sweep complete: {Path(args.out) / 'sweep_summary.csv'}")


if __name__ == "__main__":
    main()
