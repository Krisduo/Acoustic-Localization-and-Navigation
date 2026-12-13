# dynamic_cart / acoustic replay 代码理解报告

日期：2026-07-04  
目标读者：准备人工接管这套 AI 生成代码的研究生  
范围：`dynamic_cart_*` 动态小车轻量仿真、真实声学实验 replay、输入检查、结果分析。本文不覆盖 `gcc_srp_room_sim.py` 的 tracking5 / fusion4 声场仿真细节。

## 1. 项目当前目标

当前主线不是继续追求“漂亮的纯仿真结果”，而是建立一套服务真实小车实验的声学定位验证框架：

- 仿真侧：用轻量几何误差注入模型快速验证动态小车、测距噪声、延迟、轮询、dropout、NLOS 对定位的影响。
- 实测侧：读取全站仪真值、anchor 坐标、声学测距日志，复用同一套 LS / EKF 误差分析流程。
- 当前默认结果：acoustic-only，即 `ls` 和 `acoustic_ekf`。
- UWB、IMU、fusion：保留为后续多模态扩展，默认关闭，不作为当前声学主线结果。

这套代码的价值是指导全站仪实测实验设计和数据质量诊断；它不是完整声场仿真，也不能单独证明真实声学模组精度。

字段级别的最新解释请以 `docs/code_field_dictionary_2026-07-04.md` 和 `docs/naming_audit_2026-07-04.md` 为准，尤其是 tracking5 里的 `main_method` / `raw_method` / `tof_doa_error_m`。

## 2. 当前代码文件地图

| 文件 | 作用 | 是否主线 | 初学者能否先跳过 |
|---|---|---:|---:|
| `dynamic_cart_sim.py` | 动态小车轻量仿真入口，生成 `results.csv` / `summary.csv` / 图 | 是 | 否 |
| `dynamic_cart_sensors.py` | Acoustic / UWB / IMU 传感器测量生成模块 | 是 | 否 |
| `dynamic_cart_estimators.py` | LS、RangeEKF、FusionEKF 估计器 | 是 | 否 |
| `dynamic_cart_utils.py` | 距离计算、range-only LS、CSV 诊断字符串工具 | 是 | 否 |
| `replay_acoustic_experiment.py` | 真实声学日志 replay 入口 | 是 | 否 |
| `real_data_io.py` | 读取 anchor config、全站仪 truth、声学 log，并做 truth 插值 | 是 | 否 |
| `check_acoustic_replay_inputs.py` | replay 前的数据质量检查 | 是 | 否 |
| `analyze_dynamic_cart_results.py` | 批量结果汇总、sanity check、画图、报告 | 是 | 可第 2 阶段看 |
| `init_acoustic_experiment_folder.py` | 初始化真实实验目录模板 | 是 | 可第 2 阶段看 |
| `run_dynamic_cart_acoustic_factor_sweeps.sh` | acoustic-only 正式单因素消融脚本 | 是 | 可先会用 |
| `run_dynamic_cart_factor_sweeps.sh` | 旧多模态初步消融脚本 | 否，历史/扩展 | 可以先跳过 |
| `gcc_srp_room_sim.py` | ring9 / tracking5 / fusion4 声场与定位主脚本 | 另一条主线 | dynamic_cart 接管时可先跳过 |
| `README.md` | 中文总说明和常用命令 | 是 | 否 |
| `experiment_report_*.md` | 每日实验记录 | 是 | 可按需查 |

注意：`dynamic_cart_sim.py` 中仍保留了部分早期本地函数/类，例如本地 `RangeEKF`、`range_ls`、`simulate_measurements`。当前主流程已经优先使用 `dynamic_cart_sensors.py` 和 `dynamic_cart_estimators.py` 里的模块化实现。这是历史包袱，不要一上来就重构。

## 3. 主程序入口解释

### 3.1 `dynamic_cart_sim.py`

用途：运行轻量动态小车仿真。

输入：
- 轨迹：`--trajectory line|rectangle|s_curve`
- 速度和时长：`--speed-mps`、`--duration-s`、`--output-rate-hz`
- anchor：`--anchors "0,0;6,0;6,4;0,4"`
- 声学误差：`--acoustic-range-sigma-m`、`--tof-offset-m`、`--tof-offset-samples`
- 动态误差：`--measurement-delay-s`、`--measurement-mode sync|polling`、`--poll-interval-s`
- 失效误差：`--dropout-prob`、`--nlos-prob`、`--nlos-bias-min-m`、`--nlos-bias-max-m`
- 可选多模态：`--enable-uwb`、`--enable-imu`、`--enable-fusion`

输出：
- `results.csv`：逐帧 truth、LS、EKF、anchor 测距、gating 诊断。
- `summary.csv` / `summary.json`：按方法统计 mean、p95、valid frame rate 等。
- `run_config.json`：运行配置。
- 图：轨迹、误差随时间、CDF、anchor range、NLOS/dropout。

典型命令：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --speed-mps 0.5 \
  --duration-s 10 \
  --output-rate-hz 10 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/example_acoustic_only \
  --overwrite
```

适合：
- 快速验证 delay / polling / NLOS / dropout 对动态定位的影响。
- 生成 acoustic-only 消融实验。

不适合：
- 证明真实声学硬件精度。
- 模拟超声波传播、多径、ring9 DOA、matched filter 细节。

### 3.2 `replay_acoustic_experiment.py`

用途：读取真实实验数据，用同一套 LS / acoustic EKF 输出定位误差。

输入：
- `--anchor-config`：全站仪测得的 anchor 坐标。
- `--truth-csv`：全站仪 prism/tag 真值轨迹。
- `--acoustic-log`：声学模组输出的 range 日志。
- `--group-window-s`：把异步 anchor 测距聚合成一个定位帧的时间窗口。
- `--range-sigma-m`、`--range-gate-m`：EKF gating 参数。

输出：
- `results.csv`
- `summary.csv` / `summary.json`
- `raw_range_measurements_with_truth.csv`
- `range_error_by_anchor.csv`
- `replay_diagnostics.csv`
- `ekf_vs_ls_debug.csv`
- 轨迹叠加、误差时间图、range error 图。

典型命令：

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/test_example \
  --overwrite
```

适合：
- 全站仪真值验证。
- 先看每个 anchor 的测距误差，再看轨迹定位误差。

不适合：
- 输入文件字段不完整时直接跑。
- 时间戳严重不同步但还想做精确动态评价。

### 3.3 `check_acoustic_replay_inputs.py`

用途：replay 前的数据体检。先发现字段、时间戳、anchor id、range 合法性问题，避免把数据格式错误误判为算法问题。

输入：
- `--anchor-config`
- `--truth-csv`
- `--acoustic-log`
- `--out`

输出：
- `input_check_report.md`
- `input_check_summary.json`
- `anchor_quality.csv`
- `timestamp_quality.csv`
- `preliminary_range_error_by_anchor.csv`

典型命令：

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay_input_check/test_example \
  --overwrite
```

适合：
- 每次真实实验数据进 replay 前必须运行。

不适合：
- 替代最终定位评估。它只做输入质量和初步 range sanity。

### 3.4 `analyze_dynamic_cart_results.py`

用途：读取单 case 或 batch 结果，生成消融表、sanity check 表和分析报告。

输入：
- 默认会读 `results/dynamic_cart_simulation/current/dynamic_cart_sim/`、`results/dynamic_cart_simulation/current/dynamic_cart_sim_batch_smoke/`。
- 也可以通过 `--input-dirs` 指定任意 batch/case 目录。

输出：
- `dynamic_cart_analysis_report.md`
- `sanity_check_table.csv`
- `method_comparison_table.csv`
- `speed_sweep_table.csv`
- `polling_sweep_table.csv`
- 可选：`delay_sweep_table.csv`、`nlos_dropout_table.csv`
- 多张 PNG 图。

典型命令：

```bash
.venv/bin/python code/dynamic_cart_simulation/analyze_dynamic_cart_results.py \
  --input-dirs results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/20260704_163114 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_analysis/20260704_163114_acoustic_factor_sweeps \
  --overwrite
```

适合：
- 组会图表整理。
- 检查 speed / polling / delay / NLOS / dropout 是否符合预期。

不适合：
- 替代逐 case debug。异常时仍要回看原始 `results.csv`。

## 4. dynamic_cart 仿真数据流

简化流程：

```text
CLI args
  -> build_config()
  -> trajectory_state(t)
  -> AcousticRangeSensor.generate()
       true state at t_meas
       true range
       + TOF offset
       + Gaussian noise
       + dropout
       + NLOS positive bias
  -> RangeOnlyLSLocalizer.estimate()
  -> RangeEKF.predict()
  -> RangeEKF.update_ranges()
       per-anchor innovation gating
       prefit consistency check
       optional position fallback
  -> results.csv
  -> summary.csv / plots / run_config.json
```

默认情况下只运行：

- `ls`
- `acoustic_ekf`

只有显式传入 `--enable-uwb` 才会输出 `uwb_ekf`。只有同时传入 `--enable-uwb --enable-imu --enable-fusion`，才会输出 `fusion_ekf`。

## 5. replay 实测数据流

简化流程：

```text
anchor_config.yaml
  -> read_anchor_config()

total_station_truth.csv
  -> read_total_station_truth()
  -> derive x_tag/y_tag/z_tag if needed

acoustic_log.csv
  -> read_acoustic_log()
  -> compute_range_errors()
       interpolate truth to each measurement timestamp
       range_true_i(t)
       range_error_i = range_meas_i - range_true_i

frame timestamps from acoustic log
  -> latest_measurements() within group_window_s
  -> RangeOnlyLSLocalizer
  -> RangeEKF
  -> replay outputs
```

为什么要先做 truth 插值：

真实声学测距通常不是严格同步的。同一帧内每个 anchor 可能有自己的测量时间。每条 range error 必须用它自己的 timestamp 去插值全站仪真值，否则动态实验中会把时间误差误判为测距误差。

为什么第一批真实数据先看 `range_error_by_anchor.csv`：

- 如果某个 anchor 的 range bias 已经很大，轨迹误差再好看也不可信。
- 如果某个 anchor valid ratio 很低，LS/EKF 可能只是靠剩余 anchor 勉强定位。
- 如果 range error 随时间跳变，优先查同步、触发、NLOS、日志字段，而不是调 EKF。

## 6. 核心类和函数解释

### 6.1 `AcousticRangeSensor`

文件位置：`dynamic_cart_sensors.py::AcousticRangeSensor.generate`

输入：
- `cfg`
- `anchors`
- 当前输出时刻 `t`
- 随机数 `rng`
- `trajectory_fn`

输出：
- `true_ranges`
- `acoustic`
- `valid`
- `nlos`
- `nlos_bias`
- `dropout_reason`

核心逻辑：
- sync 模式：每个 anchor 使用同一输出时刻。
- polling 模式：第 i 个 anchor 使用 `t + i * poll_interval_s - measurement_delay_s`。
- 计算真实 range 后叠加 TOF offset、NLOS 正偏差、高斯噪声。
- dropout 会让该 anchor 的测距变为无效。

可能错误：
- `poll_interval_s` 过大时，同一定位帧内 anchor 实际对应不同车位置。
- `measurement_delay_s` 非零时，输出时刻和测量时刻不一致。
- `nlos` 是仿真标签，只能用于事后诊断，不能作为估计器输入。

调试字段：
- `anchor_i_range_true`
- `anchor_i_range_acoustic_meas`
- `anchor_i_valid`
- `anchor_i_nlos`
- `anchor_i_nlos_bias_m`

### 6.2 `UWBRangeSensor`

文件位置：`dynamic_cart_sensors.py::UWBRangeSensor.generate`

输入/输出类似 Acoustic，但只加 UWB 高斯噪声。默认不启用。

适用边界：
- 这是 future optional module。
- 当前 acoustic-only 论文/组会主线不要把它混进主结果。

### 6.3 `IMUSensor`

文件位置：`dynamic_cart_sensors.py::IMUSensor.generate`

输入：
- true speed / yaw
- IMU 噪声配置

输出：
- `speed`
- `yaw`
- `vx`
- `vy`
- `speed_sigma`

注意：
- 当前 IMU 直接由 truth 加噪声生成，只是轻量先验，不是完整惯导仿真。

### 6.4 `RangeOnlyLSLocalizer`

文件位置：`dynamic_cart_estimators.py::RangeOnlyLSLocalizer`

输入：
- anchor 坐标
- range 测量
- valid mask
- 可选 true_xy，仅用于 error 评估

输出：
- `xy`
- `x`
- `y`
- `error`
- `reason`

核心逻辑：
- 调用 `dynamic_cart_utils.range_ls()` 做 Gauss-Newton range-only 定位。
- 保存上一次估计作为下一次初值。

可能错误：
- 有效 anchor 少于 3 时无法 2D 定位。
- anchor 几何退化会导致病态或奇异。
- 大 NLOS 假峰会把 LS 拉偏。

### 6.5 `RangeEKF`

文件位置：`dynamic_cart_estimators.py::RangeEKF`

状态：

```text
x = [px, py, vx, vy]
```

主要方法：
- `predict(dt)`：常速度模型预测。
- `update_ranges(...)`：逐 anchor range update，带 innovation gating。
- `update_velocity(...)`：可选 IMU 速度伪观测。

核心 gating：

```text
pred_range_i = norm([px, py] - anchor_i)
residual_i = range_meas_i - pred_range_i
gate_i = max(3 * sigma, 0.05) with covariance adaptation and range_gate_m cap
if abs(residual_i) > gate_i:
    reject anchor_i
```

NLOS 问题：
- NLOS 假峰通常表现为正残差。
- 代码同时拒绝过大的正残差和负残差。
- 当 anchor 数 >= 4 时，允许做 prefit consistency，尝试识别最坏 anchor。

调试字段：
- `acoustic_accepted_count`
- `acoustic_rejected_count`
- `acoustic_rejected_anchor_ids`
- `acoustic_reject_reasons`
- `max_acoustic_innovation_m`
- `mean_acoustic_innovation_m`
- `positive_large_acoustic_residual_anchor_ids`

### 6.6 `FusionEKF`

文件位置：`dynamic_cart_estimators.py::FusionEKF`

输入：
- acoustic ranges
- optional UWB ranges
- optional IMU prior

核心逻辑：
- 内部复用 `RangeEKF`。
- acoustic 和 UWB 分开 update/gating。
- IMU 先作为速度伪观测进入。

边界：
- 默认不运行。
- 必须同时 `--enable-uwb --enable-imu --enable-fusion`。
- 当前它是后续多模态研究预留，不是 acoustic-only 主线。

### 6.7 truth 插值函数

文件位置：`real_data_io.py::interpolate_truth`

输入：
- truth DataFrame
- 任意 timestamps

输出：
- 对应 timestamp 上的 `x_tag/y_tag/z_tag/yaw`

核心逻辑：
- 使用 `np.interp` 做线性插值。

可能错误：
- acoustic 时间超出 truth 时间范围时，`np.interp` 会使用边界值，存在外推风险。必须先跑 input check。

### 6.8 acoustic log grouping/window

文件位置：`replay_acoustic_experiment.py::latest_measurements`

输入：
- raw range log
- 当前帧时刻 `frame_t`
- anchor ids
- `group_window_s`

输出：
- 每个 anchor 在 `[frame_t - group_window_s, frame_t]` 内最近一条有效测距。

风险：
- 窗口太小：可用 anchor 少于 3。
- 窗口太大：同一帧内 anchor 测量时间跨度大，动态误差增加。

调试字段：
- `max_anchor_time_span_s`
- `anchor_time_span_warning`
- `anchor_i_measurement_timestamp_s`

### 6.9 summary stats

位置：
- `dynamic_cart_sim.py::write_summary`
- `replay_acoustic_experiment.py::write_summary`
- `analyze_dynamic_cart_results.py`

核心指标：
- `mean_error_m`
- `rmse_m`
- `median_error_m`
- `p90_error_m`
- `p95_error_m`
- `p99_error_m`
- `max_error_m`
- `valid_frame_rate`

### 6.10 plotting

位置：
- `dynamic_cart_sim.py::write_plots`
- `replay_acoustic_experiment.py::write_plots`
- `analyze_dynamic_cart_results.py::save_*`

用途：
- 轨迹 overlay
- error vs time
- range error vs time/histogram
- method comparison
- speed/polling/delay 消融图

注意：
- 图只用于解释趋势，关键结论仍要回到 CSV。

## 7. 核心算法说明

### 7.1 Range-only LS

目标函数：

```text
min_x sum_i ( ||x - a_i|| - d_i )^2
```

其中：
- `x = [px, py]`
- `a_i` 是第 i 个 anchor 位置
- `d_i` 是第 i 个测距值

Gauss-Newton 形式：

```text
residual_i = pred_i - d_i
pred_i = ||x - a_i||
J_i = (x - a_i) / pred_i
solve J * step = -residual
x <- x + step
```

至少需要 3 个有效 anchor。四边形 anchor 几何通常比近共线几何稳定。

### 7.2 EKF 状态和预测

状态：

```text
[px, py, vx, vy]
```

预测模型：

```text
px <- px + vx * dt
py <- py + vy * dt
vx <- vx
vy <- vy
```

矩阵：

```text
F = [[1,0,dt,0],
     [0,1,0,dt],
     [0,0,1,0 ],
     [0,0,0,1 ]]
```

### 7.3 EKF range update

观测模型：

```text
h_i(x) = sqrt((px - ax_i)^2 + (py - ay_i)^2)
```

Jacobian：

```text
H_i = [(px - ax_i)/h_i, (py - ay_i)/h_i, 0, 0]
```

更新前先做逐 anchor gating。被拒绝的 anchor 不进入 EKF update。

### 7.4 NLOS 和逐 anchor gating

NLOS 假峰一般使 range 偏大。最危险情况是整帧把假 range 当真 range 做 EKF update，会把滤波器拉飞。

当前策略：

1. 对每个 anchor 计算 prediction residual。
2. 残差超过 gate 则拒绝该 anchor。
3. anchor 数 >= 4 时，做 prefit consistency，允许剔除最不一致 anchor。
4. acoustic 与 UWB 在 FusionEKF 中分开 gating，避免 acoustic NLOS 污染 UWB。

### 7.5 replay 中的 EKF 初始化

真实 replay 不能用 truth 直接初始化成“看起来很准”。当前默认：

1. 第一帧如果 LS 有效，用 first LS 初始化 EKF 位置。
2. 第二个有效 LS 和第一帧 LS 做差分，初始化速度。
3. 后续再 predict/update。

这比用 truth first sample 更接近真实实验。

### 7.6 delay 与 polling 动态误差

延迟误差近似：

```text
position_error ≈ speed * measurement_delay
```

例如小车 1 m/s、延迟 0.1 s，单纯时间错位就可能带来约 0.1 m 位置误差。

polling 误差来自同一定位帧内不同 anchor 的测量时刻不一致：

```text
max_anchor_time_span_s ≈ (anchor_count - 1) * poll_interval_s
dynamic_error scale ≈ speed * max_anchor_time_span_s
```

所以真实实验必须记录每个 anchor 的原始测量 timestamp。

## 8. 关键变量命名表

| 变量 | 含义 | 常见位置 |
|---|---|---|
| `timestamp` | 输出帧或测量行的时间戳，视 CSV 而定 | 仿真/replay |
| `frame_output_timestamp_s` | replay 定位帧输出时间 | `results.csv` |
| `measurement_timestamp_s` | 某条测量真实发生时间的泛称 | 文档/诊断 |
| `anchor_i_measurement_timestamp_s` | 第 i 个 anchor 被用于当前帧的测距时间 | replay `results.csv` |
| `max_anchor_time_span_s` | 当前帧内最早和最晚 anchor 测量时间差 | replay |
| `range_true_m` | 真值距离，泛称 | 分析 |
| `range_meas_m` | 测得距离，泛称 | 分析 |
| `range_error_m` | `range_meas - range_true`，带符号 | range 诊断 |
| `error_ls` | LS 位置误差 | 仿真/replay |
| `error_acoustic_ekf` | 声学 EKF 位置误差 | 仿真/replay |
| `acoustic_accepted_count` | EKF 本帧接受的声学 anchor 数 | EKF 诊断 |
| `acoustic_rejected_count` | EKF 本帧拒绝的声学 anchor 数 | EKF 诊断 |
| `acoustic_rejected_anchor_ids` | 被拒绝 anchor id 列表 | EKF 诊断 |
| `acoustic_reject_reasons` | 每个被拒绝 anchor 的原因 | EKF 诊断 |
| `fallback_used` | replay 中 EKF 是否使用 LS fallback | replay |
| `fallback_reason` | fallback 原因 | replay |
| `anchor_i_nlos` | 仿真 NLOS 标签，只能事后诊断 | 仿真 |
| `anchor_i_valid` | 当前 anchor 测距是否可用 | 仿真/replay |

## 9. 容易误解的变量

- `valid_anchor_count`：表示原始可用测距数量，不等于 EKF 实际接受数量。EKF 实际看 `acoustic_accepted_count`。
- `anchor_i_nlos`：仿真真值标签，不允许进入估计器判断。
- `range_error_m`：通常是带符号误差，不是绝对误差。
- `timestamp`：在不同文件里可能代表测量行时间或输出帧时间。replay 中要优先看 `anchor_i_measurement_timestamp_s`。
- `measurement_delay_s`：表示输出时刻看到的是过去目标状态，不是简单给 range 加常数。
- `tof_offset_samples`：会按 `samples / sample_rate * sound_speed` 转成米。
- `error_acoustic_ekf`：如果 EKF 初始化或 gating 不合理，可能比 LS 差；不是天然更好。
- `summary.csv`：是聚合结果，不能解释单帧异常。
- `enable_fusion`：单独传入不够，代码要求同时启用 UWB 和 IMU 后 FusionEKF 才真正输出。
- `run_dynamic_cart_factor_sweeps.sh`：旧多模态初步结果，不是当前 acoustic-only 主线。

## 10. acoustic-only 边界

默认命令只输出 acoustic-only：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py --out results/dynamic_cart_simulation/current/dynamic_cart_sim/demo --overwrite
```

默认输出方法：

- `ls`
- `acoustic_ekf`

显式启用 optional fusion：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --enable-uwb \
  --enable-imu \
  --enable-fusion \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/optional_fusion_demo \
  --overwrite
```

是否污染 acoustic-only：

- 正常不会。`summary.csv` 只有启用后才会出现 `uwb_ekf` / `fusion_ekf`。
- 分析脚本会把 optional methods 作为扩展方法，而不是当前主线。

## 11. replay 当前限制

1. 只做 2D 定位，z 主要用于计算 true range。
2. anchor 必须至少 4 个，但 LS/EKF 每帧至少需要 3 个有效 range。
3. 异步测量第一版采用窗口聚合，不是严格事件驱动 EKF。
4. truth 插值是线性插值，高速/急转弯时需要更高频全站仪数据。
5. `np.interp` 对超出 truth 时间范围的 timestamp 会取边界值，所以必须先用 input check 看 overlap。
6. yaw 缺失时，prism-to-tag offset 只做平移补偿，不做旋转补偿。
7. EKF 噪声参数需要实测标定，当前默认值只是初始工程值。
8. range gating 依赖预测状态，EKF 已经跑偏时 gating 也可能变差。
9. `group_window_s` 太大会引入动态时序误差，太小会导致 anchor 数不足。
10. 示例数据不能代表真实系统性能。

## 12. 代码风险清单

### 高风险

1. 时间戳定义混乱会直接造成厘米到米级误差。
2. replay 中 acoustic 超出 truth 时间范围时，插值边界值可能掩盖问题。
3. `group_window_s` 设置不当会把异步误差伪装成定位误差。
4. NLOS/dropout 标签不能作为 estimator 输入，否则会发生真值泄漏。
5. 全站仪 prism 到 tag 的 offset 若未正确补偿，会产生系统偏差。

### 中风险

6. `dynamic_cart_sim.py` 中有旧本地实现和新模块实现并存，后续维护容易改错位置。
7. EKF gating 参数未经过真实硬件标定。
8. anchor 几何差或接近共线时 LS 会不稳定。
9. polling 模式下同一帧 anchor 时间跨度可能过大。
10. UWB/IMU/fusion 仍是 optional preliminary，不适合作为当前主结论。
11. `range_error_m` 是 signed error，画论文图时应明确是否用 abs/RMSE。

### 低风险

12. 图表只是辅助，异常帧仍需查 CSV。
13. 简易 YAML parser 支持的 YAML 语法有限，不要写复杂嵌套。
14. Windows 路径/换行未重点测试。
15. 部分历史运行目录可能是旧逻辑生成，不能和当前结果混合比较。

## 13. 人工读代码顺序

第 1 天：
- 读 `dynamic_cart_sim.py` 的 `build_parser()`、`build_config()`、`run_case()`。
- 跑一条 acoustic-only ideal sanity。
- 对照 `results.csv` 看 `x_true/y_true`、`x_est_ls/y_est_ls`、`x_est_acoustic_ekf/y_est_acoustic_ekf`。

第 2 天：
- 读 `dynamic_cart_estimators.py`。
- 手推一遍 `RangeEKF.update_ranges()`。
- 对照 `results.csv` 看 accepted/rejected。

第 3 天：
- 读 `replay_acoustic_experiment.py`。
- 读 `real_data_io.py`。
- 对照 example replay 输出。

第 4 天：
- 读 `check_acoustic_replay_inputs.py`。
- 用真实数据前先跑检查。

第 5 天：
- 读 `analyze_dynamic_cart_results.py`。
- 学会从 batch summary 走回单 case `results.csv`。

## 14. 最小人工验证清单

以下命令是接管前必须会跑的 8 条。若目录已存在且不想覆盖，请更换 `--out`。

### 14.1 py_compile

```bash
.venv/bin/python -m py_compile \
  dynamic_cart_sim.py dynamic_cart_sensors.py dynamic_cart_estimators.py dynamic_cart_utils.py \
  real_data_io.py replay_acoustic_experiment.py check_acoustic_replay_inputs.py \
  analyze_dynamic_cart_results.py init_acoustic_experiment_folder.py
```

预期：无输出、退出码为 0。

### 14.2 acoustic-only ideal sanity

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --duration-s 5 \
  --output-rate-hz 10 \
  --acoustic-range-sigma-m 0 \
  --dropout-prob 0 \
  --nlos-prob 0 \
  --measurement-delay-s 0 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/sanity_ideal_rectangle_acoustic_only \
  --overwrite
```

预期：`ls` 接近 0 误差，`acoustic_ekf` 也接近 0。

### 14.3 acoustic noise sanity

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --duration-s 5 \
  --output-rate-hz 10 \
  --acoustic-range-sigma-m 0.01 \
  --dropout-prob 0 \
  --nlos-prob 0 \
  --measurement-delay-s 0 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/sanity_acoustic_noise_only_acoustic_only \
  --overwrite
```

预期：误差约为厘米级，EKF 通常略平滑。

### 14.4 delay sanity

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory line \
  --speed-mps 1.0 \
  --duration-s 5 \
  --output-rate-hz 10 \
  --acoustic-range-sigma-m 0 \
  --dropout-prob 0 \
  --nlos-prob 0 \
  --measurement-delay-s 0.1 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/sanity_delay_only_acoustic_only \
  --overwrite
```

预期：误差量级接近 `speed * delay = 0.1 m`。

### 14.5 polling sanity

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory line \
  --speed-mps 1.0 \
  --duration-s 5 \
  --output-rate-hz 10 \
  --measurement-mode polling \
  --poll-interval-s 0.05 \
  --acoustic-range-sigma-m 0 \
  --dropout-prob 0 \
  --nlos-prob 0 \
  --measurement-delay-s 0 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/sanity_polling_only_acoustic_only \
  --overwrite
```

预期：误差随 polling interval 增大而增大。

### 14.6 NLOS sanity

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --duration-s 5 \
  --output-rate-hz 10 \
  --acoustic-range-sigma-m 0.005 \
  --dropout-prob 0 \
  --nlos-prob 0.1 \
  --nlos-bias-min-m 0.2 \
  --nlos-bias-max-m 0.8 \
  --measurement-delay-s 0 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/sanity_nlos_only_acoustic_only \
  --overwrite
```

预期：不会出现 acoustic EKF 被假峰拉飞到米级；`acoustic_rejected_count` 应能反映部分拒绝。

### 14.7 example input check

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay_input_check/test_example \
  --overwrite
```

预期：生成 `input_check_report.md`。示例数据可能有 truth rate warning，但不应有致命 FAIL。

### 14.8 example replay

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/test_example_after_review \
  --overwrite
```

预期：生成 `results.csv`、`summary.csv`、`range_error_by_anchor.csv` 和图；示例 replay 中 EKF 不应明显劣于 LS。

## 15. 不建议现在做的事

- 不建议现在重写 C++：当前风险主要在数据定义、时间戳、标定和实验流程，不在 Python 性能。
- 不建议现在继续扩 UWB/IMU：当前主线是声学和全站仪验证，多模态会稀释问题定位。
- 不建议现在加入复杂声场：dynamic_cart 是轻量几何误差注入工具，不是 pyroomacoustics 声场仿真。
- 不建议现在直接做高速动态实验：先做静态点、低速直线、低速矩形，确认时间戳和 range bias。
- 不建议没有全站仪真值就评价定位精度：没有 truth 时只能做内部一致性，不能称为真实定位误差。

## 16. 当前接管建议

最先读的 5 个文件：

1. `README.md`
2. `dynamic_cart_sim.py`
3. `dynamic_cart_estimators.py`
4. `replay_acoustic_experiment.py`
5. `check_acoustic_replay_inputs.py`

暂时可以不看的模块：

- `gcc_srp_room_sim.py` 的 tracking5/fusion4 细节。
- optional `FusionEKF` 的深入调参。
- 旧多模态 factor sweep 输出。
- 历史 archive 中的早期 debug 结果。

当前最大风险：

真实实验中的时间戳、anchor 坐标、prism-to-tag offset 和 range bias。如果这些基础数据错了，后面的 LS/EKF 调参都会变成“调错对象”。

