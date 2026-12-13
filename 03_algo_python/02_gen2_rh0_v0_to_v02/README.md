# G2 RH0 v0、v0.1、v0.2

状态：LEGACY开发/历史候选，不等于验证通过。所有本代代码保持原SHA256；共享 `replay_core.py` 属本代，未因WLS名称移入G1。

- `01_rh0_development/`：`run_ablation.py`、共享框架及合法包名 `v0_1/`、`v0_2/`；v0.2入口为 `v0_2/run_v0_2.py`。
- `02_source_data_auditor/`：源数据预审脚本与notebook。
- V02完整冻结包位于根 `06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/`，内部源码、配置、结果及说明未改。

## 调用工作目录要求

原RH0工作目录为 `/home/xyhi/jrj/system/PaperB_RH0_Development/`，模块与 `frames_complete.csv`、`frames_incomplete.csv`、标定/参数及结果邻接；`v0_1`、`v0_2` 保留共享父级依赖。源数据审计器原工作目录为 `/home/xyhi/jrj/system/PaperB_Source_Data_Audit/`，依赖原数据布局。

这些资源现已分类到04/05模块，仅cd到本目录不能消除基于脚本父目录或旧绝对路径的依赖。本轮按授权仅适配G3/G4，不改G2代码/冻结快照，也未宣称旧代测试已通过。复现须先另建保留原布局的运行副本，核对旧报告规定的cwd和输入/输出；不要直接在原目录或冻结档案中执行有写入的脚本。

重建1505候选帧位于根 `04_data_and_schemas/03_raw_sessions_historical/02_reconstructed_1505_candidates/`，G2标定位于 `04_data_and_schemas/02_calibration_and_maps/02_gen2_development/`，旧结果位于 `05_results_and_figures/01_gen2_legacy_plots/`。源与目标一一对应见根清单和完整映射。
