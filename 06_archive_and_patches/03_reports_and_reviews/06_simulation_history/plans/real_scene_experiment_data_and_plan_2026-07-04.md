# 真实场景实验数据需求与实验计划

本文用于指导下一阶段真实声学定位实验。当前目标不是继续扩大仿真矩阵，而是采到能闭环验证的真实数据。现有 tracking5 只能作为旧声场链路 smoke，dynamic_cart 只是 acoustic-only 误差注入仿真，replay example 只证明接口可运行；三者都不能替代真实实验。

## 1. 真实实验总目标

第一批实验必须排在最前：静态单 anchor 测距。最小方案是 1 个 anchor、1 个 tag、3 个距离点 1 m / 3 m / 5 m、每点 10 s，用全站仪或激光测距提供 true range，最后输出 `range_error_by_anchor.csv`。只有单条 range 可信后，才进入四 anchor 静态定位和动态轨迹。

真实实验要回答以下问题：

1. 声学测距是否真的准确。
2. anchor 坐标和 anchor_id 是否正确。
3. TOF offset 是否需要标定。
4. 声速/温湿度是否影响测距。
5. 四 anchor 静态定位能否达到目标。
6. 停走式小车轨迹能否稳定。
7. 低速连续动态中 delay / polling / NLOS 是否导致明显误差。
8. dynamic_cart 仿真参数如何用真实数据反标定。

## 2. 必须采集的数据清单

### A. `anchor_config.yaml`

| 字段 | 说明 |
|---|---|
| `coordinate_frame` | 坐标系名称，例如 total_station_local |
| `unit` | 必须为 meter / m |
| `anchor_id` / `id` | 必须和 acoustic_log.csv 一致 |
| `x`, `y`, `z` | anchor 声学中心坐标 |
| `anchor_type` | ring9 anchor / prototype 等 |
| `acoustic_center_note` | 声学中心如何定义 |
| `measurement_method` | 全站仪、钢尺、激光测距等 |
| `measured_by` | 测量人 |
| `measured_time` | 测量时间 |
| `uncertainty_m` | 可选，坐标不确定度 |

要求：

- anchor 坐标必须是声学中心。
- 不是支架角点。
- 不是外壳边缘。
- anchor_id 必须和 `acoustic_log.csv` 一致。

### B. `total_station_truth.csv`

| 字段 | 说明 |
|---|---|
| `timestamp` | 真值时间戳 |
| `x_prism`, `y_prism`, `z_prism` | 全站仪棱镜中心 |
| `x_tag`, `y_tag`, `z_tag` | tag 声学中心，若已补偿外参 |
| `yaw` | 小车朝向，动态转弯时重要 |
| `valid` | 真值是否有效 |
| `point_id` | 静态点或停走点编号 |
| `experiment_id` | 实验编号 |

说明：

- 全站仪测的是 prism。
- 定位算法需要 tag 声学中心。
- 如果 prism 和 tag 不重合，需要外参补偿。
- 静态可没有 yaw。
- 动态转弯最好有 yaw。

### C. `acoustic_log.csv`

| 字段 | 说明 |
|---|---|
| `timestamp` | 声学测量时刻 |
| `anchor_id` | anchor 编号 |
| `range_meas` | 测距值，单位必须是 m |
| `range_valid` | 测距是否有效 |
| `peak_value` | matched filter 峰值 |
| `peak_ratio` | 主/次峰比或等价指标 |
| `pslr` | peak sidelobe level ratio |
| `snr` | 信噪比 |
| `selected_peak_type` | first/global/hybrid 等 |
| `method` | 测距算法版本 |
| `raw_tof_samples` | 原始 TOF 采样点 |
| `tof_offset_samples` | 已使用的 offset |
| `temperature` | 温度 |
| `humidity` | 湿度 |
| `note` | 备注 |

说明：

- `range_meas` 单位必须是 m。
- timestamp 必须是声学测量时刻。
- 每条 range 最好保留 anchor_id。
- peak / pslr / snr 对 NLOS 和假峰判断很重要。

### D. `experiment_metadata.yaml`

| 字段 | 说明 |
|---|---|
| `experiment_id` | 实验编号 |
| `date` | 日期 |
| `operator` | 操作人 |
| `location` | 地点 |
| `room_dim` | 实验区域尺寸 |
| `anchor_layout` | anchor 布置 |
| `robot_platform` | 小车平台 |
| `acoustic_hardware_version` | 声学硬件版本 |
| `sampling_rate` | 声学采样率 |
| `chirp_band` | chirp 频段 |
| `temperature` | 温度 |
| `humidity` | 湿度 |
| `fan_state` | 风扇状态 |
| `pump_state` | 水泵状态 |
| `obstacle_state` | 遮挡/障碍物状态 |
| `notes` | 备注 |

### E. optional ground truth / video

建议额外保存：

- 顶部视频；
- 小车运动视频；
- 实验照片；
- 手工 point_id 记录；
- 温湿度计照片；
- 全站仪测点截图。

## 3. 第一阶段实验：静态单 anchor 测距

目标：

- 不做定位；
- 只验证单条声学 `range_meas` 是否可信。

实验设计：

- 选择 1 个 anchor；
- 使用 1 个 tag；
- 最小必做距离：1 m、3 m、5 m；
- 扩展距离建议：2 m、8 m、10 m、15 m、20 m；
- 最小每点采 10 s；更稳妥为每点 10-30 s；
- 每点用全站仪或激光测距给 true range；
- 每个点保存 `point_id`。

输出指标：

- `range_error_mean`
- `range_error_std`
- `range_abs_error_mean`
- `range_rmse`
- p95
- false_peak_rate
- valid_ratio
- error vs distance

通过标准建议：

- mean bias < 3 cm；
- p95 abs error < 8-10 cm；
- valid_ratio > 95%；
- 无明显距离段发散。

如果不通过：

- 检查声速；
- 检查 TOF offset；
- 检查 peak selection；
- 检查 anchor/tag 声学中心；
- 检查采样率和单位。

## 4. 第二阶段实验：四 anchor 静态定位

目标：

- 验证 4 anchor range-only LS 是否能稳定定位。

实验设计：

- 在 anchor 覆盖区域内布 10-30 个静态点；
- 每点停 10-30 s；
- 全站仪测 tag 坐标；
- 四个 anchor 同时或轮询测距；
- 记录温湿度和遮挡情况。

输出指标：

- `error_ls` mean / RMSE / p95 / max；
- `range_error_by_anchor`；
- 每个 anchor bias；
- heatmap；
- rejected anchor count；
- GDOP 或几何位置影响。

通过标准建议：

- 静态定位 mean < 5 cm；
- p95 < 10 cm；
- 单 anchor 不应持续偏置过大；
- 无明显 anchor_id 映射错误。

## 5. 第三阶段实验：停走式小车轨迹

目标：

- 分离定位误差和动态时间同步误差；
- 验证 replay 链路和全站仪 truth 对齐。

实验设计：

- 小车移动到 P0、P1、P2、P3、P4；
- 每点停 10-20 s；
- 全站仪记录每个停点；
- 声学连续采集；
- 每个停点标记 `point_id`。

输出指标：

- 每个停点位置误差；
- 停稳段 range error；
- LS vs acoustic EKF；
- fallback rate；
- `max_anchor_time_span_s`；
- replay diagnostics。

通过标准：

- 停稳段误差接近静态定位；
- 运动段误差可单独分析；
- 不允许因 timestamp 不清导致无法解释。

## 6. 第四阶段实验：低速连续动态

目标：

- 验证真实动态下 delay / polling / NLOS / dropout 的影响。

实验设计：

- 速度：0.1 m/s、0.3 m/s、0.5 m/s；
- 轨迹：直线、矩形、S 形；
- 真值：自动跟踪全站仪 / 顶部视觉 / 动捕；
- truth 频率至少 5 Hz，最好 10 Hz；
- 声学输出 10 Hz 或当前硬件可支持频率；
- 记录每个 anchor measurement timestamp。

输出指标：

- dynamic error mean / RMSE / p95 / max；
- error vs speed；
- error vs `max_anchor_time_span_s`；
- error vs turning；
- LS vs EKF；
- delay 等效误差；
- polling 结构误差。

注意：

- 如果 truth 只有 1 Hz，不建议做连续动态主结论；
- 1 m/s x 0.1 s = 10 cm 假误差；
- 动态必须严控 timestamp。

## 7. 第五阶段实验：遮挡 / NLOS / 多径

目标：

- 获得真实 NLOS/dropout 参数，用于反标定 dynamic_cart。

实验设计：

- LOS baseline；
- 单 anchor 遮挡；
- 两 anchor 遮挡；
- 金属架附近；
- 植株遮挡；
- 人体遮挡；
- 风扇/水泵噪声。

输出指标：

- range positive bias；
- false_peak_rate；
- selected_peak_type；
- pslr；
- snr；
- valid_ratio；
- rejected_anchor_ids；
- position p95 / max。

## 8. 第六阶段实验：声速 / 温湿度标定

目标：

- 判断声速变化对 range bias 的影响。

实验设计：

- 同一固定距离；
- 不同温度/湿度；
- 记录温湿度；
- 如果可以，基站间已知距离做声速反算。

输出指标：

- range bias vs temperature；
- range bias vs humidity；
- calibrated vs uncalibrated；
- recommended sound_speed_mps。

## 9. 实验目录结构建议

```text
results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/
  anchor_config.yaml
  total_station_truth.csv
  acoustic_log.csv
  experiment_metadata.yaml
  notes.md
  photos/
  videos/
  input_check/
  replay/
  plots/
```

说明：

- `anchor_config.yaml`：anchor 声学中心坐标和 id。
- `total_station_truth.csv`：全站仪 truth 或已补偿 tag truth。
- `acoustic_log.csv`：声学测距日志。
- `experiment_metadata.yaml`：温湿度、硬件、采样率、chirp、环境状态。
- `notes.md`：人工记录、异常、点位说明。
- `photos/` / `videos/`：现场照片和视频。
- `input_check/`：`check_acoustic_replay_inputs.py` 输出。
- `replay/`：`replay_acoustic_experiment.py` 输出。
- `plots/`：额外人工整理图。

## 10. 每次真实实验后的处理流程

固定流程：

1. 填 metadata；
2. 跑 `check_acoustic_replay_inputs.py`；
3. 查看 `input_check_report.md`；
4. 若 FAIL，先修数据；
5. 若 PASS/WARN，跑 replay；
6. 先看 `range_error_by_anchor.csv`；
7. 再看 `summary.csv`；
8. 最后看 `trajectory_overlay.png`；
9. 写实验记录；
10. 用真实误差反标定 dynamic_cart 参数。

## 11. 下一步最小可执行实验

明天就能做的最小实验：

- 静态单 anchor；
- 1 个 anchor；
- 1 个 tag；
- 3 个距离：1 m、3 m、5 m；
- 每个距离 10 s；
- 全站仪/激光测距真值；
- 跑 input check；
- 跑 replay；
- 输出 `range_error_by_anchor.csv`。

需要准备的文件：

- `anchor_config.yaml`
- `total_station_truth.csv`
- `acoustic_log.csv`
- `experiment_metadata.yaml`
- `notes.md`

命令模板：

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/anchor_config.yaml \
  --truth-csv results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/total_station_truth.csv \
  --acoustic-log results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/acoustic_log.csv \
  --out results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/input_check \
  --overwrite
```

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/anchor_config.yaml \
  --truth-csv results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/total_station_truth.csv \
  --acoustic-log results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/acoustic_log.csv \
  --out results/real_data_replay/current/real_experiments/202607xx_static_single_anchor/replay \
  --overwrite
```
