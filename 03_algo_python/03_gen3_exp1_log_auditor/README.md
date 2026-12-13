# G3 实验①日志审计与USW3过渡

## 当前EXL1入口

从本目录运行：

```bash
python3 -B 01_exl1_entrypoints/exp_capture.py --help
```

此文件只转发到根 `01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py`。解码器唯一实现、固件内部层级和tests均原样保留，不复制或修改协议实现。

Stage A为PS/PC独立UART1采集，Stage B为PL失败状态传播；原源码已含两阶段补丁，不能再次应用。软件解码通过不代表板级验收或采集首尾完整。真实新实验目录在根 `04_data_and_schemas/04_raw_sessions_exp1_to_exp5/` 预留，合成数据独立存储。

## 较早SiteB USW3候选

`02_siteb_usw3_transition/tools/check_siteb_session.py <session-directory>` 使用显式session参数，校验逻辑不变。USW3不等于EXL1，不能混用协议。

`run_validation.py` 的node/Qt/BSP/C测试路径按新根布局定位；`generate_sha256.py` 为拆分后的SiteB组件生成新相对清单。两者输出均写入根 `05_results_and_figures/03_gen3_validation_runs/` 内新运行目录，禁止覆盖旧数据、示例证据或历史哈希清单。需本机gcc、Qt6/qmake6和对应BSP，完整C/Qt构建本轮未执行。

所有修改前Python原字节另存根 `06_archive_and_patches/01_frozen_snapshots/04_pre_migration_python/`；差异只涉及路径、默认输出位置及避免覆盖的输出创建，不改变有效性断言。
