# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_archive/20260629_1428__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/out_tracking5_rectangle_20_obsfix`
- Status: archived
- Algorithm version: UNKNOWN
- Created / modified time: 20260629_1428

## 2. Purpose

本实验目的：
- tracking5 实验结果

## 3. Configuration

| Item | Value |
|---|---|
| mode | UNKNOWN |
| trajectory | rectangle |
| trajectory_duration | UNKNOWN |
| tracking_rate | UNKNOWN |
| frames | 20 |
| rt60 | 0.35 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | UNKNOWN |
| tof_offset_samples | 0.0 |
| doa_mode | UNKNOWN |
| doa_steering_model | UNKNOWN |
| raw_method / main_method | UNKNOWN / UNKNOWN |
| use_ekf | UNKNOWN |
| ekf_update_source | UNKNOWN |
| tag_speed / speed_true_mps | UNKNOWN / UNKNOWN |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean | 0.179248 |
| raw_error_m p95 | 0.315926 |
| raw_error_m max | 0.347322 |
| ekf_error_m mean | 0.278886 |
| ekf_error_m p95 | 0.425259 |
| ekf_error_m max | 0.438976 |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean |  |
| range_bearing_all_error_m mean |  |
| range_bearing_validated_error_m mean |  |
| range_abs_error_mean_m |  |
| range_rmse_m |  |
| azimuth_error_mean_deg | 39.9712 |
| valid_range_anchor_count mean |  |
| valid_doa_anchor_count mean |  |
| accepted_update_rate | 1 |

## 5. Interpretation

- EKF 明显劣于 raw measurement，适合作为历史失败或诊断结果。
- 该结果适合用于历史对比、失败案例或消融分析。

## 6. Figures and Files

| File | Explanation |
|---|---|
| `anchor_layout.png` | anchor 级诊断图。 |
| `anchor_target_layout.png` | anchor 级诊断图。 |
| `debug_anchor_table.csv` | anchor 级 TOF/DOA 诊断。 |
| `debug_frame_0_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_0_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_0_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_0_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_0_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_0_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_0_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_0_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_0_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_10_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_10_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_10_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_10_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_10_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_10_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_10_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_10_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_10_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_12_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_12_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_12_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_12_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_12_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_12_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_12_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_12_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_12_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_15_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_15_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_15_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_15_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_15_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_15_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_15_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_15_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_15_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_18_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_18_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_18_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_18_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_18_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_18_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_18_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_18_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_18_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_3_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_3_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_3_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_3_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_3_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_3_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_3_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_3_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_3_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_5_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_5_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_5_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_5_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_5_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_5_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_5_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_5_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_5_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_8_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_8_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_8_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_8_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_8_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_8_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_8_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_8_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_8_layout.png` | 调试图，只用于诊断。 |
| `debug_frame_9_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_9_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_9_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_9_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_9_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_9_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_9_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_9_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_9_layout.png` | 调试图，只用于诊断。 |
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
