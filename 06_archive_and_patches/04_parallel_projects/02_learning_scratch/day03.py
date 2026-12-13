import sys
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import matplotlib.pyplot as plt
except ModuleNotFoundError:
    plt = None


# =========================
# 1. 文件配置
# =========================
INPUT_FILE = Path("trajectory.csv")
OUTPUT_FILE = Path("trajectory_with_velocity.csv")

REQUIRED_COLUMNS = ["timestamp", "x", "y"]


# =========================
# 2. 读取 CSV
# =========================
def read_trajectory(file_path: Path) -> pd.DataFrame:
    """读取轨迹 CSV，并完成基础检查。"""

    if not file_path.exists():
        raise FileNotFoundError(
            f"找不到文件：{file_path.resolve()}\n"
            "请确认 trajectory.csv 与当前 Python 脚本位于同一目录。"
        )

    try:
        data = pd.read_csv(file_path)
    except pd.errors.EmptyDataError as exc:
        raise ValueError("CSV 文件为空。") from exc
    except pd.errors.ParserError as exc:
        raise ValueError("CSV 格式错误，请检查逗号、表头和每行列数。") from exc

    if data.empty:
        raise ValueError("CSV 中没有任何轨迹数据。")

    print("CSV 列名：")
    print(data.columns.tolist())

    print("\n前 5 行数据：")
    print(data.head())

    print("\n各列缺失值数量：")
    print(data.isnull().sum())

    return data


# =========================
# 3. 检查列名
# =========================
def validate_columns(data: pd.DataFrame) -> None:
    """检查 timestamp、x、y 是否存在。"""

    missing_columns = [
        column
        for column in REQUIRED_COLUMNS
        if column not in data.columns
    ]

    if missing_columns:
        raise ValueError(
            f"缺少必要列：{missing_columns}\n"
            f"CSV 表头必须至少包含：{REQUIRED_COLUMNS}"
        )


# =========================
# 4. 转换数据类型
# =========================
def convert_to_numeric(data: pd.DataFrame) -> pd.DataFrame:
    """
    将 timestamp、x、y 转为数值。

    errors='coerce' 会把无法转换的文字变成 NaN，
    之后统一检查并报错。
    """

    data = data.copy()

    for column in REQUIRED_COLUMNS:
        data[column] = pd.to_numeric(
            data[column],
            errors="coerce"
        )

    invalid_rows = data[
        REQUIRED_COLUMNS
    ].isnull().any(axis=1)

    if invalid_rows.any():
        bad_data = data.loc[
            invalid_rows,
            REQUIRED_COLUMNS
        ]

        raise ValueError(
            "发现缺失值或非数字数据，不能计算速度。\n"
            f"异常数据如下：\n{bad_data}"
        )

    return data


# =========================
# 5. 检查时间戳
# =========================
def validate_timestamps(timestamps: np.ndarray) -> np.ndarray:
    """检查时间戳是否严格递增，并返回相邻时间差。"""

    if len(timestamps) < 2:
        raise ValueError("至少需要两个轨迹点才能计算速度。")

    dt = np.diff(timestamps)

    duplicate_indices = np.where(dt == 0)[0]
    reverse_indices = np.where(dt < 0)[0]

    if duplicate_indices.size > 0:
        segments = [
            f"第 {i} 行到第 {i + 1} 行"
            for i in duplicate_indices
        ]

        raise ValueError(
            "发现重复时间戳，时间差 dt = 0，无法计算速度。\n"
            f"异常位置：{segments}"
        )

    if reverse_indices.size > 0:
        segments = [
            f"第 {i} 行到第 {i + 1} 行"
            for i in reverse_indices
        ]

        raise ValueError(
            "发现时间戳倒退，要求时间戳严格递增。\n"
            f"异常位置：{segments}"
        )

    return dt


# =========================
# 6. 计算速度
# =========================
def calculate_velocity(data: pd.DataFrame) -> pd.DataFrame:
    """计算分段速度和梯度速度。"""

    result = data.copy()

    t = result["timestamp"].to_numpy(dtype=float)
    x = result["x"].to_numpy(dtype=float)
    y = result["y"].to_numpy(dtype=float)

    # 检查时间戳，得到真实时间差
    dt = validate_timestamps(t)

    # 相邻位置变化
    dx = np.diff(x)
    dy = np.diff(y)

    # 每一段运动距离
    segment_distance = np.sqrt(dx**2 + dy**2)

    # 每一段平均速度
    segment_vx = dx / dt
    segment_vy = dy / dt
    segment_speed = segment_distance / dt

    # 第一帧没有上一帧，因此分段速度设为 NaN
    result["dt"] = np.insert(dt, 0, np.nan)
    result["segment_distance"] = np.insert(
        segment_distance,
        0,
        np.nan
    )
    result["segment_vx"] = np.insert(
        segment_vx,
        0,
        np.nan
    )
    result["segment_vy"] = np.insert(
        segment_vy,
        0,
        np.nan
    )
    result["segment_speed"] = np.insert(
        segment_speed,
        0,
        np.nan
    )

    # np.gradient 估计每一个采样点的速度
    gradient_vx = np.gradient(x, t)
    gradient_vy = np.gradient(y, t)
    gradient_speed = np.sqrt(
        gradient_vx**2 + gradient_vy**2
    )

    result["gradient_vx"] = gradient_vx
    result["gradient_vy"] = gradient_vy
    result["gradient_speed"] = gradient_speed

    return result


# =========================
# 7. 输出统计结果
# =========================
def print_statistics(data: pd.DataFrame) -> None:
    """打印速度统计结果。"""

    # 第一帧 segment_speed 是 NaN，所以 dropna()
    segment_speed = (
        data["segment_speed"]
        .dropna()
        .to_numpy()
    )

    gradient_speed = data[
        "gradient_speed"
    ].to_numpy()

    total_distance = data[
        "segment_distance"
    ].sum()

    total_time = (
        data["timestamp"].iloc[-1]
        - data["timestamp"].iloc[0]
    )

    average_speed_by_total = (
        total_distance / total_time
    )

    print("\n========== 轨迹统计 ==========")
    print(f"轨迹点数量：{len(data)}")
    print(f"总时间：{total_time:.4f} s")
    print(f"总路程：{total_distance:.4f} m")

    print("\n逐段速度统计：")
    print(
        f"平均速度："
        f"{np.mean(segment_speed):.4f} m/s"
    )
    print(
        f"最大速度："
        f"{np.max(segment_speed):.4f} m/s"
    )
    print(
        f"最小速度："
        f"{np.min(segment_speed):.4f} m/s"
    )

    print(
        f"总路程 / 总时间："
        f"{average_speed_by_total:.4f} m/s"
    )

    print("\nGradient 速度统计：")
    print(
        f"平均速度："
        f"{np.mean(gradient_speed):.4f} m/s"
    )
    print(
        f"最大速度："
        f"{np.max(gradient_speed):.4f} m/s"
    )
    print(
        f"最小速度："
        f"{np.min(gradient_speed):.4f} m/s"
    )


# =========================
# 8. 保存 CSV
# =========================
def save_result(
    data: pd.DataFrame,
    output_file: Path
) -> None:
    """保存带速度信息的新 CSV。"""

    data.to_csv(
        output_file,
        index=False,
        float_format="%.6f"
    )

    print(
        f"\n处理结果已保存："
        f"{output_file.resolve()}"
    )


# =========================
# 9. 绘图
# =========================
def plot_result(data: pd.DataFrame) -> None:
    """绘制轨迹图和速度图。"""

    if plt is None:
        print(
            "\n未安装 matplotlib，"
            "跳过绘图，不影响 CSV 处理。"
        )
        return

    t = data["timestamp"].to_numpy()
    x = data["x"].to_numpy()
    y = data["y"].to_numpy()

    # 图 1：二维轨迹
    plt.figure(figsize=(7, 6))
    plt.plot(x, y, marker="o")
    plt.scatter(x[0], y[0], label="起点")
    plt.scatter(x[-1], y[-1], label="终点")
    plt.xlabel("X (m)")
    plt.ylabel("Y (m)")
    plt.title("二维轨迹")
    plt.axis("equal")
    plt.grid(True)
    plt.legend()
    plt.tight_layout()

    # 图 2：合速度
    plt.figure(figsize=(8, 5))
    plt.plot(
        t,
        data["gradient_speed"],
        marker="o",
        label="Gradient speed"
    )
    plt.xlabel("时间 (s)")
    plt.ylabel("速度 (m/s)")
    plt.title("合速度曲线")
    plt.grid(True)
    plt.legend()
    plt.tight_layout()

    # 图 3：X、Y 方向速度
    plt.figure(figsize=(8, 5))
    plt.plot(
        t,
        data["gradient_vx"],
        label="Vx"
    )
    plt.plot(
        t,
        data["gradient_vy"],
        label="Vy"
    )
    plt.xlabel("时间 (s)")
    plt.ylabel("速度 (m/s)")
    plt.title("X/Y 方向速度分量")
    plt.grid(True)
    plt.legend()
    plt.tight_layout()

    plt.show()


# =========================
# 10. 主程序
# =========================
def main() -> None:
    try:
        data = read_trajectory(INPUT_FILE)

        validate_columns(data)

        data = convert_to_numeric(data)

        result = calculate_velocity(data)

        print("\n处理后的前 5 行：")
        print(result.head())

        print_statistics(result)

        save_result(result, OUTPUT_FILE)

        plot_result(result)

    except (
        FileNotFoundError,
        ValueError,
        PermissionError
    ) as error:
        print(
            f"\n程序运行失败：\n{error}",
            file=sys.stderr
        )
        sys.exit(1)


if __name__ == "__main__":
    main()