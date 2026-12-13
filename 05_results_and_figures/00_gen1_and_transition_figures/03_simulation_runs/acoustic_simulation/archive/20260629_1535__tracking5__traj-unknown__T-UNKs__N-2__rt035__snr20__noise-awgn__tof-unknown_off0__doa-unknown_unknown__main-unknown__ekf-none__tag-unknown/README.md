# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_unknown/20260629_1535__tracking5__traj-unknown__T-UNKs__N-2__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-unknown`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/out_tracking5_quality_split_check`
- Status: archived / reviewed from unknown
- Algorithm version: UNKNOWN
- Created / modified time: 20260629_1535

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
| frames | 2 |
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
| raw_error_m mean | 0.0407727 |
| raw_error_m p95 | 0.0508736 |
| raw_error_m max | 0.051996 |
| ekf_error_m mean | 0.156688 |
| ekf_error_m p95 | 0.271113 |
| ekf_error_m max | 0.283827 |
| raw_minus_ekf_m mean |  |
| range_only_error_m mean |  |
| range_bearing_all_error_m mean |  |
| range_bearing_validated_error_m mean |  |
| range_abs_error_mean_m | 0.0690252 |
| range_rmse_m | 0.0690459 |
| azimuth_error_mean_deg | 10.2394 |
| valid_range_anchor_count mean | 4 |
| valid_doa_anchor_count mean | 0 |
| accepted_update_rate | 1 |

## 5. Interpretation

- EKF 明显劣于 raw measurement，适合作为历史失败或诊断结果。
- 该目录信息不足，需要人工复查。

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
| `debug_frame_1_anchor_0_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_1_anchor_0_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_1_anchor_1_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_1_anchor_1_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_1_anchor_2_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_1_anchor_2_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_1_anchor_3_doa_response.png` | DOA 方位估计或角度响应。 |
| `debug_frame_1_anchor_3_matched_filter.png` | anchor 级诊断图。 |
| `debug_frame_1_layout.png` | 调试图，只用于诊断。 |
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

## UNKNOWN_REVIEW.md 复核

- Reviewed by UNKNOWN_REVIEW.md
- Review classification: doafix
- Archive reason: DOA/TOF 质量拆分阶段短帧验证，属于方法演进记录。
- Not current result: 缺少当前 tracking5 主结果要求的完整 run_config / main_method / trajectory 元数据，或属于短帧 smoke、历史调试、offset calibration、旧 EKF 失败案例。
