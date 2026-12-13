# Site B采集协议修改说明

## 结论与边界

本目录是从真正的同传Node工程`system_mobile_positioning/vitis/Node/`和现有Qt上位机复制出的独立开发副本。正式固件、Range Health v0.2、定位公式、TOF计算、Anchor坐标和原始数据均未修改，也未执行烧录。

当前副本实现了USW3采集元数据和严格时隙校验；软件证据为`SOFTWARE_SIM_PASS`。由于没有连接Node、Gateway和四个Anchor，也没有本机Vitis ARM交叉工具链，本报告不作`HARDWARE_PASS`声明。

## 源码核查结果

- 实际入口为`node/src/main.c:67`附近的`main()`；BRAM完成中断是`node/src/bram.c:22`的`IntrHandler()`。
- 周期调度由`node/src/slot_ctrl.c:43`的`slot_ctrl_tick()`推进。实际编译常量是40个UWB槽、每槽20 ms，四个声学槽各200 ms，完整周期为0.8 s。原`slot_ctrl.h`中“100槽”注释已经修正。
- 原`node/src/sound_speed.c`在非法或未映射slot时会回退服务组第一个Anchor。副本在`node/src/sound_speed.c:86-111`改成严格映射，绝不静默归为BS1。
- `device_tick_us`在`node/src/bram.c:22-31`的BRAM完成中断中取得，语义是`BRAM_COMPLETE_ISR`，不是波形首采样时刻。
- 原有定位调用仍是`us_locator_on_tof(sender,tof_ms,ts_us)`；仅当新鲜、有效、映射唯一且周期已对齐时调用，见`node/src/bram.c:103-124`。TOF数值和定位算法未改变。

## 最小修改

1. `slot_ctrl.c/.h`
   - 在调度器自然回卷处生成`cycle_id`，不是按四个接收包计数。
   - 硬同步产生一个新的“未对齐部分周期”；只有下一次自然回卷后的完整周期才置`cycle_aligned=1`。
   - 使用序列锁式快照一次读取`cycle_id/acoustic_slot/cycle_aligned`，避免中断跨边界混读。
2. `siteb_acquisition.c/.h`
   - 新增无Xilinx依赖、可单元测试的严格slot映射和周期状态机。
   - 记录`expected/received/fresh/timeout/error/stale/never_seen`，并检测重复与乱序。
3. `sound_speed.c/.h`
   - 映射返回显式状态；非法、未映射或重复配置均返回错误，不再回退BS1。
4. `bram.c`
   - 在BRAM完成时锁存测量身份。
   - 无效slot、重复测量、未对齐周期或无效TOF只发送错误记录，不进入定位。
5. `wave_stream.c/.h`
   - 协议升级为USW3，Range、Wave和Cycle Status共享`boot_id/measurement_id/cycle_id`。
   - `measurement_id`仍在真实BRAM完成事件产生，波形延迟发送仍保留原ID。
   - `boot_id`为首次入网后网关同步UTC微秒值，复合主键为`(node_addr,boot_id)`；后续校时或主机重连不改变它。
   - 完整波形默认关闭；若以后显式启用，限额6000 B/s且仍使用低优先级队列。
6. Qt上位机
   - `WaveStreamProtocol`解析USW3和CRC；`GatewayBridge`拒绝不一致Range元数据并保存错误/周期状态。
   - `ExperimentLog`新增`tof_raw.csv`、`cycle_status.csv`和原子写入的`config_snapshot.json`；保留原TOF、声速、Position、波形索引和E2事件逻辑。
   - `events.csv`增加人工确认语义和不确定性字段，每个事件写入后flush。

## USW3协议

固定头72 B，负载后附CRC32 4 B，所有整数为小端。主要字段偏移如下：

| 偏移 | 字段 | 大小 |
|---:|---|---:|
| 0 | magic `A5 5A` | 2 |
| 2 | version=`3`, type, flags, header_size=`72` | 4 |
| 6 | payload_length | 2 |
| 8 | packet_seq | 4 |
| 12 | boot_id | 8 |
| 20 | measurement_id | 4 |
| 24 | cycle_id | 4 |
| 28 | device_tick_us | 8 |
| 36 | node_addr, bs_addr | 4 |
| 40 | acoustic_slot, group_idx, slot_status, cycle_aligned | 4 |
| 44 | 波形分块字段 | 10 |
| 54 | 七类mask与cycle_complete | 8 |
| 62 | capture_drop, tx_drop | 8 |

包类型：`1=RANGE`、`2=WAVE_CHUNK`、`3=TRANSPORT_STATUS`、`4=CYCLE_STATUS`、`5=MEASUREMENT_ERROR`。Range包84 B；周期/传输状态包120 B。

## 串口带宽预算

硬件配置由BSP/DTS证明为115200、8N1，理论有效字节率为115200/10=`11,520 B/s`。

| 项目 | 频率 | 单包 | 字节率 |
|---|---:|---:|---:|
| 四站Range | 5包/s | 84 B | 420 B/s |
| Cycle Status | 1.25包/s | 120 B | 150 B/s |
| Transport Status | 1包/s | 120 B | 120 B/s |
| 合计（无错误包、无波形） |  |  | **690 B/s（5.99%）** |
| 波形显式启用后的上限 |  |  | 6000 B/s |
| 含波形理论上限 |  |  | **6690 B/s（58.07%）** |

Site B默认关闭完整波形，因此为IMU转发、Position和突发错误包保留约10,830 B/s理论空间。IMU实际占用率尚未在硬件上测量；正式实验前必须观察`forward_queue_drop_count/priority_queue_drop_count`均为0。若不为0，不能仅凭静态预算放行。

## boot_id可靠性边界

64位同步UTC微秒在软件模拟中对连续重启时间无碰撞，且主机重连/后续校时不会改变当前boot身份。但设备没有NVM启动计数器，网关时钟回退或重复下发同一微秒值时仍可能碰撞。因此该机制是本实验会话内的条件可靠方案，不是数学上的全局唯一ID；硬件重启测试是采集放行条件。

## 修改文件

Node：`bram.c`、`join_fsm.c`、`main.c`、`slot_ctrl.c/.h`、`sound_speed.c/.h`、`wave_stream.c/.h`，新增`siteb_acquisition.c/.h`。

主机：`ExperimentLog.h`、`GatewayBridge.cpp/.h`、`MainWindow.cpp`、`WaveStreamProtocol.cpp/.h`、运行测试与日志检查脚本。全部修改仅存在本目录副本。
