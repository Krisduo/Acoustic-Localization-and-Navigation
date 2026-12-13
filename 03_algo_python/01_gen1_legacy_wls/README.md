# G1 早期LS/WLS与并行研究

状态：LEGACY研究参考。代码全部保持原字节，没有自动替换旧路径或重写导入。

- `01_real_data_replay/`：早期静态LS、标定/Huber及两轮回放。
- `02_acoustic_simulation/`：GCC-PHAT/SRP-PHAT；入口 `gcc_srp_room_sim.py`。
- `03_waveform_diagnostics/`：波形分析三脚本，保留硬编码Windows数据路径。
- `04_dynamic_cart_parallel/`：动态小车仿真/LS/EKF，并行支线。
- `05_report_maintenance/`：旧汇报与维护脚本，部分含移动/覆盖副作用，不作为安全回放入口。
- `06_data_conversion/`：旧数据转换实现。

## 调用工作目录要求

旧GCC类脚本按原 `/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation/` 项目根及其 `code/`、数据、输出相邻关系设计；原system波形脚本则使用自身显式数据路径。仅切换cwd到本代目录不能修复基于 `__file__` 父级或Windows绝对路径的引用。

本轮按用户要求不改G1代码，也未在拆分布局运行旧代测试。若需复现，先依据原脚本/原报告核对工作目录、输入参数和输出位置，在另一份保留原布局的运行副本中执行；不要在保留原目录或冻结包内运行写入型维护命令。这里不宣称旧入口已完成可运行迁移。

历史数据位于根 `04_data_and_schemas/`，旧结果位于 `05_results_and_figures/00_gen1_and_transition_figures/`；精确对应由根相对路径哈希清单及原映射CSV追溯，不使用自动软链接伪装原结构。
