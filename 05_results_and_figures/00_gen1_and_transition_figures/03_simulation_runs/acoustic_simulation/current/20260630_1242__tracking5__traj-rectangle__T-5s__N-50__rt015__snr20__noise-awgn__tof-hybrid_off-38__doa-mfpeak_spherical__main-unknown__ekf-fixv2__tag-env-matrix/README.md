# Experiment Summary

## 1. Experiment ID

- Directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_current/20260630_1242__tracking5__traj-rectangle__T-5s__N-50__rt015__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-env-matrix`
- Original directory: `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/sound/runs_current/env_matrix_awgn_ekffix_v2/20260630_123215/rectangle_50_rt015_snr20_awgn_n38_ekffix_v2`
- Status: current
- Algorithm version: ekffix_v2
- Created / modified time: 20260630_1242

## 2. Purpose

本实验目的：
- RT60/SNR 环境矩阵中的一组

## 3. Configuration

| Item | Value |
|---|---|
| mode | tracking5 |
| trajectory | rectangle |
| trajectory_duration | 5.0 |
| tracking_rate | 10.0 |
| frames | 50 |
| rt60 | 0.15 |
| snr_db | 20.0 |
| noise_type | awgn |
| tof_peak_mode | hybrid |
| tof_offset_samples | -38.0 |
| doa_mode | mf_peak |
| doa_steering_model | spherical |
| raw_method / main_method | range_only / UNKNOWN |
| use_ekf | True |
| ekf_update_source | initial_raw_measurement |
| tag_speed / speed_true_mps | 0.5 / 2.639999999999998 |

## 4. Main Results

| Metric | Value |
|---|---:|
| raw_error_m mean | 0.00178816 |
| raw_error_m p95 | 0.00409319 |
| raw_error_m max | 0.00518751 |
| ekf_error_m mean | 0.00177204 |
| ekf_error_m p95 | 0.00401351 |
| ekf_error_m max | 0.00516404 |
| raw_minus_ekf_m mean | 3.53819e-05 |
| range_only_error_m mean | 0.00178816 |
| range_bearing_all_error_m mean | 0.0569143 |
| range_bearing_validated_error_m mean | 0.0331302 |
| range_abs_error_mean_m | 0.00157168 |
| range_rmse_m | 0.00185741 |
| azimuth_error_mean_deg | 8.75104 |
| valid_range_anchor_count mean | 4 |
| valid_doa_anchor_count mean | 2.3 |
| accepted_update_rate | 1 |

## 5. Interpretation

- 本实验主结果来自 calibrated 4-anchor TOF range_only。
- EKF 没有明显拉偏，跟踪结果与 raw measurement 接近。
- 未经筛选的 DOA bearing 会拉差结果，应作为消融而非默认主结果。
- 该结果可作为当前可用结果或组会图表候选。

## 6. Figures and Files

| File | Explanation |
|---|---|
| `anchor_layout.png` | anchor 级诊断图。 |
| `anchor_target_layout.png` | anchor 级诊断图。 |
| `error_histogram.png` | 误差曲线或误差分布。 |
| `lost_frame_rate_summary.png` | 需要人工确认该图含义。 |
| `results.csv` | 每帧定位结果与诊断指标。 |
| `run_config.json` | 运行配置、命令行参数和代码版本元数据。 |
| `tracking_error_vs_time.png` | 误差曲线或误差分布。 |
| `tracking_summary.csv` | tracking5 汇总指标。 |
| `tracking_trajectory.png` | 轨迹图，展示真实轨迹与估计轨迹。 |

## 7. Notes / Limitations

- 当前结果为仿真结果，不是真实温室实测数据。
- 若 noise_type 为 awgn，则仅代表 AWGN 噪声条件。
- 当前仿真未显式包含 NLOS 遮挡模型。
- tracking5 为逐帧声学仿真与后端跟踪，仍是 quasi-static frame-by-frame simulation。
- DOA bearing 当前主要作为 ablation，默认主结果仍为 calibrated range_only + EKF。
