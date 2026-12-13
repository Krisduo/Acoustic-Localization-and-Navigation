# 人工接管速查表

日期：2026-07-04  
用途：快速理解和使用当前声学定位仿真 / replay 工程。本文只给可执行入口和避坑提醒；字段细节以 `docs/code_field_dictionary_2026-07-04.md` 和 `docs/naming_audit_2026-07-04.md` 为准。

## 一、当前工程一句话说明

当前工程分成四条链路，别把它们混成一条：

1. `gcc_srp_room_sim.py --mode tracking5`
   旧完整声场 / tracking5 smoke 链路，只做历史对照和少量帧验证，不作为当前动态实验主线。
2. `dynamic_cart_sim.py`
   当前 acoustic-only 动态误差注入仿真主线，用于设计和解释真实小车实验。
3. `check_acoustic_replay_inputs.py`
   真实实验 replay 前的数据质控脚本，必须先于 replay 运行。
4. `replay_acoustic_experiment.py`
   全站仪 truth + 声学日志 replay 主线，用于真实实验误差评估。

## 二、我现在应该优先使用哪条链路

当前主线不是 tracking5；当前主线是：

dynamic_cart acoustic-only 仿真
→ input check
→ replay_acoustic_experiment
→ 静态测距 / 静态定位 / 停走式轨迹实测。

tracking5 只保留作声场级 smoke 和历史对照，不作为当前主结论来源。

## 三、tracking5 怎么看

tracking5 是旧声场级 smoke：

- 每帧很慢。
- `trajectory-duration=5` 只是快速验证，速度会显得不真实。
- `trajectory-duration=180` 更合理，但仍只适合少量帧 smoke。
- EKF 没启用时不要看 `ekf_error_m`。
- `main_method=range_only` 时，主指标看 `main_error_m` / `selected_method_error_m` / `range_only_error_m` / `raw_error_m`。
- `tof_doa_error_m` 是 legacy field，不要默认解读成 TOF+DOA 融合误差。

最小 smoke 命令，只验证能跑通和字段是否正常：

```bash
PYTHONUNBUFFERED=1 .venv/bin/python -u code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --room-dim 30,20,3.5 \
  --anchor-size 29,19 \
  --trajectory rectangle \
  --trajectory-duration 180 \
  --tracking-rate 10 \
  --max-frames 1 \
  --progress-every 1 \
  --main-method range_only \
  --tof-offset-samples -38 \
  --out results/acoustic_simulation/legacy_runs/out_tracking5_manual_smoke
```

## 四、dynamic_cart 怎么跑

当前默认只输出：

- `ls`
- `acoustic_ekf`

UWB / IMU / fusion 默认关闭。

acoustic-only ideal smoke：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --speed-mps 0.5 \
  --duration-s 5 \
  --output-rate-hz 10 \
  --measurement-mode sync \
  --acoustic-range-sigma-m 0 \
  --tof-offset-m 0 \
  --dropout-prob 0 \
  --nlos-prob 0 \
  --measurement-delay-s 0 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/doc_annotation_ideal_smoke \
  --overwrite
```

20 s rectangle acoustic-only，用于当前主线的小规模动态误差注入验证：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --speed-mps 0.5 \
  --duration-s 20 \
  --output-rate-hz 10 \
  --measurement-mode sync \
  --acoustic-range-sigma-m 0.01 \
  --tof-offset-m 0.02 \
  --dropout-prob 0.02 \
  --nlos-prob 0.05 \
  --measurement-delay-s 0.05 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/rectangle_acoustic_only_20s \
  --overwrite
```

## 五、replay 怎么跑

顺序必须是：

1. 准备 `anchor_config.yaml`
2. 准备 `total_station_truth.csv`
3. 准备 `acoustic_log.csv`
4. 先跑 `check_acoustic_replay_inputs.py`
5. 再跑 `replay_acoustic_experiment.py`

输入质检，真实数据必须先跑这一条：

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/input_check_example \
  --overwrite
```

replay，只有 input check 没有 FAIL 后再跑：

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/example_replay \
  --overwrite
```

## 六、当前最重要的字段

### tracking5

- `main_method`
- `raw_method`
- `main_error_m`
- `selected_method_error_m`
- `range_only_error_m`
- `raw_error_m`
- `ekf_error_m`
- `tof_doa_error_m`

### dynamic_cart

- `error_ls`
- `error_acoustic_ekf`
- `acoustic_accepted_count`
- `acoustic_rejected_count`
- `measurement_delay_s`
- `poll_interval_s`
- `anchor_i_nlos` / `nlos_anchor_count`
- `anchor_i_valid` / `dropout_anchor_count`

### replay

- `frame_output_timestamp_s`
- `anchor_i_measurement_timestamp_s`
- `max_anchor_time_span_s`
- `anchor_i_range_true`
- `anchor_i_range_acoustic_meas`
- `anchor_i_range_error`
- `range_error_by_anchor.csv`
- `replay_diagnostics.csv`

## 七、当前不能误解的点

1. `tof_doa_error_m` 不是任何情况下都代表 TOF+DOA 融合。
2. tracking5 smoke 不是正式动态结论。
3. dynamic_cart 是轻量误差注入仿真，不是完整声场仿真。
4. replay 第一版是窗口聚合，不是严格逐 range 异步 EKF。
5. 真实系统精度必须以后续全站仪实测为准，不能用轻量仿真结果直接宣称。
6. EKF mean error 下降不等于 p95 稳定性一定提升。
7. NLOS label 只能用于事后分析，不能作为 estimator 输入。

## 八、我人工接管代码的 3 天阅读计划

第 1 天：

- 读 `docs/code_field_dictionary_2026-07-04.md`
- 读 `docs/naming_audit_2026-07-04.md`
- 跑 tracking5 1-frame smoke
- 跑 dynamic_cart ideal smoke

第 2 天：

- 读 `dynamic_cart_sim.py`
- 读 `dynamic_cart_sensors.py`
- 读 `dynamic_cart_estimators.py`
- 手推 `RangeEKF.update_ranges`

第 3 天：

- 读 `check_acoustic_replay_inputs.py`
- 读 `replay_acoustic_experiment.py`
- 跑 example input check
- 跑 example replay
- 查看 `range_error_by_anchor.csv` 和 `replay_diagnostics.csv`

## 九、第一批真实实验怎么做

不要一上来做连续动态小车。

推荐顺序：

1. 静态单 anchor 测距
2. 四 anchor 静态定位
3. 停走式轨迹
4. 最后才做低速连续动态

## 十、最后一页总结

- 当前主线是 dynamic_cart acoustic-only + replay，不是 tracking5。
- tracking5 只适合 smoke 和历史对照。
- `tof_doa_error_m` 必须当 legacy field 看。
- dynamic_cart 默认只看 `ls` 和 `acoustic_ekf`。
- replay 先做 input check，再做 replay。
- 真值时间对齐、anchor 坐标和 range bias 比滤波器花活更重要。
- 低速停走式实测比连续动态更适合第一批验证。
- `p95` 和 `max` 比 mean 更能暴露问题。
- `nlos` / `dropout` 只能当标签，不能当输入。
- 现在不建议先写 C++，先把 Python 语义和数据流读透。
