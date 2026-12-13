# 当前实验问题总结

本文基于当前工程代码、README、`reports/daily/experiment_report_2026-07-04.md`、`docs/` 文档和已有结果目录整理。所有数值结论只代表当前已有仿真、smoke test 或 example replay；不能写成真实温室系统精度。当前还没有真实声学硬件 + 全站仪闭环结果。

## 1. 当前工程状态总览

当前工程已经完成了四条关键链路的雏形：`tracking5` 旧声场链路 smoke test 已能跑通；`dynamic_cart` acoustic-only 动态误差注入仿真已完成；NLOS 逐 anchor gating 已修复，不再使 acoustic EKF 在 NLOS sanity 中发散；real replay 接口已完成；replay input check 已完成；replay EKF 初始化问题已修复；字段命名审查已完成，`tof_doa_error_m` 已标记为 legacy compatibility field；新增 canonical 字段如 `main_error_m` / `selected_method_error_m`，用于避免把历史字段误读成当前主指标。

当前还没有完成：

- 没有真实声学硬件数据验证。
- 没有全站仪真实数据闭环。
- 没有真实温室噪声、多径、NLOS 验证。
- 没有严格逐 range 异步 EKF replay。
- 没有 C++ / ROS2 在线节点。
- UWB / IMU / fusion 只是 optional future extension，不是当前主线。

当前主线应理解为：

```text
dynamic_cart acoustic-only 仿真
-> check_acoustic_replay_inputs.py
-> replay_acoustic_experiment.py
-> 静态测距 / 静态定位 / 停走式真实实验
```

## 2. tracking5 实验问题总结

`tracking5` 是旧声场级链路，使用 pyroomacoustics、36 路麦克风和主动超声 chirp，每帧计算很慢。它现在的价值是 smoke 和历史对照，而不是当前动态实验主线。tracking5 结果只能说明旧声场链路、几何配置和字段输出可运行，不能作为正式动态定位结论。

已检查到的 tracking5 smoke：

| 实验目录 | 场景 | 帧数 | 是否跑通 | 速度是否合理 | 平均误差 | 最大误差 | 主要问题 | 结论 |
|---|---|---:|---|---|---:|---:|---|---|
| `out_tracking5_30x20_smoke` | 30x20x3.5 m，`trajectory-duration=5` | 20 | 是 | 否，平均约 19.84 m/s，最大约 22.64 m/s | 0.00990 m | 0.02034 m | 速度远高于农业小车；帧数少；EKF 未启用 | 只能证明链路可跑通，不能做动态结论 |
| `out_tracking5_30x20_smoke_realistic_speed_3frames` | 30x20x3.5 m，`trajectory-duration=180` | 3 | 是 | 是，约 0.629 m/s | 0.01224 m | 0.01606 m | 只有 3 帧，统计不足；每帧很慢 | 可作为更合理速度 smoke |
| `out_tracking5_doc_annotation_smoke` | 文档注释验证 smoke | 1 | 是 | 是，约 0.629 m/s | 0.00527 m | 0.00527 m | 只有 1 帧 | 只能验证字段和命令 |

需要明确：

- tracking5 能跑通，但每帧耗时约 57-70 s，不能随意长跑。
- `trajectory-duration=5` 会导致速度约 22.6 m/s，不符合农业小车。
- `trajectory-duration=180` 后速度约 0.63 m/s，更合理。
- 3 帧/1 帧只能作为 smoke，不能作为统计结论。
- EKF 未启用时，不应看 `ekf_error_m`。
- `main_method=range_only` 时，应看 `main_error_m` / `selected_method_error_m` / `range_only_error_m` / `raw_error_m`。
- `tof_doa_error_m` 是 legacy compatibility field，不应误解为 TOF+DOA 融合误差；当前 tracking5 `range_only` 主线优先看 `main_error_m` / `selected_method_error_m` / `range_only_error_m` / `raw_error_m`。

## 3. dynamic_cart 实验问题总结

`dynamic_cart_sim.py` 是 acoustic-only 轻量动态误差注入仿真，不做完整声场、RIR、GCC-SRP，也不模拟 ring9 波形级 DOA。它用于研究 delay、polling、NLOS、dropout、range noise 对 range-only LS 和 acoustic EKF 的影响。默认只输出 `ls` 和 `acoustic_ekf`；UWB/IMU/fusion 默认关闭。这里的厘米级/毫米级数值只表示仿真 sanity 或仿真 sweep，不代表真实硬件精度。

已有结果总结：

- ideal case 通过：`sanity_ideal_rectangle_acoustic_only` 中 LS mean 约 `3.35e-16 m`，acoustic EKF mean 约 `8.43e-06 m`。
- acoustic noise case 合理：`sigma=0.01 m` 时 LS mean 约 `0.00961 m`，acoustic EKF mean 约 `0.00724 m`。
- delay case 符合 `speed x delay`：1 m/s、0.1 s 延迟时误差约 `0.098 m`。
- polling case 产生结构性动态误差：1 m/s、100 ms polling 时 LS mean 约 `0.158 m`，acoustic EKF mean 约 `0.149 m`。
- NLOS 初始版本会让 acoustic EKF 发散：旧 `sanity_nlos_only` 中 acoustic EKF mean 约 `3.712 m`，p95 约 `10.716 m`。
- 修复逐 anchor gating 后不再发散：`sanity_nlos_only_after_gating` 中 acoustic EKF mean 降至约 `0.129 m`。
- acoustic-only 正式 sweep 中 acoustic EKF mean 低于 LS：analysis 汇总 acoustic EKF mean 约 `0.0370 m`，LS mean 约 `0.0421 m`。
- 但 p95 与 LS 接近：acoustic EKF p95 约 `0.0911 m`，LS p95 约 `0.0910 m`，不能夸大 EKF 稳定性提升。

当前问题：

- dynamic_cart 是误差注入仿真，不代表真实声学硬件。
- NLOS/dropout 是人工模型，真实环境参数需要实测反标定。
- EKF 对 mean 有改善，但 p95 长尾仍依赖 gating。
- 不能用 dynamic_cart 结果直接写真实定位精度。

## 4. replay 实测接口问题总结

real replay 当前支持：

- `anchor_config.yaml`
- `total_station_truth.csv`
- `acoustic_log.csv`
- truth 插值
- `range_error_by_anchor.csv`
- LS / acoustic EKF replay
- `replay_diagnostics.csv`
- `ekf_vs_ls_debug.csv`

这些 replay 结果目前来自 example 数据，只证明接口、字段、truth 插值和 LS/EKF replay 流程可运行，不代表真实实验。

已经修复的问题：

- 旧 replay EKF 用 truth 第一帧位置但速度为 0，导致早期动态误差污染。
- 修复为第一帧 LS 初始化，第二帧 LS 差分初始化速度。
- example 中修复后 LS mean 约 `0.005538 m`，acoustic EKF mean 约 `0.005539 m`，二者基本一致，replay 可信度提高。

当前限制：

- replay 当前是窗口聚合，不是严格逐 range 异步 EKF。
- 定位是 2D，z 只参与 true range。
- YAML parser 是轻量实现，不支持复杂 YAML。
- truth 采样率低时，动态轨迹插值风险很大。
- prism-to-tag 外参如果没有 yaw，只能做平移补偿。
- 真实动态转弯时外参补偿需要姿态。

## 5. replay input check 问题总结

input check 已能检查：

- anchor 数量；
- anchor_id 映射；
- truth/acoustic 时间范围 overlap；
- truth 采样率；
- acoustic 可用 anchor 数；
- max anchor time span；
- preliminary range error by anchor。

当前 example input check 状态为 `WARN`：

- truth rows：5；
- acoustic rows：20；
- overlap：4 s；
- low usable anchor frame ratio：0；
- warning：truth 采样率估计为 1 Hz。

解释：

- 1 Hz truth 对静态/停走式问题不大。
- 连续动态轨迹中 1 Hz truth 不够。
- 动态建议全站仪 / 真值系统至少 5 Hz，最好 10 Hz。

## 6. 当前最大风险排序

### 高风险

1. anchor 坐标不是声学中心，而是支架角点、外壳边缘或安装孔。
2. anchor_id 映射错误，导致 A0/A1/A2/A3 对不上真实基站。
3. `range_meas` 单位不是米，例如 mm、cm 或 sample 被当成 m。
4. timestamp 不同系统未对齐，声学、全站仪、控制器各用各的时间。
5. 全站仪测的是棱镜中心，不是声学 tag 中心。
6. prism-to-tag 外参没有标定。
7. 动态时 truth 采样率太低，1 Hz 不足以支撑连续动态结论。
8. `trajectory-duration` 设置导致不真实速度。
9. 把 `tof_doa_error_m` 误认为 TOF+DOA 主结果。
10. 把仿真厘米级/毫米级结果当成真实系统精度。

### 中风险

11. TOF offset 未标定。
12. 声速未标定。
13. 温湿度变化未记录。
14. NLOS/遮挡未做标注。
15. EKF fallback 掩盖失败。
16. window aggregation 伪同步异步测距。
17. 真实噪声类型和仿真假设不一致。

### 低风险

18. 文档字段更新滞后。
19. 旧 CSV 字段兼容造成读表混淆。
20. 结果目录命名混乱。
21. 长 tracking5 太耗时，容易把时间花在非主线。

## 7. 当前结论边界

- tracking5 已证明旧声场链路可运行，但不适合作为当前主线。
- dynamic_cart 已证明误差注入仿真链路可用，但不是完整声场。
- replay example 已证明数据接口可运行，但它不是实测结论，还没有真实声学硬件 + 全站仪闭环数据。
- 当前不能宣称真实温室定位精度。
- 下一步必须进入真实静态测距实验。
