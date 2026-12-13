# 真实数据 replay 与静态分析代码

本目录对应：

- 实验输入：`experiments/real_data_replay/`
- 实验结果：`results/real_data_replay/`

## 文件分类

- `real_data_io.py`：基站配置、声学日志和全站仪真值读取。
- `check_acoustic_replay_inputs.py`：replay 前的数据质量检查。
- `replay_acoustic_experiment.py`：真实日志 replay 主入口。
- `init_acoustic_experiment_folder.py`：生成新实验目录和运行模板。
- `analyze_real_static_ls.py`：静态 LS、窗口和 leave-one-anchor-out。
- `analyze_real_static_ekf_robust.py`：静态 EKF、门控和稳健估计。
- `analyze_real_static_calibrated_huber_ls.py`：标定与 Huber LS 对照。
- `analyze_tof_sound_speed_offset.py`：TOF、等效声速和偏移诊断。
- `analyze_two_session_replay.py`：两轮 XLSX 标准化、时间对齐及鲁棒 LS/EKF 对比。
- `build_real_static_ekf_report.py`：生成静态 EKF 阶段报告。
- `check_real_static_report_browser.py`：报告浏览器显示检查。

标准顺序是先检查输入，再执行 replay：

```bash
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py --help
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py --help
```

两轮现场静态数据可直接运行：

```bash
.venv/bin/python code/real_data_replay/analyze_two_session_replay.py --overwrite
```

若已有标准化 CSV，可让 CSV 成为唯一实验输入：

```bash
.venv/bin/python code/real_data_replay/analyze_two_session_replay.py \
  --normalized-csv-dir 声学定位新一轮CSV \
  --out results/real_data_replay/current/two_session_csv_robust_replay \
  --overwrite
```

该入口按不重叠的四基站轮询周期统计独立样本，并显式处理原始 BS 编号到物理基站
坐标的映射。标准化 CSV 保留全部原始测量，异常、无效时间和定位窗外数据只增加标志。

本链路复用 `../dynamic_cart_simulation/` 中的 range LS 和 EKF。跨目录复用只
涉及算法实现，不会把仿真真值、NLOS 标签或其他不可用信息带入真实 estimator。
