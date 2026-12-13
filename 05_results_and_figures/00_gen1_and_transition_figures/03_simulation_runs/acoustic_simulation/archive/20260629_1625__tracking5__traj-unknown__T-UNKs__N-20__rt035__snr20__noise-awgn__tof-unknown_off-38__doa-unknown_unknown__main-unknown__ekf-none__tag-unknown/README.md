# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_unknown/20260629_1625__tracking5__traj-unknown__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/out_tracking5_offset_neg38`
- Status: archived / reviewed from unknown
- Algorithm version: UNKNOWN
- Created / modified time: 20260629_1625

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
| frames | 20 |
| rt60 | 0.35 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | UNKNOWN |
| tof_offset_samples | -38.0 |
| doa_mode | UNKNOWN |
| doa_steering_model | UNKNOWN |
| raw_method / main_method | UNKNOWN / UNKNOWN |
| use_ekf | UNKNOWN |
| ekf_update_source | UNKNOWN |
| tag_speed / speed_true_mps | UNKNOWN / UNKNOWN |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean | 0.00225038 |
| raw_error_m p95 | 0.00394113 |
| raw_error_m max | 0.0101586 |
| ekf_error_m mean | 0.314519 |
| ekf_error_m p95 | 0.420994 |
| ekf_error_m max | 0.470358 |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean |  |
| range_bearing_all_error_m mean |  |
| range_bearing_validated_error_m mean |  |
| range_abs_error_mean_m | 0.00155121 |
| range_rmse_m | 0.0017994 |
| azimuth_error_mean_deg | 10.694 |
| valid_range_anchor_count mean | 4 |
| valid_doa_anchor_count mean | 0.15 |
| accepted_update_rate | 1 |

## 5. Interpretation

- EKF 明显劣于 raw measurement，适合作为历史失败或诊断结果。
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
- Review classification: tof offset calibration
- Archive reason: TOF offset 正负号标定实验，作为校准证据归档。
- Not current result: 缺少当前 tracking5 主结果要求的完整 run_config / main_method / trajectory 元数据，或属于短帧 smoke、历史调试、offset calibration、旧 EKF 失败案例。
