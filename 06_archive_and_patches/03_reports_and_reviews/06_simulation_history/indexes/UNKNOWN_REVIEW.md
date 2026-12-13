# runs_unknown 复核报告

生成日期：2026-06-30

本报告基于当前 `experiment_index.csv`、`EXPERIMENT_INDEX.md` 和 `results/acoustic_simulation/unclassified/` 目录生成。复核过程只读取每个 unknown 目录的 `README.md` 与 `results.csv` 第一行，没有移动目录，没有删除文件，也没有修改任何 `results.csv`。

## 总体结论

`results/acoustic_simulation/unclassified/` 当前共有 13 个目录。它们被归入 unknown 的主要原因不是结果一定无效，而是缺少可复现实验所需的关键元数据，例如：

- `run_config.json` 缺失或不完整。
- `trajectory`、`trajectory_duration`、`tracking_rate` 缺失。
- `tof_peak_mode`、`doa_mode`、`doa_steering_model` 缺失。
- `main_method`、`raw_method`、`ekf_update_source` 在早期结果中不完整。

因此，这 13 个目录不建议直接作为论文主结果。大多数更适合作为历史调试、方法演进或 offset calibration 证据，建议后续移动到 `results/acoustic_simulation/archive/`；少数元数据过少的旧 smoke 可以继续保留在 `results/acoustic_simulation/unclassified/`，等待人工确认。

## 逐目录复核表

| # | Directory | Original directory | 可能类别 | 关键证据 | 建议 |
|---:|---|---|---|---|---|
| 1 | `results/acoustic_simulation/unclassified/20260626_1812__tracking5__traj-unknown__T-UNKs__N-2__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-fixv2__tag-unknown` | `out_tracking5_ekf_smoke` | old EKF bad | 2 帧；`use_ekf=True`；索引中 `ekf_mean_m=1.36895`，`azimuth_mean_deg=51.746`；首行只有旧列 `tof_doa_error_m / ekf_error_m`，缺少 raw/main/run config 字段。 | move to `runs_archive` |
| 2 | `results/acoustic_simulation/unclassified/20260626_1831__tracking5__traj-unknown__T-UNKs__N-5__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_smoke` | old debugging | 5 帧早期 smoke；`raw_error_m` 缺失；首行 `azimuth_error_mean_deg=86.005`；缺少 trajectory、TOF/DOA 模式和 main method。 | move to `runs_archive` |
| 3 | `results/acoustic_simulation/unclassified/20260627_0949__tracking5__traj-unknown__T-UNKs__N-1__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_geom_smoke` | old debugging | 1 帧几何 smoke；首行包含 anchor bbox 字段，但 `raw_error_m` 缺失；`azimuth_error_mean_deg=86.005`；配置字段不足。 | move to `runs_archive` |
| 4 | `results/acoustic_simulation/unclassified/20260627_2007__tracking5__traj-unknown__T-UNKs__N-5__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_az_smoke` | old debugging | 5 帧 azimuth smoke；索引 `azimuth_mean_deg=37.122`；首行 `azimuth_error_mean_deg=86.005`；缺少 raw/main/run config。 | move to `runs_archive` |
| 5 | `results/acoustic_simulation/unclassified/20260627_2012__tracking5__traj-unknown__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_az_20frames` | old debugging | 20 帧 azimuth 调试；索引 `azimuth_mean_deg=37.829`；`raw_error_m` 缺失；TOF/DOA 模式未知。 | move to `runs_archive` |
| 6 | `results/acoustic_simulation/unclassified/20260629_1524__tracking5__traj-unknown__T-UNKs__N-3__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_quality_split_smoke` | doafix | 3 帧质量拆分 smoke；首行已有 `raw_error_m=0.05536`、`range_abs_error_mean_m=0.06775`、`valid_range_anchor_count=0`、`valid_doa_anchor_count=4`；`tof_offset_samples=0`，属于 offset 前的质量门控/DOA 阶段。 | move to `runs_archive` |
| 7 | `results/acoustic_simulation/unclassified/20260629_1535__tracking5__traj-unknown__T-UNKs__N-2__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_quality_split_check` | doafix | 2 帧质量拆分检查；首行 `raw_error_m=0.02955`、`valid_range_anchor_count=4`、`valid_doa_anchor_count=0`；`tof_offset_samples=0`，说明还在 offset 校准前。 | move to `runs_archive` |
| 8 | `results/acoustic_simulation/unclassified/20260629_1616__tracking5__traj-unknown__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off+38__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_offset_pos38` | tof offset calibration | 20 帧 offset 正号测试；`tof_offset_samples=38`；索引 `raw_mean_m=0.087807`，首行 `range_abs_error_mean_m=0.13564`，明显不是最佳 offset。 | move to `runs_archive` |
| 9 | `results/acoustic_simulation/unclassified/20260629_1625__tracking5__traj-unknown__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_offset_neg38` | tof offset calibration | 20 帧 offset 负号测试；`tof_offset_samples=-38`；索引 `raw_mean_m=0.002250`；首行 `range_abs_error_mean_m=0.001788`，证明 -38 samples 是正确符号。 | move to `runs_archive` |
| 10 | `results/acoustic_simulation/unclassified/20260629_1655__tracking5__traj-unknown__T-UNKs__N-1__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown` | `out_tracking5_schema_check` | ekffix smoke | 1 帧 schema 检查；首行已有 `raw_method=range_only`、`range_only_error_m=0.001246`、`range_bearing_all_error_m=0.027015`；用于验证输出列，不适合主结果。 | move to `runs_archive` |
| 11 | `results/acoustic_simulation/unclassified/20260629_1704__tracking5__traj-unknown__T-UNKs__N-5__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-fixv2__tag-unknown` | `out_tracking5_ekf_fix_smoke` | old EKF bad | 5 帧 EKF fix 初版 smoke；首行 raw 很好，但索引 `ekf_mean_m=3.89997`，说明 EKF 仍明显失败。 | move to `runs_archive` |
| 12 | `results/acoustic_simulation/unclassified/20260629_1706__tracking5__traj-unknown__T-UNKs__N-5__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-fixv2__tag-unknown` | `out_tracking5_ekf_fix_smoke2` | ekffix smoke | 5 帧 EKF 修复 smoke；索引 `raw_mean_m=0.001299`、`ekf_mean_m=0.002572`；结果可作为修复过程证据，但帧数少且配置元数据不足。 | move to `runs_archive` |
| 13 | `results/acoustic_simulation/unclassified/20260629_1708__tracking5__traj-unknown__T-UNKs__N-3__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-fixv2__tag-unknown` | `out_tracking5_ekf_fix_smoke3` | ekffix smoke | 3 帧 EKF 修复 smoke；索引 `raw_mean_m=0.002836`、`ekf_mean_m=0.002967`；首行 `raw_method=range_only`、`ekf_update_source=initial_raw_measurement`。适合证明流程跑通，不适合作为主结果。 | move to `runs_archive` |

## 按类别汇总

| 类别 | 数量 | 目录编号 |
|---|---:|---|
| old debugging | 4 | 2, 3, 4, 5 |
| old EKF bad | 2 | 1, 11 |
| obsfix | 0 | - |
| doafix | 2 | 6, 7 |
| tof offset calibration | 2 | 8, 9 |
| ekffix smoke | 3 | 10, 12, 13 |
| valid current result | 0 | - |
| broken / insufficient metadata | 0 | - |

## 建议动作

不建议将任何 unknown 目录提升到 `results/acoustic_simulation/current/`。原因是它们都缺少当前主结果要求的完整配置字段，或只是短帧 smoke / 历史调试。

建议后续整理时：

- 将编号 1-13 全部移动到 `results/acoustic_simulation/archive/`。
- 对编号 9 单独保留备注：它是 `tof_offset_samples=-38` 正确性的早期证据。
- 对编号 11 单独保留备注：它是 EKF 修复前失败案例，可用于说明为什么需要 EKF 初始化和 update gate 修复。
- 如果暂时不想再次移动目录，也可以保持在 `results/acoustic_simulation/unclassified/`，但论文图表和组会主结果不要引用这些目录。

