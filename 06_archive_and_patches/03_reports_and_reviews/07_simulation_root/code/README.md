# 代码目录

本目录只存放可执行代码，不存放实验输入和运行结果。代码按实验链路分类，目录
名称与 `experiments/`、`results/` 中的对应分区保持一致。

| 目录 | 用途 | 主要入口 |
| --- | --- | --- |
| `acoustic_simulation/` | 波形级声场、GCC-PHAT、SRP-PHAT、tracking5 和 sweep | `gcc_srp_room_sim.py` |
| `dynamic_cart_simulation/` | 动态小车几何误差注入、LS/EKF、批量实验和分析 | `dynamic_cart_sim.py` |
| `real_data_replay/` | 真实日志质检、replay、静态 LS/EKF 和报告生成 | `check_acoustic_replay_inputs.py`、`replay_acoustic_experiment.py` |
| `embedded_ultrasonic_locator/` | 四基站节点侧 C 定位源码、依赖和主机回归测试 | `src/us_locator.c`、`src/us_ls_core.c` |
| `maintenance/` | 历史结果整理和组会材料生成，不属于主实验入口 | 各独立维护脚本 |

所有 Python 和 Shell 命令仍应从仓库根目录执行，避免相对输入、输出路径落入
代码目录。例如：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py --help
.venv/bin/python code/real_data_replay/replay_acoustic_experiment.py --help
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py --help
```

各链路的文件职责、批量入口和跨目录依赖见对应子目录 README。
