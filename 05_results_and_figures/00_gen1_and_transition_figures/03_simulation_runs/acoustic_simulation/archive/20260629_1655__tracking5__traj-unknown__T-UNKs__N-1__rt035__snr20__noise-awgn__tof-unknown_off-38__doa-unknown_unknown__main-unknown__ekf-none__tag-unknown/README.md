# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_unknown/20260629_1655__tracking5__traj-unknown__T-UNKs__N-1__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/out_tracking5_schema_check`
- Status: archived / reviewed from unknown
- Algorithm version: UNKNOWN
- Created / modified time: 20260629_1655

## 2. Purpose

本实验目的：
- 信息不足，需要人工确认

## 3. Configuration

| Item | Value |
|---|---|
| mode | UNKNOWN |
| trajectory | UNKNOWN |
| trajectory_duration | UNKNOWN |
| tracking_rate | UNKNOWN |
| frames | 1 |
| rt60 | 0.35 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | UNKNOWN |
| tof_offset_samples | -38.0 |
| doa_mode | UNKNOWN |
| doa_steering_model | UNKNOWN |
| raw_method / main_method | range_only / UNKNOWN |
| use_ekf | UNKNOWN |
| ekf_update_source | UNKNOWN |
| tag_speed / speed_true_mps | UNKNOWN / UNKNOWN |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean | 0.00124594 |
| raw_error_m p95 | 0.00124594 |
| raw_error_m max | 0.00124594 |
| ekf_error_m mean | 0.00124594 |
| ekf_error_m p95 | 0.00124594 |
| ekf_error_m max | 0.00124594 |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean | 0.00124594 |
| range_bearing_all_error_m mean | 0.0270148 |
| range_bearing_validated_error_m mean | 0.00124594 |
| range_abs_error_mean_m | 0.0017877 |
| range_rmse_m | 0.00236324 |
| azimuth_error_mean_deg | 7.00453 |
| valid_range_anchor_count mean | 4 |
| valid_doa_anchor_count mean | 0 |
| accepted_update_rate | 1 |

## 5. Interpretation

- 本实验主结果来自 calibrated 4-anchor TOF range_only。
- EKF 没有明显拉偏，跟踪结果与 raw measurement 接近。
- 未经筛选的 DOA bearing 会拉差结果，应作为消融而非默认主结果。
- 该目录信息不足，需要人工复查。

## 6. Figures and Files

| File | Explanation |
|---|---|
| `anchor_layout.png` | anchor 级诊断图。 |
| `anchor_target_layout.png` | anchor 级诊断图。 |
| `error_histogram.png` | 误差曲线或误差分布。 |
| `lost_frame_rate_summary.png` | 需要人工确认该图含义。 |
| `results.csv` | 每帧定位结果与诊断指标。 |
| `tracking_error_vs_time.png` | 误差曲线或误差分布。 |
| `tracking_summary.csv` | tracking5 汇总指标。 |
| `tracking_trajectory.png` | 轨迹图，展示真实轨迹与估计轨迹。 |

## 7. Notes / Limitations

- 当前结果为仿真结果，不是真实温室实测数据。
- 若 noise_type 为 awgn，则仅代表 AWGN 噪声条件。
- 当前仿真未显式包含 NLOS 遮挡模型。
- tracking5 为逐帧声学仿真与后端跟踪，仍是 quasi-static frame-by-frame simulation。
- DOA bearing 当前主要作为 ablation，默认主结果仍为 calibrated range_only + EKF。

## UNKNOWN_REVIEW.md 复核

- Reviewed by UNKNOWN_REVIEW.md
- Review classification: ekffix smoke
- Archive reason: EKF 修复或输出字段 smoke test，帧数较少，不作为主结果。
- Not current result: 缺少当前 tracking5 主结果要求的完整 run_config / main_method / trajectory 元数据，或属于短帧 smoke、历史调试、offset calibration、旧 EKF 失败案例。
