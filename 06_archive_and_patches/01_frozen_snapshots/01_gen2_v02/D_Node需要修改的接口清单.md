# Site B前Node与上位机最小接口修改清单

本文件只列接口，不修改、不编译、不烧录固件。

## 实际运行代码定位

- 同时测距与限频波形的Node：`system_mobile_positioning/vitis/Node`。
- `system_wave_capture/vitis/Node`是历史240帧ASCII批量导出程序；其`main.c:141-157`会停定时器、关闭中断、完整发送后死循环，README已明确禁止用于同传实验。
- 上位机入口：`host_app/slot_system_ui/main.cpp:10-23`；USW2解析：`WaveStreamProtocol.cpp`和`GatewayBridge.cpp:212-358`；CSV与E2事件：`ExperimentLog.h`。
- Base station负责按分配时隙发声；当前Site B身份闭环在Node接收端完成，本阶段没有证据要求修改Base station定位算法或发声时序。

## 必须修改的代码

| 优先级 | 文件/接口 | 最小修改 | 依据 |
|---|---|---|---|
| P0 | `system_mobile_positioning/vitis/Node/src/sound_speed.c:86-104` | 未匹配或重复slot返回错误0/`0xFFFF`，累计`unmatched_slot_count`；禁止回退服务组第一个Anchor | 当前实现会静默把错误slot归为BS1，直接破坏物理身份 |
| P0 | `Node/src/slot_ctrl.c/.h` | 导出单调`cycle_id`，在四站轮次边界递增，并提供ISR可原子读取的`cycle_id+slot`快照 | 当前只有slot，没有可随Range传输的设备四站轮次 |
| P0 | `Node/inc/wave_stream.h`、`src/wave_stream.c` | 协议升级并携带`cycle_id`、明确的时间语义和slot状态；保留现有`measurement_id`用于Range/Wave唯一配对 | 当前measurement ID每BRAM完成递增，不能把四个Anchor直接识别为同一轮 |
| P0 | `Node/src/bram.c:22-35,65-120` | ISR同时锁存cycle/slot/tick；解析sender失败时不调用定位、不发送伪Range、不采波形，并上报错误状态 | 当前身份在ISR后才由slot查表，且sender函数有BS1回退 |
| P0 | `Node/src/wave_stream.c:101-129`、`join_fsm.c:180-189` | 把`boot_id`改为可证明的每次上电唯一值；重连保持不变，重启必改变 | 当前32位值由同步时间、node地址异或生成，属于best-effort且无NVM计数 |
| P0 | `Node/src/wave_stream.c` | 增加短`CYCLE_STATUS`：`expected/received/fresh/timeout/duplicate/wrong_slot`掩码及BRAM/Range/波形丢弃计数 | 主机不能仅凭单包`valid_mask`推断四站新鲜度 |
| P0 | `host_app/slot_system_ui/WaveStreamProtocol.h/.cpp` | 解析新协议字段、CRC和长度；保留USW2兼容或显式拒绝版本不符 | 主机目前头部没有cycle/status字段 |
| P0 | `host_app/slot_system_ui/GatewayBridge.cpp` | 按`boot_id+cycle_id`聚合状态；检查`group_idx/bs_addr/slot`与session配置一致；错误映射明确发信号/计数 | 不能让主机再次启发式按到达顺序组帧 |
| P0 | `host_app/slot_system_ui/ExperimentLog.h:215-247` | 新增`device_cycle_id`和周期状态字段；把当前主机自增`cycle_id`改名`host_range_row_id`，避免语义混淆 | 当前CSV的cycle ID并非设备周期 |
| P0 | `MainWindow`/`ExperimentLog` | session开始写`config_snapshot.json`，保存Site B映射、坐标/高度、声速/延迟、协议及固件哈希 | 当前UI有坐标配置，但logger没有完整配置快照 |
| P1 | Node/PL时间接口 | 若硬件可用，增加`sample_start_tick_us`；否则保留BRAM完成tick并写清语义 | 当前`device_tick_us`在BRAM完成ISR锁存，不是样本0时间 |
| P1 | 主机完整性检查脚本 | 增加boot/cycle唯一性、四slot覆盖、错误slot为0、事件序列、设备/主机时间单调和丢弃计数检查 | Site B现场只做数据完整性，不做算法评分 |

## 已经具备，不必重复开发

- Node单调tick：`axi_timer.c:13,24-29,227-235`，不受墙钟同步回拨影响。
- 每次BRAM完成生成`measurement_id`，Range和延迟Wave共用同一身份：`bram.c:22-35`、`wave_stream.c:119-143`。
- `bs_addr`、`acoustic_slot`、`found_idx`已经进入USW2头；PCM为有符号24-bit little-endian。
- Range/status高优先级、波形低优先级有界分包：`uartlite_pl_intr.c:103-133`；波形默认8,000 B/s、64样本/块、两帧环形缓存、满时丢新并计数。
- 主机支持半包/粘包、CRC失败重同步、包序号缺口、最多4帧波形重组及不完整标记：`GatewayBridge.cpp:212-358`。
- 主机CSV记录同源主机单调时间和UTC墙钟；USW2 Range记录设备boot/measurement/tick/slot。
- `events.csv`已有人工E2开始/结束、轮次和`BLOCK_ON/OFF`；长按、重复键、直接切换均受保护，120秒只提醒。
- Logger退出会先完成波形不完整标记，再排空文件队列：`ExperimentLog.h:520-523`及成员析构逆序。

## 仅需记录的实验配置

- Site B全新Anchor平面坐标、安装高度、Node声学中心高度、坐标原点和测量工具精度；
- 物理标签、SN、`bs_addr`、`group_idx`、`acoustic_slot`四者映射；
- 温度/声速来源、更新周期、通道固定延迟；未知项写`MISSING`；
- 每台设备固件/bitstream SHA256、供电与电池状态；
- session/round计划、操作员、录像时间基准和遮挡板规格；
- 是否启用波形及其捕获/传输配置。

## 因硬件限制暂时无法确认

- 是否有可安全写入的NVM/唯一硬件ID用于持久boot counter；若没有，需要网关下发随机session nonce并由Node回显。
- PL是否能输出波形第一个样本的硬件tick；当前只能证明BRAM完成ISR tick。
- Base station发射端是否能提供同一cycle的硬件事件ID；最低方案先由Node时隙控制器生成接收cycle ID。
- 设备端固定通道延迟和声学中心高度仍缺实测值，不能默认0。

