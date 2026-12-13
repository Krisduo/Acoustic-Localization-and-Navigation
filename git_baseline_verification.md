# Git 基线验收记录

2026-12-11。此文件记录提交前门槛核验；提交 ID 与最终状态以 Git 历史和本轮交付结果为准。

## 哈希差异来源

历史审计报告逐项列出的是 **29 项**；先前答复“28 项”为人工计数错误。根迁移清单原字节保留，不为后续升级回写。两轮升级证据的 before/after SHA256 逐项组成从迁移清单到当前文件的连续链：第一轮独有 7 项、第二轮独有 11 项、两轮连续修改 11 项；无法解释 0 项。详见 git_baseline_differences.json。

证据：05_results_and_figures/03_events_interface_validation_20261209/integrity.json 与 events_interface.patch；04_events_rounds_validation_20261209/workspace_integrity.json、allowed_deltas.json 与 events_rounds.patch。上述五文件的摘要全部与各自 artifact_sha256.json 一致，轻量证据链现纳入跟踪。未执行这些历史验证脚本，未读取旧源目录。

01_lower_firmware_ps_pl/ 与 06_archive_and_patches/ 共 36,691 个清单文件/链接，SHA256 无漂移。清单中记录的冻结配置 7 处均命中 017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe（此外清单外后续合成输出也可能包含同内容）。

## 跟踪范围修订

- 根 WORKSPACE_HASH_MANIFEST.json（47,608,193 字节）忽略，本地保留；其 sidecar 继续跟踪。大清单与原始实测数据须独立冷备份。
- 协议 peer_copy 中的 PDF/PPTX 与 system_copy 对应文件逐字节一致，忽略这两份冗余镜像，保留 system_copy。
- 两份 CMSIS arm_linear_interp_data.c 是各自固件工程的真实依赖源码，继续保留。
- 归档压缩包、历史环境、构建缓存、批量图片和原始流仍忽略；未删除本地原件。
- 本轮全树字节/权限快照 git_baseline_existing.sha256.json.gz 与 git_baseline_existing.modes.json.gz 仅本地保留并忽略；其作用是复核本次操作，不替代原始清单或冷备份。

实际 Git 暂存结果（添加本验收记录之前）：8,341 文件、146,455,390 字节。与第一阶段估计不同，以 Git 原生 ignore/索引匹配为准。本验收记录追加一个文件，最终统计在提交后报告。

超过 2 MB 的跟踪文件只有 4 项：两份 CMSIS C 源码各 4,322,086 字节；system_copy 的协议 PDF 3,648,931 字节、PPTX 7,155,846 字节。最大 7.155846 MB，全部低于 25 MB。既有 PPTX 是显式 >5 MB 例外；本轮所有新增文件均 <5 MB。

## 字节与权限保护

core.autocrlf=false、core.ignorecase=false、core.quotepath=false。仓库未发现既有 .gitattributes；新增文件仅二进制 -diff，不设 text/eol/filter。局部 attributesFile/excludesFile 指向 /dev/null，避免继承全局规则。Git 初始化不安装模板钩子。

首次暂存 8,341 个 blob 全量与工作树逐字节一致，0 差异。提交前对 44,307 项快照复核，文件/链接内容 0 变化、权限 0 变化。此快照包含前次审计报告及差异分类记录；本轮新增的规则/工作流可继续完善，不计入原始源码漂移。唯一获准权限修复目标为 Git 元数据目录，既有源码、冻结配置、归档、清单均不修改。

## 复核差异路径

- `02_upper_host_pc/01_qt_host/slot_system_ui/E2Control.h`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/ExperimentLog.h`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/MainWindow.cpp`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/check_e2_logs.py`：第一轮 events 接口统一；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/p03_logger_runtime_test.cpp`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/p03_logger_runtime_test.pro`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/slot_system_ui.pro`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/01_qt_host/slot_system_ui/test_p03_schema.py`：第一轮 events 接口统一；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/E2Control.h`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/ExperimentLog.h`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/MainWindow.cpp`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/check_e2_logs.py`：第一轮 events 接口统一；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/p03_logger_runtime_test.cpp`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/p03_logger_runtime_test.pro`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/slot_system_ui.pro`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/test_p03_schema.py`：第一轮 events 接口统一；哈希链一致。
- `02_upper_host_pc/README.md`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/README.md`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition/tools/check_siteb_session.py`：第一轮 events 接口统一；哈希链一致。
- `03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition/tools/run_validation.py`：第一轮 events 接口统一；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/README.md`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/evaluate.py`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/replay.py`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/run_session.py`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/run_synthetic_benchmark.py`：第一轮 events 接口统一；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_evaluate.py`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_run_session.py`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/watchdog_delivery_report.md`：第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
- `04_data_and_schemas/01_schemas_and_protocols/README.md`：第一轮 events 接口统一 → 第二轮 Qt 原生导出/五类事件/分轮评价；哈希链一致。
