# 字段字典与语义说明

本文档用于人工接管当前声学定位与 dynamic_cart / replay 代码时，快速判断每个 CSV 字段到底在表达什么。

## 1. 字段命名总说明

当前仓库里同时存在三类字段：

1. 当前主指标字段。它们直接反映当前算法分支的主要结果，应优先用于报告、作图和调参。
2. 历史兼容字段。它们是早期版本写入 CSV 的名字，后续为了不破坏旧 results.csv / summary.csv / analysis 脚本而保留。
3. 诊断字段。它们不是主结果，只用于解释为什么某帧被拒绝、为什么 EKF 接管、为什么 replay 时间窗不一致。

因此，不能为了“统一命名”直接删字段，也不能把旧字段简单理解成当前主指标。

当前阶段的总原则是：

- tracking5 里优先看 `main_method` / `raw_method` / `main_error_m`。
- dynamic_cart 里优先看 `error_ls` / `error_acoustic_ekf` 以及对应的 accepted / rejected 统计。
- replay 里优先看 `range_error_by_anchor.csv`、`error_ls`、`error_acoustic_ekf` 和 `max_anchor_time_span_s`。

## 2. tracking5 字段字典

下表列出 tracking5 `results.csv` 的核心字段。

| 字段名 | 推荐解释 | 单位 | 是否当前主指标 | 是否历史遗留/可能误导 | 注意事项 |
|---|---|---|---|---|---|
| `main_method` | 请求的主方法策略，例如 `range_only`、`range_bearing_validated`、`range_bearing_all`、`auto` | 无 | 是 | 否 | 表示“希望优先用什么”，不是最终落地结果 |
| `raw_method` | 实际落地的主结果分支 | 无 | 是 | 否 | 这是当前最应优先看的真实方法名 |
| `range_only_error_m` | 纯 range-only 解算误差 | m | 是 | 否 | 当 `main_method=range_only` 时，这是主结果之一 |
| `raw_error_m` | 当前主结果误差，等于 `raw_method` 对应分支的误差 | m | 是 | 否 | `range_only` 场景下它与 `range_only_error_m` 一致 |
| `main_error_m` | 主结果误差的 canonical 别名 | m | 是 | 否 | 建议未来优先用它表达“当前主结果” |
| `selected_method_error_m` | 与 `main_error_m` 相同的 canonical 别名 | m | 是 | 否 | 方便后续分析脚本统一入口 |
| `tof_only_error_m` | 四模组 TOF-only 解算误差 | m | 是 | 否 | 仅在 four-ring9/fusion4 场景有意义 |
| `tof_doa_error_m` | 旧字段名；当前代码里它等于主结果误差 | m | 否 | 是 | 当 `main_method=range_only` 时，不应误读为 TOF+DOA 融合误差 |
| `ekf_error_m` | EKF 后处理结果误差 | m | 是 | 否 | 仅在 `--use-ekf` 开启时有意义 |
| `range_error_mean_m` | 模组级 range 误差均值 | m | 辅助 | 可能误导 | 它描述的是 range 误差，不是定位误差 |
| `range_abs_error_mean_m` | 模组级 range 绝对误差均值 | m | 辅助 | 否 | 非负，适合做测距质量统计 |
| `range_rmse_m` | 模组级 range RMSE | m | 辅助 | 否 | 常用于 EKF 门控尺度和稳健性判断 |
| `valid_range_anchor_count` | 通过 range 门控的 anchor 数量 | 个 | 是 | 否 | 直接影响是否能做 range-only 定位 |
| `accepted_update` | EKF 是否接受本帧更新 | 布尔 | 是 | 否 | 不是 anchor 是否可用，而是 EKF 是否真的更新 |
| `ekf_rejected_reason` | EKF 拒绝更新的原因 | 文本 | 是 | 否 | 常见值：`ekf_disabled`、`ekf_gate`、`invalid_observation` |

必须明确：

- 当 `main_method=range_only` 时，`range_only_error_m` 和 `raw_error_m` 是当前主指标。
- `tof_doa_error_m` 不应被直接解释为 TOF+DOA 融合主结果。
- 如果未来批量结果需要统一口径，应优先看 `main_error_m` 或 `selected_method_error_m`，不要再默认看 `tof_doa_error_m`。

### tracking5 里的相关辅助字段

| 字段名 | 推荐解释 | 单位 | 是否当前主指标 | 是否历史遗留/可能误导 | 注意事项 |
|---|---|---|---|---|---|
| `x_est_raw` / `y_est_raw` | 当前主方法的 2D 位置输出 | m | 是 | 否 | 与 `raw_method` 配套使用 |
| `x_est_tof_doa` / `y_est_tof_doa` | 旧名字，实质上是当前主结果的位置别名 | m | 否 | 是 | 容易让人误以为永远是 TOF+DOA |
| `x_est_ekf` / `y_est_ekf` | EKF 后处理输出 | m | 是 | 否 | 与 `ekf_error_m` 配套使用 |
| `valid_anchor_count` | 同时通过 TOF 和 DOA 的 anchor 数量 | 个 | 辅助 | 可能误导 | 不要拿它代替 `valid_range_anchor_count` |
| `anchor_valid_flags` | 每个 anchor 的综合有效性标志 | 无 | 辅助 | 否 | 适合人工排查单帧 |
| `tof_valid_flags` | 每个 anchor 的 TOF 有效性标志 | 无 | 辅助 | 否 | 只反映 range 门控 |
| `doa_valid_flags` | 每个 anchor 的 DOA 有效性标志 | 无 | 辅助 | 否 | 只反映 bearing 门控 |

## 3. dynamic_cart 字段字典

下表是 dynamic_cart `results.csv` 的核心字段。

| 字段名 | 推荐解释 | 单位 | 是否当前主指标 | 是否历史遗留/可能误导 | 注意事项 |
|---|---|---|---|---|---|
| `x_true` / `y_true` | 车辆真值位置 | m | 否 | 否 | 与全站仪真值或轨迹生成器一致 |
| `x_est_ls` / `y_est_ls` | range-only LS 结果 | m | 是 | 否 | acoustic-only 主线最基础的对照方法 |
| `error_ls` | LS 定位误差 | m | 是 | 否 | 当前 acoustic-only 最重要基线之一 |
| `x_est_acoustic_ekf` / `y_est_acoustic_ekf` | acoustic EKF 结果 | m | 是 | 否 | 只使用 acoustic range 的 EKF |
| `error_acoustic_ekf` | acoustic EKF 误差 | m | 是 | 否 | 与 `error_ls` 对比最重要 |
| `acoustic_accepted_count` | EKF 接受的 anchor 数量 | 个 | 是 | 否 | 反映 gating 后真正参与更新的数量 |
| `acoustic_rejected_count` | EKF 拒绝的 anchor 数量 | 个 | 是 | 否 | 与 accepted 一起看 |
| `acoustic_rejected_anchor_ids` | 被拒绝的 anchor 编号列表 | 文本 | 是 | 否 | 适合排查某个 anchor 是否长期异常 |
| `acoustic_reject_reasons` | 拒绝原因分布 | 文本 | 是 | 否 | 常见值有 `positive_large_residual`、`negative_large_residual` |
| `fallback_used` | 是否触发 fallback LS | 布尔 | 是 | 否 | 说明 EKF 是否退回到位置级兜底 |
| `fallback_reason` | fallback 原因 | 文本 | 是 | 否 | 常见值：`position_fallback_ls` |
| `nlos` label | NLOS 仿真标签 | 无 | 否 | 是 | 只用于仿真输出，不应喂给 estimator |
| `dropout` label | dropout 仿真标签 | 无 | 否 | 是 | 只用于仿真输出，不应喂给 estimator |
| `measurement_delay_s` | 观测延迟 | s | 是 | 否 | 影响真值对应时刻 |
| `poll_interval_s` | 轮询间隔 | s | 是 | 否 | 只在 `measurement_mode=polling` 时有意义 |
| `max_anchor_time_span_s` | 单帧内各 anchor 测量时间最大跨度 | s | 是 | 否 | 诊断异步聚合是否太松 |

## 4. replay 字段字典

replay 里最重要的是“每条原始测距什么时候测到的、聚合后什么时候输出的、误差有多大”。

| 字段名 | 推荐解释 | 单位 | 是否当前主指标 | 是否历史遗留/可能误导 | 注意事项 |
|---|---|---|---|---|---|
| `frame_output_timestamp_s` | replay 输出帧时刻 | s | 是 | 否 | 与单条原始测距的 timestamp 不同 |
| `anchor_i_measurement_timestamp_s` | 第 i 个 anchor 原始测距时刻 | s | 是 | 否 | 每个 anchor 可能不同步 |
| `max_anchor_time_span_s` | 同一输出帧里 anchor 原始测距的最大时间跨度 | s | 是 | 否 | 是判断异步聚合是否严重的关键字段 |
| `anchor_i_range_true` | 第 i 个 anchor 的真值距离 | m | 是 | 否 | 由 truth 插值得到 |
| `anchor_i_range_acoustic_meas` | 第 i 个 anchor 的声学测距值 | m | 是 | 否 | 原始日志测距值 |
| `anchor_i_range_error` | 第 i 个 anchor 的测距误差 | m | 是 | 否 | 定义为 `range_meas - range_true` |
| `range_error_by_anchor.csv` | 每个 anchor 的 range 误差统计 | CSV | 是 | 否 | 最适合先看 |
| `replay_diagnostics.csv` | replay 帧级诊断 | CSV | 是 | 否 | 看 `acoustic_accepted_count`、`max_anchor_time_span_s`、`fallback_used` |
| `ekf_vs_ls_debug.csv` | EKF 与 LS 的对比调试表 | CSV | 是 | 否 | 适合定位“为什么 EKF 比 LS 差” |

## 5. 推荐主指标

### tracking5 smoke

优先看：

- `range_only_error_m`
- `raw_error_m`
- `main_error_m`
- `range_rmse_m`
- `valid_range_anchor_count`
- `ekf_error_m`，仅当 EKF 启用时才看

### dynamic_cart acoustic-only

优先看：

- `error_ls`
- `error_acoustic_ekf`
- `acoustic_accepted_count`
- `acoustic_rejected_count`
- `p95_error_m`
- delay / polling / NLOS / dropout 对误差的影响

### real replay

优先看：

- `range_error_by_anchor.csv`
- `range_error_m`
- `error_ls`
- `error_acoustic_ekf`
- `max_anchor_time_span_s`
- `acoustic_rejected_anchor_ids`

## 6. 额外说明

- `main_error_m` / `selected_method_error_m` 是 tracking5 当前最推荐的 canonical 主结果字段。
- `tof_doa_error_m`、`error_tof_doa_m`、`fusion_error_m` 仍保留，主要是为了兼容旧 CSV 和旧分析脚本。
- 任何带有 `nlos`、`dropout`、`fallback`、`reject_reason` 的字段，优先把它们当作诊断信息，而不是 estimator 输入。
