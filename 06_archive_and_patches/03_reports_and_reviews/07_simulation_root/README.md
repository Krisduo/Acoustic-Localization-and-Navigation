# GCC-PHAT / SRP-PHAT 定位实验工程

本工程已经按“实验输入、代码、结果、报告”重新归档。请从仓库根目录执行命令，
不要进入 `code/` 或 `results/` 后运行脚本，否则相对输出路径会偏离统一目录。

## 目录

```text
.
├── code/          # Python、Shell 和维护脚本
├── experiments/   # 各实验链路的说明、配置、样例和真实输入数据
├── results/       # 已有结果和后续新结果，按实验链路分区
├── reports/
│   ├── daily/     # 按日期记录的实验报告
│   └── meetings/  # 组会 PPT、提纲和图片资产
├── documents/     # 指南、计划、评审和历史索引
└── .venv/         # 项目 Python 虚拟环境
```

详细迁移映射见 [目录归档说明](documents/guides/directory_layout.md)。

当前四基站真实静态测试的方案、字段定义、已验证结论和后续执行顺序，见
[声学定位静态测试交接文档](documents/guides/acoustic_static_test_handover_2026-07-26.md)。
节点侧初始化、协议 TOF 回调、时间/单位边界和固件文件清单见
[超声定位固件集成说明](code/embedded_ultrasonic_locator/FIRMWARE_INTEGRATION.md)。

## 四条代码与实验链路

| 实验链路 | 用途 | 输入说明 | 结果位置 |
| --- | --- | --- | --- |
| 波形级声场仿真 | pyroomacoustics、GCC-PHAT、SRP-PHAT、ring9、tracking5 | `experiments/acoustic_simulation/` | `results/acoustic_simulation/` |
| 动态小车轻量仿真 | 几何真值、测距误差、轮询、延迟、NLOS、dropout、EKF | `experiments/dynamic_cart_simulation/` | `results/dynamic_cart_simulation/` |
| 真实数据回放 | 真实声学日志、全站仪真值、静态 LS/EKF、报告 | `experiments/real_data_replay/` | `results/real_data_replay/` |
| 节点侧 C 定位 | 四基站 TOF 滑动聚合、height-aware LS、三站降级与诊断 | 运行时基站/声速/Tag 高度配置和节点量测 | `code/embedded_ultrasonic_locator/build/`（仅本地测试） |

各链路的证据等级不同，报告中不能把轻量仿真、C 合成测试或 example replay
的误差写成真实硬件精度。

## 常用入口

```bash
# 查看波形级声场仿真参数
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py --help

# 查看动态小车轻量仿真参数
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py --help

# 检查真实回放样例输入
.venv/bin/python code/real_data_replay/check_acoustic_replay_inputs.py \
  --anchor-config experiments/real_data_replay/examples/example_anchor_config.yaml \
  --truth-csv experiments/real_data_replay/examples/example_total_station_truth.csv \
  --acoustic-log experiments/real_data_replay/examples/example_acoustic_log.csv \
  --out results/real_data_replay/current/acoustic_replay_input_check/example
```

安装依赖：

```bash
.venv/bin/python -m pip install -r requirements_gcc_srp.txt
```
