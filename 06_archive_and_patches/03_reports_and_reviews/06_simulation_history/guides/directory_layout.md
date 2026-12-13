# 目录归档说明

## 归档目标

本次整理将原 `sound/` 中混放的代码、实验输入、运行结果和日报拆开。迁移只改变
存放位置，不修改历史 CSV、图片或实验目录名称，避免破坏已有结果的可追溯性。

## 实验与结果的对应关系

| 实验 | 代码入口 | 实验输入 | 当前结果 | 历史结果 |
| --- | --- | --- | --- | --- |
| 波形级声场仿真 | `code/acoustic_simulation/gcc_srp_room_sim.py` | `experiments/acoustic_simulation/` | `results/acoustic_simulation/current/` | `archive/`、`legacy_runs/`、`benchmarks/` |
| 动态小车轻量仿真 | `code/dynamic_cart_simulation/dynamic_cart_sim.py` | `experiments/dynamic_cart_simulation/` | `results/dynamic_cart_simulation/current/` | 当前未另拆 archive |
| 真实数据回放 | `code/real_data_replay/replay_acoustic_experiment.py` | `experiments/real_data_replay/` | `results/real_data_replay/current/` | 当前未另拆 archive |
| 节点侧 C 定位 | `code/embedded_ultrasonic_locator/` | 运行时基站、声速、Tag 高度和时间门限配置 | `code/embedded_ultrasonic_locator/build/`（仅本地测试） | 当前未另拆 archive |

## 旧目录迁移映射

| 旧位置 | 新位置 |
| --- | --- |
| `sound/*.py`、`sound/*.sh` | 按用途迁入 `code/acoustic_simulation/`、`code/dynamic_cart_simulation/` 或 `code/real_data_replay/` |
| `sound/scripts/` | `code/maintenance/` |
| `sound/experiments/real_data_replay/dataset/` | `experiments/real_data_replay/dataset/` |
| `sound/configs/`、`sound/examples/` | `experiments/real_data_replay/examples/` |
| `sound/docs/real_experiment_templates/` | `experiments/real_data_replay/templates/` |
| `sound/out_*/` | `results/acoustic_simulation/legacy_runs/` |
| `sound/outputs/` | `results/acoustic_simulation/benchmarks/` |
| `sound/results/acoustic_simulation/archive/` | `results/acoustic_simulation/archive/` |
| `sound/results/acoustic_simulation/current/dynamic_cart_*` | `results/dynamic_cart_simulation/current/` |
| `sound/results/real_data_replay/current/acoustic_replay*`、真实静态结果 | `results/real_data_replay/current/` |
| 其余 tracking5 当前结果 | `results/acoustic_simulation/current/` |
| `sound/experiment_report_*.md` | `reports/daily/` |
| 组会 PPT、提纲和图片 | `reports/meetings/` |

## 新增文件约定

- 新代码只放 `code/`，维护型一次性脚本放 `code/maintenance/`。
- Python/Shell 代码必须放入对应实验链路子目录，不再直接堆放于 `code/` 根层。
- 节点侧嵌入式 C 代码统一放入 `code/embedded_ultrasonic_locator/`。
- 新实验输入先判断所属链路，再放到 `experiments/<实验链路>/`。
- 新结果必须写入 `results/<实验链路>/current/`，不得重新创建根目录 `out_*`。
- 每日实验报告使用 `reports/daily/experiment_report_YYYY-MM-DD.md`。
- 指南、实验计划、代码评审和结果索引分别放入 `documents/` 对应子目录。
