#!/usr/bin/env python3
"""同一真实 replay 帧上的 C/Python height-aware LS 一致性测试。

夹具来自 P1 的一个四基站聚合帧。Python 调用现有静态分析函数，C 调用正式
TOF→斜距→LS 核心；比较最终坐标、最新时间及逐基站残差。该测试只检查实现
口径一致，不把该单帧误差当作系统精度。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np


TEST_DIR = Path(__file__).resolve().parent
MODULE_ROOT = TEST_DIR.parent
PROJECT_ROOT = Path(__file__).resolve().parents[3]
PYTHON_REPLAY_CODE = PROJECT_ROOT / "code" / "real_data_replay"
FIXTURE = TEST_DIR / "fixtures" / "p1_real_frame.txt"
C_RUNNER = MODULE_ROOT / "build" / "c_parity_runner"

if str(PYTHON_REPLAY_CODE) not in sys.path:
    sys.path.insert(0, str(PYTHON_REPLAY_CODE))

from analyze_real_static_ls import solve_height_aware_ls


def load_fixture() -> tuple[
    float,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
]:
    """读取与 C runner 完全相同的文本夹具。"""
    lines = [
        line.strip()
        for line in FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    tag_z_m, _initial_x, _initial_y, count = map(float, lines[0].split())
    rows = [list(map(float, line.split())) for line in lines[1:]]
    if len(rows) != int(count):
        raise AssertionError("夹具量测数量与表头不一致")

    anchors_xyz = np.asarray(
        [[row[2], row[3], row[4]] for row in rows],
        dtype=float,
    )
    ranges_m = np.asarray([row[6] for row in rows], dtype=float)
    timestamps_s = np.asarray([row[7] for row in rows], dtype=float)
    sound_speeds_mps = np.asarray([row[5] for row in rows], dtype=float)
    return (
        tag_z_m,
        anchors_xyz,
        ranges_m,
        timestamps_s,
        sound_speeds_mps,
    )


def main() -> None:
    """运行两个实现并比较同一量测帧的坐标和残差。"""
    (
        tag_z_m,
        anchors_xyz,
        ranges_m,
        timestamps_s,
        sound_speeds_mps,
    ) = load_fixture()
    python_xy, reason = solve_height_aware_ls(
        anchors_xyz,
        ranges_m,
        np.ones(len(ranges_m), dtype=bool),
        tag_z_m,
    )
    if reason != "ok":
        raise AssertionError(f"Python height-aware LS 失败：{reason}")

    completed = subprocess.run(
        [str(C_RUNNER), str(FIXTURE)],
        check=True,
        capture_output=True,
        text=True,
    )
    c_result = json.loads(completed.stdout)

    delta_xy_m = np.asarray(
        [c_result["x"], c_result["y"]],
        dtype=float,
    ) - python_xy

    dxdy = python_xy[None, :] - anchors_xyz[:, :2]
    dz = tag_z_m - anchors_xyz[:, 2]
    predicted_m = np.sqrt(np.sum(dxdy * dxdy, axis=1) + dz * dz)
    python_residual_m = predicted_m - ranges_m
    c_residual_m = np.asarray(c_result["residual_m"], dtype=float)
    c_ranges_m = np.asarray(c_result["measured_slant_m"], dtype=float)
    c_sound_speeds_mps = np.asarray(
        c_result["sound_speed_mps"],
        dtype=float,
    )

    # C 使用 float 和轻微 LM 阻尼，Python 使用 double 的无阻尼 lstsq，因此
    # 允许 0.1 mm 实现差异；该门限远小于当前厘米级真实测距误差。
    coordinate_tolerance_m = 1.0e-4
    residual_tolerance_m = 1.0e-4
    if float(np.max(np.abs(delta_xy_m))) > coordinate_tolerance_m:
        raise AssertionError(
            f"C/Python 坐标不一致：delta={delta_xy_m.tolist()} m"
        )
    if float(np.max(np.abs(c_residual_m - python_residual_m))) > residual_tolerance_m:
        raise AssertionError("C/Python 逐基站残差不一致")
    # C runner 将夹具的米制斜距按 speed 反算为 ms，再由正式代码执行
    # tof_ms / 1000 × speed_mps；这里显式核对恢复距离、声速和运行时高度，
    # 防止仅凭最终坐标相近而漏掉 ms/s 或高度口径错误。
    if float(np.max(np.abs(c_ranges_m - ranges_m))) > 1.0e-5:
        raise AssertionError("C 的 ms TOF→米制斜距换算不一致")
    if float(np.max(np.abs(c_sound_speeds_mps - sound_speeds_mps))) > 1.0e-4:
        raise AssertionError("C/Python 使用的逐基站声速不一致")
    if abs(float(c_result["tag_z_m"]) - tag_z_m) > 1.0e-6:
        raise AssertionError("C/Python 运行时 Tag 高度不一致")
    if abs(float(c_result["time_s"]) - float(np.max(timestamps_s))) > 1.0e-6:
        raise AssertionError("C 输出时间不是参与量测的最新时间")

    print(
        "[parity] "
        f"python=({python_xy[0]:.9f}, {python_xy[1]:.9f}), "
        f"c=({c_result['x']:.9f}, {c_result['y']:.9f}), "
        f"max_xy_delta={np.max(np.abs(delta_xy_m)):.9g} m, "
        f"max_residual_delta="
        f"{np.max(np.abs(c_residual_m - python_residual_m)):.9g} m"
    )


if __name__ == "__main__":
    main()
