# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_archive/20260626_1855__tracking5__traj-line__T-UNKs__N-100__rt035__snr20__noise-awgn__tof-unknown_offUNK__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/out_tracking5_line_100`
- Status: archived
- Algorithm version: UNKNOWN
- Created / modified time: 20260626_1855

## 2. Purpose

本实验目的：
- tracking5 实验结果

## 3. Configuration

| Item | Value |
|---|---|
| mode | UNKNOWN |
| trajectory | line |
| trajectory_duration | UNKNOWN |
| tracking_rate | UNKNOWN |
| frames | 100 |
| rt60 | 0.35 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | UNKNOWN |
| tof_offset_samples | UNKNOWN |
| doa_mode | UNKNOWN |
| doa_steering_model | UNKNOWN |
| raw_method / main_method | UNKNOWN / UNKNOWN |
| use_ekf | UNKNOWN |
| ekf_update_source | UNKNOWN |
| tag_speed / speed_true_mps | UNKNOWN / UNKNOWN |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean |  |
| raw_error_m p95 |  |
| raw_error_m max |  |
| ekf_error_m mean |  |
| ekf_error_m p95 |  |
| ekf_error_m max |  |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean |  |
| range_bearing_all_error_m mean |  |
| range_bearing_validated_error_m mean |  |
| range_abs_error_mean_m |  |
| range_rmse_m |  |
| azimuth_error_mean_deg | 40.698 |
| valid_range_anchor_count mean |  |
| valid_doa_anchor_count mean |  |
| accepted_update_rate |  |

## 5. Interpretation

- 该结果适合用于历史对比、失败案例或消融分析。

## 6. Figures and Files

| File | Explanation |
|---|---|
| `anchor_layout.png` | anchor 级诊断图。 |
| `error_histogram.png` | 误差曲线或误差分布。 |
| `lost_frame_rate_summary.png` | 需要人工确认该图含义。 |
| `results.csv` | 每帧定位结果与诊断指标。 |
| `tracking_error_vs_time.png` | 误差曲线或误差分布。 |
| `tracking_trajectory.png` | 轨迹图，展示真实轨迹与估计轨迹。 |

## 7. Notes / Limitations

- 当前结果为仿真结果，不是真实温室实测数据。
- 若 noise_type 为 awgn，则仅代表 AWGN 噪声条件。
- 当前仿真未显式包含 NLOS 遮挡模型。
- tracking5 为逐帧声学仿真与后端跟踪，仍是 quasi-static frame-by-frame simulation。
- DOA bearing 当前主要作为 ablation，默认主结果仍为 calibrated range_only + EKF。
