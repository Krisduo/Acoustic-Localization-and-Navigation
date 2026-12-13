# 第二阶段完成报告

新根目录：`/home/xyhi/jrj_organized`。原目录仅读取，未移动、删除或修改。

## 完整性

- 全部 50,224 项映射：43,333 普通文件、6,879 目录、12 符号链接，首次复制逐项原 SHA256 匹配。
- 路径适配 9 个获准的第3/4代 Python 文件；其迁移前原字节另存 `06_archive_and_patches/01_frozen_snapshots/04_pre_migration_python/`，原 SHA256 全部匹配。活动文件记录真实新 SHA256，不声称修改前后哈希相同。
- 固件、原归档、补丁、原数据、第1/2代代码及冻结 YAML 保持原字节。原始目录最终完整重哈希通过；第一阶段14件审计产物及其索引未变。
- 根清单以新根相对路径为键，包含全部映射和新增交付物；清单自身由 `.sha256` 校验，二者不循环自包含。符号链接按链接文本哈希，未跟随外部目标。

## 隔离测试

- gen4_pytest_176: PASS；`python3 -B -m pytest -q -p no:cacheprovider v1_hierarchical/tests`。
- organizer_pytest_26: PASS；`python3 -B -m pytest -q -p no:cacheprovider test_organize_workspace.py`。
- run_session_help: PASS；`python3 -B -m v1_hierarchical.run_session --help`。
- exp1_decoder_help: PASS；`python3 -B exp_capture.py --help`。

旧的两个源根在 bubblewrap 内隐藏，宿主只读、网络隔离；测试前后新树字节与结构完全一致。详细标准输出、命令及退出码见同目录 JSON。

## 使用范围

仅完成软件与迁移验收；未执行 Vivado/Vitis 构建、烧板、Qt UI 交互或硬件实验。Gen1/2 保留旧工作目录依赖，不宣称在拆分布局中直接可运行；两组大小写目录冲突保持不变，详见根索引。原 venv/缓存中的绝对符号链接按原文本保存，不宣称这些历史环境可移植。
