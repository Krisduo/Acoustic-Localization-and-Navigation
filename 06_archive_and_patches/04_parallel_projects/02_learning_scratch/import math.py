import math
import matplotlib.pyplot as plt

# 1. 定义二维轨迹点
points = [
    (0.0, 0.0),
    (1.0, 0.5),
    (2.5, 1.5),
    (4.0, 1.0),
    (5.0, 2.0),
    (6.0, 3.0),
    (7.5, 3.5),
    (8.0, 5.0),
    (9.0, 5.5),
    (10.0, 6.0),
    (11.0, 6.0)
]

dt = 1.0  # 单位：秒，假设等间隔采样

speeds = []          # 保存每段速度
time_points = []     # 保存每段对应的时间（用于横轴）

for i in range(1, len(points)):
    x1, y1 = points[i-1]
    x2, y2 = points[i]
    distance = math.sqrt((x2 - x1)**2 + (y2 - y1)**2)
    speed = distance / dt
    speeds.append(speed)
    # 时间轴：将每段速度画在“段末”时刻，也可画在段中间，这里用段末
    time_points.append(i * dt)   # 第 i 段结束时刻（i从1开始）
    print(f"点{i-1} -> 点{i}: 速度 = {speed:.4f} m/s")

average_speed = sum(speeds) / len(speeds)
max_speed = max(speeds)
print(f"\n平均速度: {average_speed:.4f} m/s")
print(f"最大速度: {max_speed:.4f} m/s")

# -------------------- 绘制速度曲线 --------------------
plt.figure(figsize=(10, 5))
plt.plot(time_points, speeds, 'b-o', linewidth=2, markersize=6, label='速度')
plt.axhline(y=average_speed, color='r', linestyle='--', label=f'平均速度 = {average_speed:.2f} m/s')
plt.xlabel('时间 (秒)')
plt.ylabel('速度 (m/s)')
plt.title('轨迹速度曲线（逐段）')
plt.legend()
plt.grid(True)
plt.show()