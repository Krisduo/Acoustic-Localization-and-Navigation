# 06_archive_and_patches/01_frozen_snapshots

冻结快照、补丁、报告、环境原件与旁支；不删除重复件。

代际：G2, G3, G4。

状态：[FROZEN 冻结]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- `06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/run_ablation.py`
- `06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/run_v0_2.py`
- `06_archive_and_patches/01_frozen_snapshots/03_gen4_pre_watchdog/replay.py`
- `06_archive_and_patches/01_frozen_snapshots/02_gen3_before_patch/vitis/Node/src/main.c`

原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。
