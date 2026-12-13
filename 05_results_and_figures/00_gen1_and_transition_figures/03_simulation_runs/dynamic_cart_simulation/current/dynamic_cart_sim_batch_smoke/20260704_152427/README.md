# dynamic_cart_sim batch summary

## 本批实验目的

本仿真是轻量级动态误差注入仿真，不是完整声场波形仿真。当前目的是指导实车实验设计，尤其是速度、轮询测距、时间延迟、NLOS 假峰和 anchor dropout 对定位误差的影响。

## 参数设置

- trajectories: line / rectangle / s_curve
- speeds: 0.1 / 0.3 / 0.5 / 1.0 m/s
- measurement modes: sync / polling_20ms / polling_50ms / polling_100ms
- methods: range-only LS / acoustic EKF / UWB EKF / acoustic+UWB+IMU EKF

## 主要结果表

| trajectory_type | speed_mps | measurement_mode | poll_interval_s | method | mean_error_m | p95_error_m | valid_frame_rate |
|---|---:|---|---:|---|---:|---:|---:|
| rectangle | 0.1 | polling | 0.1 | fusion_ekf | 0.0200143 | 0.0597685 | 1 |
| line | 0.3 | polling | 0.1 | fusion_ekf | 0.0206346 | 0.0552064 | 1 |
| line | 0.5 | polling | 0.05 | fusion_ekf | 0.0215821 | 0.0684593 | 1 |
| rectangle | 0.1 | polling | 0.05 | fusion_ekf | 0.022548 | 0.0638625 | 1 |
| rectangle | 0.3 | polling | 0.05 | fusion_ekf | 0.0243061 | 0.0646421 | 1 |
| rectangle | 0.1 | polling | 0.02 | fusion_ekf | 0.024803 | 0.066489 | 1 |
| rectangle | 0.1 | polling | 0.1 | acoustic_ekf | 0.0248569 | 0.0933368 | 1 |
| line | 0.1 | polling | 0.1 | fusion_ekf | 0.0248694 | 0.0712985 | 1 |
| line | 0.3 | polling | 0.05 | fusion_ekf | 0.0257727 | 0.0727604 | 1 |
| rectangle | 0.1 | sync | 0 | fusion_ekf | 0.0263297 | 0.0682893 | 1 |
| rectangle | 0.1 | polling | 0.05 | acoustic_ekf | 0.0270079 | 0.0976647 | 1 |
| rectangle | 0.5 | polling | 0.05 | fusion_ekf | 0.0278639 | 0.066874 | 1 |

## 关键结论

- polling 测距会在动态运动下引入非同时刻距离误差，速度越高、poll interval 越大越需要关注。
- NLOS 正偏差和 anchor dropout 会降低 LS 可用率，并可能触发 EKF innovation gate。
- acoustic、UWB、IMU 融合结果用于评估真实小车实验中多传感器冗余的收益。

## 后续全站仪实测设计

- 后续真实实验需要用全站仪提供 x_true(t), y_true(t) 作为参考真值。
- anchor 坐标应替换为全站仪实测坐标。
- 真实系统中 TOF offset 必须通过已知距离标定得到。

## 不能过度解释

- 本仿真不包含完整声场、多径 RIR、麦克风阵列波形处理。
- NLOS、dropout、IMU 是简化统计模型，不能直接等同真实硬件表现。
