# 工作区总索引

本镜像位于 `/home/xyhi/jrj_organized`，由经批准的50,224项映射复制构建。原目录保留，未移动、删除、去重或修改。最新验收状态以 [MIGRATION_STATE.json](MIGRATION_STATE.json) 和 [第二阶段完成报告](06_archive_and_patches/08_migration_verification/phase2_completion.md) 为准，不以目录存在代替验收。

## 六个模块

|模块|职责与边界|
|---|---|
|[01_lower_firmware_ps_pl](01_lower_firmware_ps_pl/README.md)|完整PS/PL、UWB工程；mobile内部vitis/vivado/imports/rtl层级及原字节不变|
|[02_upper_host_pc](02_upper_host_pc/README.md)|Qt上位机、Windows TCP/UDP网关、EXL1串口采集导航|
|[03_algo_python](03_algo_python/README.md)|四代Python实现与整理工具；仅活动G3/G4做路径适配|
|[04_data_and_schemas](04_data_and_schemas/README.md)|协议、标定、历史原始/派生数据和独立合成fixture；真实新实验session目录只预留|
|[05_results_and_figures](05_results_and_figures/README.md)|按代际分离的已有结果；新回放拒绝覆盖非空结果目录|
|[06_archive_and_patches](06_archive_and_patches/README.md)|冻结快照、Stage A/B补丁、报告、环境、旁支、迁移证据及适配前Python原字节|

## 四代演进

|代际|职责|时间证据（不是Git发布）|
|---|---|---|
|[G1 早期LS/WLS及并行仿真](03_algo_python/01_gen1_legacy_wls/README.md)|静态LS/Huber、GCC/SRP、动态EKF、波形及汇报支线|2026年7—9月文档、数据及mtime|
|[G2 RH0 v0→v0.1→v0.2](03_algo_python/02_gen2_rh0_v0_to_v02/README.md)|共享几何求解、软健康度、隔离/恢复及归因研究|10月12日规格；10月27日实现与冻结mtime|
|[G3 实验①EXL1审计](03_algo_python/03_gen3_exp1_log_auditor/README.md)|Stage A PS/PC日志、Stage B PL失败传播；另保留较早USW3过渡分支|12月7日交付、12月8日预检；USW3为10月过渡分支|
|[G4 v1_hierarchical MST](03_algo_python/04_gen4_v1_hierarchical_mst/README.md)|B0/B1a/B1b/H1/H2统一回放、参考重建、因果Stage A批次|12月8日版本标识、12月9日交付报告|

`factor_sweeps`是因素扫描，不是因子图。USW3不等于EXL1；历史1505候选帧不是新采集实验。旧代LEGACY、冻结FROZEN或软件测试通过均不代表硬件/实验验收。

## 当前入口

从本根目录进入G4包容器后运行（保留合法Python包名，不给包内部机械增加数字前缀）：

```bash
cd 03_algo_python/04_gen4_v1_hierarchical_mst
python3 -B -m v1_hierarchical.run_session --help
python3 -B -m v1_hierarchical.run_session --log_dir /absolute/path/to/new_session
python3 -B -m pytest -q -p no:cacheprovider v1_hierarchical/tests
```

默认结果位于 `05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/` 的唯一UTC目录。已有历史回放默认目录非空时拒绝覆盖；重跑 `replay` 必须显式提供新的 `--output`。冻结 `config.yaml` 保持原SHA256；GT及events只进入最终评价，不进入定位/Health算法。

EXL1入口（从本根运行）是轻量转发器，唯一解码实现仍在完整mobile工程内：

```bash
python3 -B 03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/exp_capture.py --help
```

只读复核完整目标清单：

```bash
python3 -B 03_algo_python/00_tools/organize_workspace.py --verify-workspace
```

## 哈希与原件追踪

- [WORKSPACE_HASH_MANIFEST.json](WORKSPACE_HASH_MANIFEST.json) 的全部键相对于本根；记录 `new_rel_path`、带来源根别名的 `orig_rel_path`、当前 `sha256`、`generation`、`status`、类型和原摘要。
- 首次复制全部43,333普通文件及12链接的原SHA256匹配；6,879目录逐项核验存在与类型。链接按链接文本哈希，不跟随外部目标。
- 获准修改的G3/G4 Python原字节先保存于 `06_archive_and_patches/01_frozen_snapshots/04_pre_migration_python/`。修改后主文件记录真实新哈希，`original_sha256` 和 `original_copy_rel_path` 指向原件证明；不声称改动前后哈希相同。
- 原冻结保护清单的绝对键不改字节；运行时只通过迁移来源索引定位新副本，未映射/缺失/哈希错误即失败，不回退旧源。旧元数据中的绝对路径保留为历史出处。
- 清单及其sidecar不循环自包含；sidecar验证清单字节。之后产生新结果或人为更改会使全树清单校验失败，这是快照完整性检测，不应静默忽略。
- [执行计划](06_archive_and_patches/00_audit_evidence/migration_plan.json)、[路径差异](06_archive_and_patches/08_migration_verification/path_adaptations.patch)、[原始映射CSV](06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/file_migration_map.csv)、[完整第一阶段审计](06_archive_and_patches/08_migration_verification/01_phase1_audit/workspace_audit_and_plan.md)。第一阶段副本中的“未执行/待确认”是历史状态，不是本轮最终状态。

## 注意事项

1. **大小写冲突1**：`04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/p03_test_artifacts/SYNTHETIC_E2_FINAL` 与同父目录的 `SYNTHETIC_E2_final`。
2. **大小写冲突2**：上述两个目录各自的 `p03_logs`，即 `SYNTHETIC_E2_FINAL/p03_logs` 与 `SYNTHETIC_E2_final/p03_logs`。

两项在Linux原样共存。跨Windows/默认大小写不敏感文件系统时会冲突，不可直接合并或覆盖；应先使用保留大小写敏感语义的介质/归档策略。没有在Linux强改这些目录或固件内部引用。

完整mobile工程未重写 `vivado.xpr`、`system.bd`、`CMakeLists.txt`；旧Vitis平台配置中仍含Windows绝对路径，构建机环境需另行核验。本次不代表Vivado/Vitis构建、bit/XSA/ELF更新、Qt交互、烧板或真实实验通过。Stage A/B补丁已在既有mobile源码中，不要重复应用。

G1/G2代码及旧维护脚本保持原字节，旧工作目录/绝对路径约束见对应README；不要直接运行可能覆盖历史报告的维护工具。历史venv、缓存和12条符号链接原样保存，不能据此宣称旧环境可移植。新文档位于功能容器或外置导航，不写入完整固件/冻结包内部。
