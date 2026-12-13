#!/usr/bin/env python3
"""从正在运行的 CARLA 服务端读取车辆状态。

本程序通过 CARLA Python API 获取同一仿真帧中的以下数据：

* Vehicle Pose：位置 ``x/y/z``（米）和姿态 ``roll/pitch/yaw``（度）；
* Vehicle Velocity：世界坐标系速度 ``vx/vy/vz``（米/秒）及速度大小；
* Heading：由 yaw 归一化得到的 ``[0, 360)`` 度航向角；
* Timestamp：仿真时间、服务端平台时间和仿真帧编号。

之所以从 :class:`carla.WorldSnapshot` 读取车辆状态，而不是分别调用
``vehicle.get_transform()`` 和 ``vehicle.get_velocity()``，是为了保证位姿、速度和
时间戳严格对应同一个仿真帧，便于后续与 ROS 2、传感器或真实实验数据对齐。

程序既可以读取场景中的已有车辆，也可以在没有车辆时临时生成一辆测试车。
只有由本程序生成的车辆才会在退出时销毁，已有车辆不会被修改或删除。
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import sys
import time
from pathlib import Path
from typing import TextIO

import carla  # CARLA 官方 Python API，由项目专用虚拟环境提供。


# CSV 列顺序固定，方便后续使用 pandas、MATLAB 或 ROS 数据处理程序读取。
# 字段名后缀明确标注单位：_m 为米，_mps 为米/秒，_deg 为角度，_s 为秒。
CSV_FIELDS = (
    "frame",
    "sim_time_s",
    "platform_time_s",
    "vehicle_id",
    "x_m",
    "y_m",
    "z_m",
    "roll_deg",
    "pitch_deg",
    "yaw_deg",
    "heading_deg",
    "vx_mps",
    "vy_mps",
    "vz_mps",
    "speed_mps",
)


def parse_args() -> argparse.Namespace:
    """解析命令行参数。

    Returns:
        argparse.Namespace: 包含 CARLA 地址、车辆筛选条件、采样配置和 CSV
        输出路径的参数对象。

    车辆选择优先级由 :func:`find_vehicle` 决定：显式 ``--vehicle-id`` 优先，
    其次按 ``--role-name`` 筛选，最后选择场景中 ID 最小的车辆。
    """
    parser = argparse.ArgumentParser(
        description=(
            "Connect to CARLA and print frame-aligned vehicle pose, velocity, "
            "heading, and timestamp."
        )
    )
    parser.add_argument("--host", default="127.0.0.1", help="CARLA server host")
    parser.add_argument("--port", type=int, default=2000, help="CARLA RPC port")
    parser.add_argument("--timeout", type=float, default=10.0, help="RPC timeout in seconds")
    parser.add_argument("--vehicle-id", type=int, help="read this actor ID")
    parser.add_argument(
        "--role-name",
        help="read the first vehicle whose role_name matches this value",
    )
    parser.add_argument(
        "--spawn-if-needed",
        action="store_true",
        help="spawn a stationary vehicle when no matching vehicle exists",
    )
    parser.add_argument(
        "--autopilot",
        action="store_true",
        help="enable Traffic Manager autopilot for a vehicle spawned by this demo",
    )
    parser.add_argument(
        "--traffic-manager-port",
        type=int,
        default=8000,
        help="Traffic Manager port used for a spawned vehicle",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=20,
        help="number of frames to read; use 0 to run until Ctrl-C",
    )
    parser.add_argument(
        "--period",
        type=float,
        default=0.1,
        help="minimum wall-clock interval between printed samples",
    )
    parser.add_argument("--csv", type=Path, help="also write samples to this CSV file")
    return parser.parse_args()


def find_vehicle(world: carla.World, args: argparse.Namespace) -> carla.Vehicle | None:
    """按照命令行条件在当前世界中查找目标车辆。

    Args:
        world: 已连接的 CARLA 世界对象。
        args: :func:`parse_args` 返回的命令行参数。

    Returns:
        carla.Vehicle | None: 找到的车辆；没有匹配车辆时返回 ``None``。

    Raises:
        RuntimeError: ``--vehicle-id`` 指向不存在的 Actor，或者该 Actor 不是车辆。
    """
    # 用户指定 Actor ID 时，不再退回其他筛选方式，避免误读另一辆车。
    if args.vehicle_id is not None:
        actor = world.get_actor(args.vehicle_id)
        if actor is None or not actor.type_id.startswith("vehicle."):
            raise RuntimeError(f"actor {args.vehicle_id} is not a vehicle")
        return actor

    # CARLA 车辆蓝图的 type_id 均以 "vehicle." 开头。
    vehicles = list(world.get_actors().filter("vehicle.*"))
    if args.role_name is not None:
        vehicles = [
            actor
            for actor in vehicles
            if actor.attributes.get("role_name") == args.role_name
        ]
    # 多辆车同时匹配时固定选择 Actor ID 最小者，使每次运行的选择规则可预测。
    return min(vehicles, key=lambda actor: actor.id) if vehicles else None


def spawn_vehicle(world: carla.World, tm_port: int, autopilot: bool) -> carla.Vehicle:
    """在地图的空闲出生点生成一辆临时测试车。

    Args:
        world: 已连接的 CARLA 世界对象。
        tm_port: Traffic Manager 端口，仅在 ``autopilot=True`` 时使用。
        autopilot: 是否让生成的车辆进入 Traffic Manager 自动驾驶模式。

    Returns:
        carla.Vehicle: 成功生成的车辆 Actor。

    Raises:
        RuntimeError: 地图缺少车辆蓝图/出生点，或所有出生点均被占用。

    Notes:
        默认关闭车辆物理，用作确定性的静止数据基线，并兼容 NullRHI 无渲染
        服务端。传入 ``--autopilot`` 时保留物理并启用自动驾驶，以获取运动数据。
    """
    # 取得所有车辆蓝图以及当前地图预定义的道路出生点。
    blueprints = list(world.get_blueprint_library().filter("vehicle.*"))
    spawn_points = world.get_map().get_spawn_points()
    if not blueprints or not spawn_points:
        raise RuntimeError("the current map has no vehicle blueprint or spawn point")

    # 打乱出生点，避免反复占用同一个位置；优先选择常规四轮车辆。
    random.shuffle(spawn_points)
    preferred = [bp for bp in blueprints if bp.has_attribute("number_of_wheels")]
    preferred = [
        bp for bp in preferred if int(bp.get_attribute("number_of_wheels")) == 4
    ]
    blueprint = random.choice(preferred or blueprints)
    # role_name 可供本程序或其他 CARLA/ROS 2 客户端识别这辆临时车辆。
    if blueprint.has_attribute("role_name"):
        blueprint.set_attribute("role_name", "vehicle_state_demo")

    # try_spawn_actor 在出生点被占用时返回 None，不会让整个程序直接异常退出。
    for spawn_point in spawn_points:
        vehicle = world.try_spawn_actor(blueprint, spawn_point)
        if vehicle is not None:
            if autopilot:
                vehicle.set_autopilot(True, tm_port)
            else:
                # 静止基线：关闭重力和车辆动力学，保证位姿与零速度稳定可复现。
                vehicle.set_simulate_physics(False)
            return vehicle
    raise RuntimeError("could not find an unoccupied vehicle spawn point")


def snapshot_row(snapshot: carla.WorldSnapshot, vehicle_id: int) -> dict[str, float | int]:
    """从一个世界快照中提取指定车辆的完整状态。

    Args:
        snapshot: CARLA 在某一仿真帧生成的只读世界快照。
        vehicle_id: 需要读取的车辆 Actor ID。

    Returns:
        dict[str, float | int]: 可直接打印或写入 CSV 的扁平状态字典。

    Raises:
        RuntimeError: 车辆在当前帧中已不存在，例如被其他客户端销毁。

    坐标与角度说明：
        ``x/y/z`` 和 ``vx/vy/vz`` 均位于 CARLA/Unreal 世界坐标系；位置单位为米，
        速度单位为米/秒。CARLA 原始 yaw 通常位于 ``[-180, 180]`` 度附近，
        ``heading_deg`` 使用模运算转换为 ``[0, 360)`` 度。
    """
    actor_snapshot = snapshot.find(vehicle_id)
    if actor_snapshot is None:
        raise RuntimeError(f"vehicle {vehicle_id} disappeared from frame {snapshot.frame}")

    # 这些值来自同一个 ActorSnapshot，因此不存在跨帧位姿/速度错配。
    transform = actor_snapshot.get_transform()
    velocity = actor_snapshot.get_velocity()
    timestamp = snapshot.timestamp
    # 三维速度大小 ||v|| = sqrt(vx² + vy² + vz²)。
    speed = math.sqrt(velocity.x**2 + velocity.y**2 + velocity.z**2)
    # Python 的浮点数取模可将负 yaw（如 -90°）转换成正航向（270°）。
    heading = transform.rotation.yaw % 360.0
    return {
        "frame": snapshot.frame,
        # elapsed_seconds：从当前 CARLA episode 开始累计的仿真时间。
        "sim_time_s": timestamp.elapsed_seconds,
        # platform_timestamp：CARLA 服务端的平台时钟，适合与外部事件对齐；
        # 它不保证是 Unix 墙上时钟时间。
        "platform_time_s": timestamp.platform_timestamp,
        "vehicle_id": vehicle_id,
        "x_m": transform.location.x,
        "y_m": transform.location.y,
        "z_m": transform.location.z,
        "roll_deg": transform.rotation.roll,
        "pitch_deg": transform.rotation.pitch,
        "yaw_deg": transform.rotation.yaw,
        "heading_deg": heading,
        "vx_mps": velocity.x,
        "vy_mps": velocity.y,
        "vz_mps": velocity.z,
        "speed_mps": speed,
    }


def print_row(row: dict[str, float | int]) -> None:
    """将一条车辆状态以便于人工阅读的多行格式输出到终端。

    Args:
        row: :func:`snapshot_row` 生成的状态字典。

    ``flush=True`` 确保重定向输出或长时间连续采样时，每条记录及时可见。
    """
    print(
        f"frame={row['frame']:>8d} sim_time={row['sim_time_s']:>10.3f}s "
        f"vehicle={row['vehicle_id']}\n"
        f"  pose     x={row['x_m']:>9.3f} y={row['y_m']:>9.3f} "
        f"z={row['z_m']:>8.3f} m | roll={row['roll_deg']:>8.3f} "
        f"pitch={row['pitch_deg']:>8.3f} yaw={row['yaw_deg']:>8.3f} deg\n"
        f"  velocity vx={row['vx_mps']:>8.3f} vy={row['vy_mps']:>8.3f} "
        f"vz={row['vz_mps']:>8.3f} m/s | speed={row['speed_mps']:>8.3f} m/s\n"
        f"  heading={row['heading_deg']:>8.3f} deg "
        f"platform_time={row['platform_time_s']:.6f}s",
        flush=True,
    )


def open_csv(path: Path | None) -> tuple[TextIO | None, csv.DictWriter | None]:
    """按需创建 CSV 文件并写入表头。

    Args:
        path: CSV 输出路径；传入 ``None`` 表示不保存 CSV。

    Returns:
        tuple: ``(文件流, DictWriter)``。未指定路径时两项均为 ``None``。

    父目录会自动创建。使用 ``newline=\"\"`` 避免 csv 模块在不同平台产生
    多余空行；每次写入后主动 flush，减少程序意外退出时的数据丢失。
    """
    if path is None:
        return None, None
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("w", newline="", encoding="utf-8")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
    writer.writeheader()
    stream.flush()
    return stream, writer


def main() -> int:
    """连接 CARLA、选择车辆并执行循环采样。

    Returns:
        int: 正常完成或由 Ctrl+C 停止时返回进程退出码 ``0``。

    资源所有权原则：只有本函数通过 ``--spawn-if-needed`` 生成的车辆才记录在
    ``spawned_vehicle`` 中，并在 ``finally`` 中销毁；用户场景中原有车辆不受影响。
    """
    args = parse_args()
    # 0 个样本具有特殊含义：无限运行；负值没有合理语义，因此提前拒绝。
    if args.samples < 0:
        raise ValueError("--samples must be >= 0")
    if args.period < 0:
        raise ValueError("--period must be >= 0")

    # Client 通过 RPC 端口连接服务端；超时可避免服务端未启动时永久阻塞。
    client = carla.Client(args.host, args.port)
    client.set_timeout(args.timeout)
    world = client.get_world()
    vehicle = find_vehicle(world, args)
    spawned_vehicle: carla.Vehicle | None = None

    # 仅当场景中没有匹配车辆且用户明确允许时，才创建临时车辆。
    if vehicle is None and args.spawn_if_needed:
        spawned_vehicle = spawn_vehicle(
            world, args.traffic_manager_port, args.autopilot
        )
        vehicle = spawned_vehicle
        print(f"Spawned vehicle {vehicle.id} ({vehicle.type_id})", file=sys.stderr)
    if vehicle is None:
        raise RuntimeError(
            "no matching vehicle found; start one or pass --spawn-if-needed"
        )

    print(
        f"Connected to {client.get_server_version()} on {args.host}:{args.port}; "
        f"map={world.get_map().name}; vehicle={vehicle.id} ({vehicle.type_id})",
        file=sys.stderr,
    )
    csv_stream, csv_writer = open_csv(args.csv)

    count = 0
    try:
        while args.samples == 0 or count < args.samples:
            # 使用单调时钟计算本轮耗时，不受系统墙上时间校准影响。
            started = time.monotonic()
            # wait_for_tick 等待下一次世界更新并返回该帧的完整快照。
            snapshot = world.wait_for_tick(args.timeout)
            row = snapshot_row(snapshot, vehicle.id)
            print_row(row)
            if csv_writer is not None:
                csv_writer.writerow(row)
                assert csv_stream is not None
                csv_stream.flush()
            count += 1
            # period 是最小墙上时间间隔；需扣除等待快照和输出所消耗的时间。
            remaining = args.period - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
    except KeyboardInterrupt:
        print("Stopped by user.", file=sys.stderr)
    finally:
        # 无论正常结束、Ctrl+C，还是循环中发生异常，都可靠释放本程序资源。
        if csv_stream is not None:
            csv_stream.close()
        if spawned_vehicle is not None and spawned_vehicle.is_alive:
            spawned_vehicle.destroy()
            print(f"Destroyed spawned vehicle {spawned_vehicle.id}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    # 仅捕获预期的用户输入、连接和运行时错误，输出简洁错误信息并返回非零码；
    # 未预期的编程错误保留完整 traceback，便于开发调试。
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
