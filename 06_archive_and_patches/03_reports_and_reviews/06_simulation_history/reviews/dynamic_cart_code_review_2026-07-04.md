# dynamic_cart acoustic-only / replay 代码审查报告

日期：2026-07-06

## 1. 审查范围

本轮审查覆盖：

- `dynamic_cart_sim.py`
- `dynamic_cart_sensors.py`
- `dynamic_cart_estimators.py`
- `dynamic_cart_utils.py`
- `real_data_io.py`
- `replay_acoustic_experiment.py`
- `analyze_dynamic_cart_results.py`
- `run_dynamic_cart_acoustic_factor_sweeps.sh`
- `README.md`
- `reports/daily/experiment_report_2026-07-04.md`

未修改：

- `gcc_srp_room_sim.py`
- tracking5 / fusion4 相关逻辑
- 旧 `results/acoustic_simulation/current/`、`results/acoustic_simulation/archive/` 实验结果

## 2. 当前代码结构

`dynamic_cart` 当前分为四类：

- 传感器：`dynamic_cart_sensors.py`
  - `AcousticRangeSensor`
  - `UWBRangeSensor`
  - `IMUSensor`
- 估计器：`dynamic_cart_estimators.py`
  - `RangeOnlyLSLocalizer`
  - `RangeEKF`
  - `FusionEKF`
- 工具：`dynamic_cart_utils.py`
  - `range_ls`
  - `ranges_from_xy`
  - anchor 诊断字符串格式化
- 真实数据 replay：
  - `real_data_io.py`
  - `replay_acoustic_experiment.py`

## 3. acoustic-only 主线边界

`dynamic_cart_sim.py` 默认只输出：

- `ls`
- `acoustic_ekf`

默认不输出：

- `uwb_ekf`
- `fusion_ekf`

这满足当前主动超声 / 声学模组 / 全站仪真值验证主线。

## 4. optional UWB/IMU/fusion 模块边界

UWB、IMU、fusion 代码保留，但必须显式开启：

```bash
--enable-uwb --enable-imu --enable-fusion
```

其中：

- `--enable-uwb` 才输出 `uwb_ekf`
- `--enable-imu` 才生成 IMU speed/yaw prior
- `--enable-fusion` 只有和 `--enable-uwb --enable-imu` 同时开启时才输出 `fusion_ekf`

旧目录 `results/dynamic_cart_simulation/current/dynamic_cart_factor_sweeps/20260704_161433` 已标注为 `multimodal preliminary results`，只作为 optional multimodal 历史参考。

## 5. 统一变量命名表

| 语义 | 当前统一命名 | 说明 |
|---|---|---|
| 定位输出时刻 | `frame_output_timestamp_s` | replay 新增，兼容保留 `timestamp` |
| 原始测距时刻 | `anchor_<id>_measurement_timestamp_s` | replay 每个 anchor 单独保留 |
| 测距值 | `range_meas` / `anchor_<id>_range_acoustic_meas` | 输入日志保留 `range_meas`，输出展开为 anchor 字段 |
| 真值距离 | `range_true` / `anchor_<id>_range_true` | 按测距 timestamp 插值真值后计算 |
| 测距误差 | `range_error` / `anchor_<id>_range_error` | `range_meas - range_true` |
| 定位误差 | `error_ls`, `error_acoustic_ekf` | summary 中对应 `mean_error_m` 等统计 |
| LS 有效 anchor 数 | `ls_valid_anchor_count` | replay 新增 |
| EKF 使用 anchor 数 | `ekf_used_anchor_count` | replay 新增 |
| 聚合窗口最大时间跨度 | `max_anchor_time_span_s` | replay 新增 |
| fallback 状态 | `fallback_used`, `fallback_reason` | replay 新增 |

## 6. 已发现并修复的问题

### 6.1 replay EKF 初始化不公平

修复前：

- replay 中 EKF 从第一条 truth 位置初始化；
- 初始速度固定为 0；
- example 轨迹实际在移动；
- 第 2 帧预测位置明显滞后，导致 acoustic EKF 出现约 0.115 m 早期误差；
- summary 被早期误差污染，表现为 EKF 明显劣于 LS。

修复后：

- 新增 `--ekf-init-from-first-ls`，默认开启；
- 第一帧 LS 有效时，用第一帧 LS 初始化 EKF；
- 第二帧 LS 有效时，用前两帧 LS 差分初始化 EKF 速度；
- 第一帧初始化不做 range update，避免重复使用同一批 range 造成诊断混乱。

### 6.2 replay 缺少异步聚合诊断

修复后新增：

- `frame_output_timestamp_s`
- `anchor_<id>_measurement_timestamp_s`
- `max_anchor_time_span_s`
- `anchor_time_span_warning`

### 6.3 replay 缺少 LS/EKF 公平性诊断

修复后新增：

- `ls_valid_anchor_count`
- `ekf_used_anchor_count`
- `fallback_used`
- `fallback_reason`
- `ekf_initialized`
- `ekf_init_source`

### 6.4 replay 缺少 debug 输出

修复后新增：

- `replay_diagnostics.csv`
- `ekf_vs_ls_debug.csv`
- `ekf_vs_ls_error_gap.png`
- `anchor_time_span_vs_error.png`
- `innovation_vs_error.png`

> 最新字段字典和命名风险清单请以 `docs/code_field_dictionary_2026-07-04.md` 与 `docs/naming_audit_2026-07-04.md` 为准。

## 7. replay EKF 劣于 LS 的原因分析

主要原因不是 range 误差，也不是 gating 拒绝好观测。

证据：

- example 中 `max_anchor_time_span_s = 0`，不存在异步聚合时间跨度问题；
- 修复后 `acoustic_rejected_count = 0`，不存在 gating 误拒；
- 每个 anchor 的 range error 约为毫米到厘米级；
- 修复前 EKF 第 2 帧误差最大，符合“零速度初始化导致预测滞后”的现象。

因此，根因是 replay EKF 初始化策略不适合真实轨迹 replay：它没有利用第一帧/前两帧观测初始化位置和速度，而 LS 每帧直接用当前 range 求解。

## 8. 当前 replay 限制

- 第一版定位 replay 仍按 `--group-window-s` 聚合每个 anchor 最近一条有效 range；
- 还不是严格逐 range 到达时异步 EKF update；
- 定位输出为 2D x/y，z 只用于真值 range error 计算；
- `anchor_config.yaml` 使用轻量解析器，不依赖 PyYAML，仅覆盖当前约定字段；
- `dynamic_cart_sim.py` 中仍保留早期本地 `range_ls` / `RangeEKF` 定义，当前主流程已使用 `dynamic_cart_estimators.py`，后续可进一步删除旧定义以减少冗余。

## 9. 验证命令

语法检查：

```bash
.venv/bin/python -m py_compile \
  dynamic_cart_sim.py \
  dynamic_cart_sensors.py \
  dynamic_cart_estimators.py \
  dynamic_cart_utils.py \
  real_data_io.py \
  replay_acoustic_experiment.py \
  analyze_dynamic_cart_results.py
```

example replay：

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/test_example_after_review \
  --overwrite
```

## 10. 验证结果

修复前后 example replay 对比：

| method | mean before | mean after | p95 before | p95 after |
|---|---:|---:|---:|---:|
| ls | 0.005538 | 0.005538 | 0.009699 | 0.009699 |
| acoustic_ekf | 0.027264 | 0.005539 | 0.093685 | 0.009708 |

诊断结果：

| 指标 | 数值 |
|---|---:|
| acoustic accepted rate | 1.0 |
| acoustic rejected rate | 0.0 |
| max_anchor_time_span_s max | 0.0 |
| fallback_frame_rate | 0.0 |

## 11. 是否可以接真实全站仪数据

可以进入真实全站仪 / 声学数据采集准备阶段。

建议采集时必须保证：

- anchor 配置中的 `id` 和声学日志 `anchor_id` 完全一致；
- 声学日志记录每条 range 的原始 timestamp；
- 全站仪 truth CSV 至少包含 `timestamp, x_prism, y_prism, z_prism` 或直接包含 `x_tag, y_tag, z_tag`；
- 若 tag 与棱镜存在偏移，应记录 yaw，否则只能做平移补偿；
- 第一批真实数据先用短路径和慢速运动验证 timestamp 对齐、range bias、anchor id 映射。
