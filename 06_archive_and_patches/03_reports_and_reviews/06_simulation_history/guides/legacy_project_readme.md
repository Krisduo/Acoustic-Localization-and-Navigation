# GCC-PHAT / SRP-PHAT / Ring9 超声定位仿真

本目录包含一个单文件声学定位仿真脚本：

- `gcc_srp_room_sim.py`：当前开发版本。
- `gcc_srp_room_sim_legacy.py`：原始 GCC-PHAT + SRP-PHAT baseline 的备份版本。

当前脚本保留 legacy 房间声学仿真能力，并逐步扩展为主动超声 ring9 / 四模组融合 / anchor-tag 动态轨迹定位框架。

## 系统几何定义

当前代码里有两类几何设定，不能混用：

- `ring9` 模组内部几何：1 个声学模组由 9 个硅麦组成，9 个麦克风均匀分布在直径 `0.02 m` 的圆周上；模组中心可理解为超声换能器位置。
- `fusion4` / `four_ring9` legacy baseline：4 个 ring9 模组放成一个小矩形阵列。这里的默认 `0.5 m x 0.4 m` 是早期四模组小尺度算法验证布局，不代表真实大棚/实验场地四角基站。
- `tracking5` 真实系统近似：4 个固定 ring9 anchor 作为环境基站，1 个车载主动超声 tag 作为移动发射源。当前第一版 tracking5 把车载 tag 简化为主动 chirp 点声源，没有完整模拟车载第 5 个 ring9 模组的 9 个麦克风。

真实大棚或实验场地中，4 个固定 anchor 应布置在有效定位区域的四角附近。`tracking5` 中通过 `--room-dim` 和 `--anchor-size` 控制：

```bash
# 例：30 m x 20 m 场地，anchor 近似放在四角，四周留 0.5 m 边距
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --room-dim 30,20,3.5 \
  --anchor-size 29,19 \
  --trajectory rectangle \
  --trajectory-duration 5 \
  --tracking-rate 10 \
  --max-frames 20 \
  --main-method range_only \
  --tof-offset-samples -38 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_large_geometry_smoke
```

建议先跑小帧数 smoke 验证几何、进度输出和结果字段，再决定是否做长时间或大矩阵实验。

## 当前功能

- Pyroomacoustics 房间声学仿真。
- legacy 阵列：`linear2`、`linear4`、`square4`、`cross5`。
- 新阵列：
  - `ring9`：9 个麦克风均匀分布在圆周上；该模式下 `--mic-spacing` 表示圆环直径。
  - `four_ring9`：4 个 ring9 模组组成矩形布局；默认 `0.5 m x 0.4 m` 仅用于 `fusion4` legacy 小尺度 baseline。
- 源信号：
  - legacy：`chirp`、`noise`、`speechlike`
  - 主动超声：`ultrasonic_chirp`，默认 23-27 kHz
- 噪声：
  - `clean`、`awgn`、`wind`、`fan`、`pump`、`impulse`、`mixed`
- 算法：
  - GCC-PHAT TDOA
  - SRP-PHAT 空间搜索 baseline
  - ring9 DOA
  - matched-filter TOF 测距
  - 四模组 TOF-only / DOA-only / TOF+DOA 融合
  - `tracking5`：4 个固定 ring9 anchor + 1 个移动主动超声 tag；anchor 应按实验区域四角设置

## 指标命名

主指标请优先使用以下列名：

- `srp_spatial_search_error_m`：SRP-PHAT 空间搜索误差。它不是主动测距误差。
- `range_error_m`：主动 TOF 测距误差。
- `tof_only_error_m`：四模组 TOF-only 定位误差。
- `doa_only_error_m`：四模组 DOA-only 定位误差。
- `tof_doa_error_m`：四模组 TOF+DOA 融合定位误差。

`fusion4` 诊断列包括：

- TOF：`range_error_mean_raw_m`、`range_error_mean_corrected_m`、`range_error_std_m`、`pslr_mean`、`pslr_min`、`tof_success_ratio`、`false_peak_flag`
- DOA：`azimuth_error_mean_deg`、`azimuth_error_max_deg`、`doa_confidence_mean`、`doa_confidence_min`、`doa_success_ratio`
- Fusion：`tof_residual`、`doa_residual`、`fusion_residual`、`valid_module_count`
- 几何关系：`anchor_x_min`、`anchor_x_max`、`anchor_y_min`、`anchor_y_max`、`target_inside_anchor_box`

DOA 方位角误差统一使用 circular angular difference：

```python
abs((estimated_azimuth_deg - true_azimuth_deg + 180) % 360 - 180)
```

这样可以避免 0/360 度边界处出现虚假的大角度误差。

## Tracking5 指标说明

在 `tracking5` 中，`range_error_mean_m` 当前保留为兼容列，含义等价于带符号 range bias；不建议用于论文图。绘图和正式报告优先使用：

- `range_bias_mean_m`：带符号平均测距误差。
- `range_abs_error_mean_m`：平均绝对测距误差，非负。
- `range_rmse_m`：测距均方根误差。

主结果字段建议优先看：

- `main_method`：请求的主方法策略。
- `raw_method`：最终落地的主结果分支。
- `main_error_m` / `selected_method_error_m` / `raw_error_m`：当前主结果误差，三者应一致。
- `tof_doa_error_m`：兼容旧 CSV 的历史字段；当 `main_method=range_only` 时，不要把它误读为 TOF+DOA 融合误差。

TOF offset 相关列：

- `range_error_mean_raw_m`：未扣除 offset 的 selected range 平均误差。
- `range_error_mean_corrected_m`：扣除 offset 后的 selected range 平均误差。
- `tof_offset_s`：TOF 时间偏移，单位秒。
- `tof_offset_samples`：TOF 时间偏移，单位采样点，可为负数。

`--auto-tof-offset` 只用于仿真诊断，因为它使用了真实距离。真实实验应使用已知距离标定固定 TOF offset，然后通过 `--tof-offset-s` 或 `--tof-offset-samples` 传入。

## Anchor 质量判断

anchor 质量已拆分为 TOF 和 DOA 两套独立判断：

- `tof_valid_a<i>` / `tof_valid_flags`
- `doa_valid_a<i>` / `doa_valid_flags`
- `valid_range_anchor_count`
- `valid_doa_anchor_count`
- `valid_both_anchor_count`
- `valid_anchor_count`：兼容摘要，表示 TOF 和 DOA 同时通过门控的 anchor 数量。

TOF validity 主要检查 selected peak 类型、selected-peak PSLR、range residual、false peak 状态。

DOA validity 主要检查 DOA response peak ratio、peak margin、response entropy、confidence 和 selected DOA residual。

不要再单独用 `valid_anchor_count` 判断 range 或 azimuth 质量。融合中 range factor 只使用 `tof_valid=True` 的 anchor，bearing factor 只使用 `doa_valid=True` 的 anchor。同一个 anchor 可以只贡献 range，不贡献 DOA；如果 DOA 被拒绝，定位会自动转向 range-dominant，而不是强行引入错误 bearing。

## TOF 与 DOA 观测

TOF peak extraction 支持：

- `--tof-peak-mode first`
- `--tof-peak-mode global`
- `--tof-peak-mode hybrid`

`hybrid` 模式会优先选择 TOA 搜索窗口内可信的 first-arrival 局部峰，同时保存 global peak 作为诊断信息。

常用 TOF 逐 anchor 列：

- `range_first_a<i>`
- `range_global_a<i>`
- `range_selected_a<i>`
- `range_error_first_a<i>`
- `range_error_global_a<i>`
- `range_error_selected_a<i>`
- `selected_peak_type_a<i>`
- `pslr_a<i>`
- `selected_pslr_a<i>`
- `first_peak_ratio_a<i>`
- `false_peak_a<i>`

DOA extraction 支持：

- `--doa-mode full`
- `--doa-mode gated`
- `--doa-mode mf_peak`
- `--doa-steering-model plane`
- `--doa-steering-model spherical`

三种 DOA 方法的当前定位：

- `full`：完整接收信号上的 DOA baseline，用于对照。
- `gated`：围绕 selected TOA 截取 early-arrival window 做 GCC DOA；当前设置下容易受 window 截断和多峰影响，保留用于诊断，不作为主方法。
- `mf_peak`：对每个麦克风做 matched filter peak time 提取，再用相对时延拟合 DOA。配合 `--doa-steering-model spherical` 是当前主方法。

`spherical` steering 会利用 selected range 构造球面波时延模型。

常用 DOA 逐 anchor 列：

- `true_azimuth_a<i>`
- `estimated_azimuth_a<i>`
- `azimuth_error_a<i>`
- `doa_peak_ratio_a<i>`
- `doa_peak_margin_a<i>`
- `doa_confidence_a<i>`
- `doa_second_peak_a<i>`
- `doa_response_entropy_a<i>`
- `doa_window_mode_a<i>`

## EKF 与调试输出

EKF 诊断列包括：

- `x_pred`
- `y_pred`
- `x_est_raw`
- `y_est_raw`
- `raw_error_m`
- `x_est_ekf`
- `y_est_ekf`
- `ekf_error_m`
- `ekf_initialized`
- `ekf_used_measurement`
- `ekf_update_source`
- `accepted_update`
- `accepted_update_rate`
- `ekf_rejected_reason`
- `innovation_m`
- `raw_minus_ekf_m`

EKF 第一帧使用 raw position measurement 初始化状态，初始速度先设为 0。后续是否使用 measurement update 不依赖 `valid_anchor_count`，而是优先看 `valid_range_anchor_count >= 3`、raw measurement 是否有限、range RMSE 是否足够小以及 innovation gate。当前 range-only 且 range RMSE 很小时使用较小 measurement covariance；DOA weak 或 `valid_doa_anchor_count` 低时不会额外提高 bearing confidence。若 raw measurement 已经是毫米/厘米级高置信结果，EKF 会避免把位置拉离 raw measurement。

Tracking5 anchor 级 debug 图可通过 `--debug-anchor-plots` 开启。可用 `--debug-frame-ids 0,5,10,15` 指定帧，也可用 `--auto-select-debug-frames` 自动选择 raw error 最小、最大、中位数附近和轨迹角点附近的帧。

debug 输出包括：

- `debug_anchor_table.csv`
- `debug_frame_<id>_anchor_<anchor>_matched_filter.png`
- `debug_frame_<id>_anchor_<anchor>_doa_response.png`
- `debug_frame_<id>_layout.png`

## Tracking5 定位结果列

`tracking5` 会强制输出以下定位结果，方便区分主方法和消融方法：

- `x_est_range_only`、`y_est_range_only`、`range_only_error_m`：只使用 `tof_valid=True` 的 range anchors。
- `x_est_doa_only`、`y_est_doa_only`、`doa_only_error_m`：只使用 `doa_valid=True` 的 bearing anchors；如果 `valid_doa_anchor_count < 2`，则输出 `NaN`。
- `x_est_range_bearing_all`、`y_est_range_bearing_all`、`range_bearing_all_error_m`：使用所有 range + 所有 DOA，不做 DOA validity 筛选，用作 ablation。
- `x_est_range_bearing_validated`、`y_est_range_bearing_validated`、`range_bearing_validated_error_m`：range factor 只用 `tof_valid=True`，bearing factor 只用 `doa_valid=True`。

`raw_error_m` 明确表示当前主方法误差，`raw_method` 说明当前主方法来源：

- `range_only`
- `range_bearing_validated`
- `range_bearing_all`

旧列仍保留作为兼容别名：`x_est_tof/y_est_tof/tof_only_error_m` 对应 range-only，`x_est_tof_doa/y_est_tof_doa/tof_doa_error_m` 对应当前 raw 主方法。

## 兼容列

以下列名可能仍会出现在 CSV 中，仅作为向后兼容的 duplicate aliases：

- `error_tof_m` 等价于 `tof_only_error_m`
- `error_doa_m` 等价于 `doa_only_error_m`
- `error_tof_doa_m` 等价于 `tof_doa_error_m`
- `fusion_error_m` 等价于 `tof_doa_error_m`

新的统计、画图和论文结果应使用主列名。

## 环境

使用本目录下的虚拟环境：

```bash
cd /home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py --help
```

如果依赖缺失：

```bash
.venv/bin/python -m pip install -r requirements_gcc_srp.txt
```

## 输出目录保护

脚本会保护已有实验结果：如果 `--out` 指定目录中已经存在 `results.csv`，默认直接终止运行，并提示更换输出目录名。

只有显式传入 `--overwrite` 时，脚本才会删除旧的 `results.csv` 并允许继续运行：

```bash
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --max-frames 1 \
  --out results/acoustic_simulation/legacy_runs/out_existing_run \
  --overwrite
```

这样可以避免新旧实验结果混在同一个目录里。

## 常用命令

Legacy baseline：

```bash
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py --mode single --out results/acoustic_simulation/legacy_runs/out_final_legacy_check
```

Ring9 超声 DOA：

```bash
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode single \
  --array-geometry ring9 \
  --mic-spacing 0.02 \
  --fs 192000 \
  --duration 0.05 \
  --source-signal ultrasonic_chirp \
  --f-low 23000 \
  --f-high 27000 \
  --rt60 0.15 \
  --snr-db 40 \
  --array-center 3,2.5,1.2 \
  --source-pos 4,3,1.2 \
  --out results/acoustic_simulation/legacy_runs/out_ring9_doa_debug
```

Fusion4 smoke 测试：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode fusion4 \
  --smoke \
  --max-cases 1 \
  --out results/acoustic_simulation/legacy_runs/out_fusion4_smoke
```

Fusion4 TOF offset 诊断：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode fusion4 \
  --max-cases 5 \
  --progress-every 1 \
  --auto-tof-offset \
  --out results/acoustic_simulation/legacy_runs/out_fusion4_5cases_tofcal
```

Fusion4 lambda_doa 扫描：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode fusion4 \
  --max-cases 20 \
  --auto-tof-offset \
  --lambda-doa-list 0,0.01,0.05,0.1,0.5,1,5,10 \
  --progress-every 1 \
  --out results/acoustic_simulation/legacy_runs/out_fusion4_lambda_sweep
```

`fusion4` 失败诊断输出：

- `results.csv`：完整结果和诊断列。
- `results_partial.csv`：每个 case 完成后增量追加。
- `worst_cases.csv`：按 `tof_doa_error_m` 排序的最差 20 个 case。
- `summary_by_rt60_lambda.csv`：按 `rt60` 和 `lambda_doa` 统计 mean/std/max。
- `anchor_target_layout.png`：4 个 anchor、anchor bounding box 和 target 点位。

Tracking5 smoke 测试：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory line \
  --max-frames 5 \
  --progress-every 1 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_smoke
```

Tracking5 大场景几何 smoke 测试：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --room-dim 30,20,3.5 \
  --anchor-size 29,19 \
  --trajectory rectangle \
  --trajectory-duration 5 \
  --tracking-rate 10 \
  --max-frames 20 \
  --progress-every 1 \
  --main-method range_only \
  --tof-offset-samples -38 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_30x20_smoke
```

30 m x 20 m 这类大场景可以做，但建议作为几何可行性和量级验证，不建议一开始就跑完整 RT60/SNR/噪声大矩阵。原因是 pyroomacoustics 在大空间、高采样率、36 路麦克风和多帧仿真下计算量会明显上升；更稳妥的顺序是：先 20 帧 smoke，再 50-200 帧稳定性验证，最后只挑少量关键 RT60/SNR 条件做对比。

Tracking5 支持 `line`、`circle`、`rectangle`、`s_curve` 轨迹。常规输出包括：

- `results_partial.csv`
- `results.csv`
- `run_config.json`
- `tracking_summary.csv`
- `ablation_summary.csv`
- `tracking_trajectory.png`
- `tracking_error_vs_time.png`
- `anchor_layout.png`
- `anchor_target_layout.png`
- `error_histogram.png`
- `lost_frame_rate_summary.png`

`tracking_summary.csv` 汇总 raw/EKF 误差的 mean/std/max/95%、平均 range/azimuth 误差、`valid_anchor_count` 分布、EKF accepted update rate 和 raw 轨迹 jump count。

`ablation_summary.csv` 用于方法消融汇总，包含 `method_name`、`tof_peak_mode`、`doa_mode`、`doa_steering_model`、`tof_offset_samples`、`range_abs_error_mean_m`、`azimuth_error_mean_deg`、`raw_error_mean_m`、`raw_error_95_m`、`valid_anchor_count_mean`。

`run_config.json` 保存本次 tracking5 运行的关键配置。相同配置也会写入 `results.csv` 和 `results_partial.csv` 的每一行，便于复现和论文图表整理。关键列包括：

- `run_id`
- `run_datetime`
- `code_version`
- `git_commit_hash`
- `git_commit_short`
- `git_dirty`
- `python_version`
- `command_line`
- `trajectory`
- `trajectory_duration`
- `tracking_rate`
- `max_frames`
- `total_frames`
- `rt60`
- `snr_db`
- `noise_type`
- `tof_peak_mode`
- `tof_offset_samples`
- `doa_mode`
- `doa_steering_model`
- `lambda_doa`
- `use_ekf`
- `fs`
- `chirp_f_low_hz`
- `chirp_f_high_hz`
- `chirp_frequency_band_hz`
- `random_seed`

Tracking5 + EKF：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory line \
  --max-frames 5 \
  --use-ekf \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_ekf_smoke
```

Tracking5 anchor debug：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory rectangle \
  --trajectory-duration 2 \
  --tracking-rate 10 \
  --max-frames 20 \
  --use-ekf \
  --debug-anchor-plots \
  --auto-select-debug-frames \
  --progress-every 1 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_rectangle_20_anchor_debug
```

Tracking5 DOA observation debug：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory rectangle \
  --trajectory-duration 2 \
  --tracking-rate 10 \
  --max-frames 20 \
  --use-ekf \
  --tof-peak-mode hybrid \
  --doa-mode gated \
  --doa-window-ms 0.3 \
  --doa-steering-model spherical \
  --debug-anchor-plots \
  --auto-select-debug-frames \
  --progress-every 1 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_rectangle_20_doafix
```

Tracking5 当前推荐的 50 帧稳定性验证命令：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory rectangle \
  --trajectory-duration 5 \
  --tracking-rate 10 \
  --max-frames 50 \
  --use-ekf \
  --tof-peak-mode hybrid \
  --doa-mode mf_peak \
  --doa-steering-model spherical \
  --tof-offset-samples -38 \
  --progress-every 5 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_rectangle_50_offset_neg38
```

Tracking5 batch runner：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5_batch \
  --batch-type trajectory \
  --batch-frames 50 \
  --progress-every 10 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_batch_trajectory
```

`--batch-type` 支持：

- `long`：200-frame long-run validation。
- `speed`：`0.5 / 1.5 / 3.0 m/s`。
- `trajectory`：`line / rectangle / s_curve`。
- `environment`：`RT60 = 0.15 / 0.35 / 0.50` 与 `SNR = 30 / 20 / 10`。
- `noise`：`awgn / fan / wind / pump`。
- `all`：运行以上全部设计。

每个 batch case 会自动生成独立输出目录，并汇总到 `batch_summary.csv`。已有 case 的 `results.csv` 不会被默认覆盖。

新增 tracking5 诊断列：

- DOA gating：`doa_valid_mf_peak`、`doa_mf_peak_time_residual`、`doa_spherical_residual`、`doa_top2_residual_ratio`、`doa_topk_azimuth_std_deg`、`doa_available_mic_count`、`doa_gating_reason`、`bearing_weight_used`。
- 运动诊断：`vx_true_mps`、`vy_true_mps`、`speed_true_mps`、`speed_max_mps`、`speed_mean_mps`、`mach_number`、`motion_during_tof_m`、`doppler_shift_est_hz`。

当前 tracking5 主结果固定使用 calibrated `range_only`，`range_bearing_all` 和 `range_bearing_validated` 保留为消融列。未经充分筛选的 bearing 不会自动接管 `raw_error_m`。

主方法选择：

- 默认 `--main-method range_only`。
- 默认结果定义为 calibrated 4-anchor TOF `range_only` localization + EKF tracking。
- `raw_method` 默认应全部为 `range_only`。
- `raw_error_m` 默认应与 `range_only_error_m` 完全一致。
- `range_bearing_all_error_m` 和 `range_bearing_validated_error_m` 只作为 ablation columns 输出。
- 只有显式设置 `--main-method range_bearing_validated`、`--main-method range_bearing_all` 或 `--main-method auto` 时，bearing 方法才允许接管 `raw` 和 EKF measurement。

相关输出列：

- `main_method`
- `raw_method`
- `bearing_used_in_raw`
- `bearing_used_in_ekf`
- `range_bearing_validated_available`
- `valid_doa_anchor_count`
- `valid_both_anchor_count`

速度说明：

- 常规 tracking5 中，真实轨迹速度由 `trajectory_duration`、轨迹几何和 `tracking_rate` 共同决定。
- `--tag-speed` 仅在 `trajectory_duration <= 0` 时驱动轨迹相位，主要用于 speed sweep。
- 每行 CSV 会写入真实逐帧速度和 `trajectory_speed_control`，不要只看 `tag_speed` 推断真实速度。

批量脚本：

```bash
./code/acoustic_simulation/run_speed_sweep_ekffix_v2.sh
./code/acoustic_simulation/run_trajectory_sweep_ekffix_v2.sh
./code/acoustic_simulation/run_env_matrix_awgn_ekffix_v2.sh
```

脚本每次运行会在对应目录下自动创建一个时间戳批次目录，避免撞上旧 `results.csv`：

```text
results/acoustic_simulation/current/speed_sweep_ekffix_v2/YYYYMMDD_HHMMSS/
results/acoustic_simulation/current/trajectory_sweep_ekffix_v2/YYYYMMDD_HHMMSS/
results/acoustic_simulation/current/env_matrix_awgn_ekffix_v2/YYYYMMDD_HHMMSS/
```

如果需要指定批次名：

```bash
RUN_TAG=test01 ./code/acoustic_simulation/run_speed_sweep_ekffix_v2.sh
```

输出目录：

- `results/acoustic_simulation/current/speed_sweep_ekffix_v2/<RUN_TAG>/summary_speed_sweep.csv`
- `results/acoustic_simulation/current/trajectory_sweep_ekffix_v2/<RUN_TAG>/summary_trajectory_sweep.csv`
- `results/acoustic_simulation/current/env_matrix_awgn_ekffix_v2/<RUN_TAG>/summary_env_matrix_awgn.csv`

## dynamic_cart 动态小车误差注入仿真

`dynamic_cart_sim.py` 是面向后续真实小车实验和全站仪真值系统验证的轻量级动态定位仿真模块。它不调用 pyroomacoustics，也不生成完整声学波形；当前重点是用几何真值和误差注入快速分析：

- 小车轨迹和速度。
- 同步测距与轮询测距。
- TOF 高斯噪声和固定 offset。
- 系统输出时间延迟。
- NLOS 假峰正偏差。
- anchor dropout。
- 当前默认主线：acoustic-only LS / acoustic EKF。
- UWB、IMU、acoustic+UWB+IMU fusion 已封装为可选扩展，默认不参与当前声学结果。

单 case 示例：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --speed-mps 0.5 \
  --measurement-mode polling \
  --poll-interval-s 0.05 \
  --acoustic-range-sigma-m 0.01 \
  --uwb-range-sigma-m 0.08 \
  --tof-offset-m 0.02 \
  --dropout-prob 0.02 \
  --nlos-prob 0.05 \
  --measurement-delay-s 0.05 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/test_rectangle_polling
```

默认情况下，`summary.csv` 只包含：

- `ls`
- `acoustic_ekf`

如果需要调用后续多模态扩展，必须显式开启：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --speed-mps 0.5 \
  --enable-uwb \
  --enable-imu \
  --enable-fusion \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/optional_fusion_case
```

说明：

- `--enable-uwb` 才会生成 UWB range 和 `uwb_ekf`。
- `--enable-imu` 才会生成 IMU speed/yaw prior。
- `--enable-fusion` 必须与 `--enable-uwb --enable-imu` 一起使用，才会输出 `fusion_ekf`。
- 当前声学仿真和后续全站仪实测验证优先关注 acoustic LS / acoustic EKF；UWB/IMU/fusion 留作声学实测稳定后的多模态融合研究。

批量脚本：

```bash
./code/dynamic_cart_simulation/run_dynamic_cart_batch.sh
```

当前 acoustic-only 正式单因素消融脚本：

```bash
./code/dynamic_cart_simulation/run_dynamic_cart_acoustic_factor_sweeps.sh
```

该脚本默认不启用 UWB / IMU / fusion，输出目录形如：

```text
results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/<timestamp>
results/dynamic_cart_simulation/current/dynamic_cart_analysis/<timestamp>_acoustic_factor_sweeps
```

历史多模态预实验目录：

```text
results/dynamic_cart_simulation/current/dynamic_cart_factor_sweeps/20260704_161433
```

该目录已标注为 `multimodal preliminary results`，仅用于 optional multimodal extension 历史对照，不作为当前 acoustic-only 主结果。

### 真实声学实验 replay

新增入口 `replay_acoustic_experiment.py`，用于读取全站仪真值和声学测距日志，输出与 dynamic_cart 仿真一致风格的 `results.csv`、`summary.csv` 和逐 anchor range error 统计。

示例：

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/test_example \
  --overwrite
```

第一版 replay 支持异步声学 range 日志，但定位时刻采用最近窗口聚合：每个 frame 使用 `--group-window-s` 内每个 anchor 最新一条有效 range。每条原始 range 的 timestamp 会保存在 `raw_range_measurements_with_truth.csv` 和 `anchor_<id>_range_timestamp` 中。

默认批量覆盖：

- 轨迹：`line`、`rectangle`、`s_curve`
- 速度：`0.1`、`0.3`、`0.5`、`1.0 m/s`
- 测距方式：`sync`、`polling_20ms`、`polling_50ms`、`polling_100ms`
- 默认方法：range-only LS、acoustic EKF
- 可选方法：UWB EKF、acoustic+UWB+IMU EKF

单 case 输出：

- `results.csv`
- `summary.csv`
- `summary.json`
- `run_config.json`
- `anchor_layout.png`
- `trajectory_overlay.png`
- `error_vs_time.png`
- `error_cdf.png`
- `anchor_ranges_vs_time.png`
- `nlos_dropout_timeline.png`

批量输出：

- `batch_summary.csv`
- `README.md`
- `speed_error_bar.png`
- `measurement_mode_comparison.png`
- `method_comparison_bar.png`

注意：该模块用于指导实车实验设计，不应被解释为完整声场仿真结果。后续真实实验需要用全站仪提供 `x_true(t), y_true(t)` 作为参考真值，并用实测 anchor 坐标替换默认矩形 anchor 布局。

## tracking5 实验目录整理

tracking5 实验目录统一按配置和用途归档，避免 `out_tracking5*`、旧 batch 目录和当前可用结果混在一起。

整理脚本：

```bash
.venv/bin/python scripts/organize_tracking5_runs.py --root . --dry-run
.venv/bin/python scripts/organize_tracking5_runs.py --root . --apply
```

整理规则：

- 当前可用于组会/论文图表的结果放入 `results/acoustic_simulation/current/`。
- 旧流程、旧 EKF、DOA/offset 消融和短帧验证放入 `results/acoustic_simulation/archive/`。
- 缺少足够配置字段、无法可靠判断来源的目录放入 `results/acoustic_simulation/unclassified/`，等待人工确认。
- 目录不会覆盖已有结果；如目标名冲突，自动追加 `_dup01`、`_dup02`。

统一目录名格式：

```text
YYYYMMDD_HHMM__tracking5__traj-{trajectory}__T-{duration}s__N-{frames}__rt{rt60}__snr{snr}__noise-{noise}__tof-{tofmode}_off{offset}__doa-{doamode}_{steering}__main-{mainmethod}__ekf-{ekfstatus}__tag-{tag}
```

整理后生成：

- `EXPERIMENT_INDEX.md`：人读总索引。
- `experiment_index.csv`：画图、筛选和汇总用机器可读索引。
- `RUN_RENAME_LOG.md`：旧目录到新目录的移动记录。
- 每个实验目录内的 `README.md`：记录配置、关键指标、图像说明和推荐用途。

## 每日实验文档

每日实验报告保存在本目录，使用 Markdown 格式，例如：

- `reports/daily/experiment_report_2026-06-25.md`
- `reports/daily/experiment_report_2026-06-26.md`
- `reports/daily/experiment_report_2026-06-27.md`
- `reports/daily/experiment_report_2026-06-29.md`

每篇报告应写清楚：

- 今天做了什么实验。
- 为什么要做这些实验。
- 实验结果如何。
- 后续还需要做什么。
