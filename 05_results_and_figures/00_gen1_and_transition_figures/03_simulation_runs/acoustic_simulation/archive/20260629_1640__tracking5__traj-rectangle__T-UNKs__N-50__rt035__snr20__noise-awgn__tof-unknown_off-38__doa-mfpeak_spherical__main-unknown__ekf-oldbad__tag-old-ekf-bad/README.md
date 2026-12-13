# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_archive/20260629_1640__tracking5__traj-rectangle__T-UNKs__N-50__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-mfpeak_spherical__main-unknown__ekf-oldbad__tag-old-ekf-bad`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_archive/out_tracking5_rectangle_50_mf_spherical_tofcal_n38_OLD_EKF_BAD_20260629`
- Status: deprecated
- Algorithm version: old_ekf_bad
- Created / modified time: 20260629_1640

## 2. Purpose

本实验目的：
- 旧 EKF 失败结果，用于历史对比

## 3. Configuration

| Item | Value |
|---|---|
| mode | UNKNOWN |
| trajectory | rectangle |
| trajectory_duration | UNKNOWN |
| tracking_rate | UNKNOWN |
| frames | 50 |
| rt60 | 0.35 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | UNKNOWN |
| tof_offset_samples | -38.0 |
| doa_mode | mf_peak |
| doa_steering_model | spherical |
| raw_method / main_method | UNKNOWN / UNKNOWN |
| use_ekf | True |
| ekf_update_source | UNKNOWN |
| tag_speed / speed_true_mps | UNKNOWN / UNKNOWN |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean | 0.00216635 |
| raw_error_m p95 | 0.00484415 |
| raw_error_m max | 0.0101586 |
| ekf_error_m mean | 0.0659968 |
| ekf_error_m p95 | 0.162588 |
| ekf_error_m max | 0.171063 |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean |  |
| range_bearing_all_error_m mean |  |
| range_bearing_validated_error_m mean |  |
| range_abs_error_mean_m | 0.00157168 |
| range_rmse_m | 0.00185741 |
| azimuth_error_mean_deg | 9.20222 |
| valid_range_anchor_count mean | 4 |
| valid_doa_anchor_count mean | 0.1 |
| accepted_update_rate | 1 |

## 5. Interpretation

- EKF 明显劣于 raw measurement，适合作为历史失败或诊断结果。
- 该结果适合用于历史对比、失败案例或消融分析。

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
