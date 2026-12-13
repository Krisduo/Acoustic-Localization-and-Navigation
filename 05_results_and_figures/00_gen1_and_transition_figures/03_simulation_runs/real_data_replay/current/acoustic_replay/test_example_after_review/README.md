# acoustic replay result

## 输入

- anchor_config: `configs/example_anchor_config.yaml`
- total_station_truth: `examples/example_total_station_truth.csv`
- acoustic_log: `examples/example_acoustic_log.csv`

## 当前实现限制

- 第一版定位 replay 按每个 frame timestamp 聚合最近 `0.05` 秒内每个 anchor 的最新有效 range。
- 每条 range 的原始 timestamp 已保留在 `anchor_<id>_range_timestamp` 和 `raw_range_measurements_with_truth.csv`。
- `frame_output_timestamp_s` 是定位输出时刻；`anchor_<id>_measurement_timestamp_s` 是每条 range 的原始测量时刻。
- `max_anchor_time_span_s` 用于诊断同一定位帧中不同 anchor 测量的最大时间跨度。
- EKF 初始化策略：`ekf_init_from_first_ls=True`。
- EKF 是 acoustic-only 2D RangeEKF；z 用于真值 range error 计算，定位输出当前为 x/y。
- 若 truth 缺 yaw，则 prism_to_tag_offset 只做平移补偿。

## warnings

