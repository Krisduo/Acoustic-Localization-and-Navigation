# dynamic_cart 人工接管快速上手

## 1. 这套代码是干什么的

这套代码用于动态小车声学定位验证：

- `dynamic_cart_sim.py`：轻量仿真，研究速度、延迟、轮询、NLOS、dropout 对声学 range-only 定位的影响。
- `replay_acoustic_experiment.py`：读取真实实验的 anchor 坐标、全站仪真值和声学测距日志，输出定位误差。
- 当前默认主线是 acoustic-only：只看 `ls` 和 `acoustic_ekf`。
- UWB、IMU、fusion 是后续扩展，默认关闭。

它不是完整声场仿真，不能用仿真结果直接宣称真实声学模组精度。

## 2. 最重要的 5 个文件

1. `dynamic_cart_sim.py`：仿真主入口。
2. `dynamic_cart_estimators.py`：LS、RangeEKF、FusionEKF。
3. `dynamic_cart_sensors.py`：声学/UWB/IMU 测量生成。
4. `replay_acoustic_experiment.py`：真实声学日志 replay。
5. `check_acoustic_replay_inputs.py`：真实数据进入 replay 前的体检。

## 3. 最重要的 5 个命令

### 编译检查

```bash
.venv/bin/python -m py_compile dynamic_cart_sim.py dynamic_cart_sensors.py dynamic_cart_estimators.py dynamic_cart_utils.py real_data_io.py replay_acoustic_experiment.py check_acoustic_replay_inputs.py analyze_dynamic_cart_results.py
```

### 跑一个 acoustic-only 仿真

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py \
  --trajectory rectangle \
  --duration-s 5 \
  --output-rate-hz 10 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_sim/quick_acoustic_only \
  --overwrite
```

### 跑真实数据输入检查

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay_input_check/test_example \
  --overwrite
```

### 跑 example replay

```bash
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay/test_example_after_review \
  --overwrite
```

### 分析 acoustic-only factor sweep

```bash
.venv/bin/python code/dynamic_cart_simulation/analyze_dynamic_cart_results.py \
  --input-dirs results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/20260704_163114 \
  --out results/dynamic_cart_simulation/current/dynamic_cart_analysis/quick_review \
  --overwrite
```

## 4. 第一批真实实验怎么跑

1. 先初始化实验目录：

```bash
.venv/bin/python code/real_data_replay/init_acoustic_experiment_folder.py \
  --experiment-name test_static_range \
  --out-root results/real_data_replay/current/real_experiments \
  --overwrite
```

2. 填写：

- `anchor_config.yaml`
- `total_station_truth.csv`
- `acoustic_log.csv`
- `notes.md`

3. 先跑检查：

```bash
bash results/real_data_replay/current/real_experiments/test_static_range/run_check.sh
```

4. 如果没有 FAIL，再跑 replay：

```bash
bash results/real_data_replay/current/real_experiments/test_static_range/run_replay.sh
```

5. 第一眼先看：

- `input_check_report.md`
- `range_error_by_anchor.csv`
- `trajectory_overlay.png`
- `error_vs_time.png`

## 5. 当前不能相信哪些结果

- 不能把 dynamic_cart 仿真结果当成真实声学模组精度。
- 不能在没有全站仪真值时声称定位误差。
- 不能把旧多模态 factor sweep 当成当前 acoustic-only 主结果。
- 不能相信没有检查 timestamp overlap 的 replay 结果。
- 不能只看 `summary.csv`，异常时必须回到逐帧 `results.csv`。
- 不能把 `anchor_i_nlos` 当成真实算法可用信息，它只是仿真诊断标签。

当前最稳妥路线：先做静态点和低速直线实测，确认 anchor 坐标、时间戳、range bias，再做动态矩形轨迹。

