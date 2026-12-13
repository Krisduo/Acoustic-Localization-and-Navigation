# 02_upper_host_pc

Qt 上位机与 PC 串口采集入口。

代际：G1/PARALLEL, G1→G3, G2→G3。

状态：[ACTIVE 主线], [LEGACY 历史]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- `02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/main.cpp`
- `02_upper_host_pc/03_timeslot_reference/TIMESLOTSYSTEM/src/main.cpp`
- `02_upper_host_pc/01_qt_host/slot_system_ui/main.cpp`

## E2 事件文件

两套活动Qt通过共享 `StandardEventLog.h` 原生维护标准11列 `events.csv`，同时保留 `p03_events.csv`（主线8列、SiteB11列）、原 `event_log.csv` 及其检查器。原始BLOCK操作点没有事件类型字段，新的物理类型以标准区间表为准。

E2类型选择支持OCCLUSION/STOP_TX/POWER_OFF/COMM_DROP/NODE_REBOOT；ON后冻结类型，OFF只能结束原事件。按钮只记录人工确认，不实际发停发、断电或重启命令。ON创建区间，OFF更新相同ID；退出不补物理结束。当前快照以QSaveFile原子保存，已有初始文件不覆盖。

运行工作目录必须提供 `events_config.json`，显式声明 `anchor_addresses`（BSn到唯一非零16位地址）、`time_uncert_ms`（非负毫秒）及可选notes。模板见 `../04_data_and_schemas/01_schemas_and_protocols/05_events_v1/events_config.template.json`；null须替换成实物核验值，不默认站址或200ms。配置缺失/错误时拒绝E2启动，普通P03采集不受阻。PC时间由UTC毫秒整数乘1000，字段单位微秒但分辨率仍为1ms。

`rounds.csv` 记录实际轮次按钮的 `session_id,round_id,start_ts_pc_us,end_ts_pc_us`，轮次观察结束不等于物理事件OFF。评价时将真实轮界按scope填入独立校准过的event_context；此表不证明PC/设备时钟同步。

旧P03转OCCLUSION的显式命令见 `../03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/README.md`；完整字段、枚举、时基、误差与分轮评价规范见 `../04_data_and_schemas/01_schemas_and_protocols/README.md`。历史目录里的旧文件不改名、不覆写。软件构建和自动化不等于手工UI或板级验收。

两套app/runtime已构建，并用QtTest离屏实际操作下拉框和按钮，验证五类型、锁定、重复ON/OFF、输入焦点、无效配置和退出开放事件；导出文件还直接交给Python严格解析与分轮评价。未做手工桌面或硬件验收。SiteB旧wave夹具使用device cycle_id=7，原P03“连续session ID”检查在修改前后均拒绝；未放宽检查，非时钟CSV字段与PCM字节对照一致。

根SHA256清单仍是迁移完成时的历史快照；本次活动接口变更不回写该快照。冻结包和固件内部保持原字节。
