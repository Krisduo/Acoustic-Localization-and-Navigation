# Site B四Anchor静态与受控遮挡最小采集协议

## 范围与原则

Site B只采集四Anchor静态定位和受控遮挡。v0.2代码、参数和评价协议在揭盲前保持不变；Site B坐标重新测量，不沿用Site A坐标。TOF、身份和时间信息优先于波形，波形可关闭或保持现有限频，不要求连续完整传输。

## 设备到主机的最小身份

每条Range记录必须携带并原样保存：

| 字段 | 要求 | 语义 |
|---|---|---|
| `node_addr` | 必须 | 接收Node身份 |
| `boot_id` | 必须 | 同一Node每次上电唯一；重连不得重置 |
| `cycle_id` | 必须 | 四个声学时隙所属的设备轮次；在设备时隙控制器中生成 |
| `measurement_id` | 必须 | 每次BRAM完成唯一；Range与延迟Wave共用 |
| `bs_addr` | 必须 | 物理Anchor逻辑地址，禁止从最近一帧猜测 |
| `group_idx` | 必须 | 当次服务组索引；与配置快照共同解释 |
| `acoustic_slot` | 必须 | 实际锁存声学时隙0–3 |
| `device_tick_us` | 必须 | Node单调时钟；明确是采样开始、采样结束或BRAM完成 |
| `tof_ms` | 必须 | 原始TOF，不只保存换算Range |
| `expected_mask/received_mask` | 每周期必须 | 区分预期Anchor和实际新观测 |
| `fresh_mask/timeout_mask` | 每周期必须 | 不以历史`valid_mask`冒充新鲜度 |
| `slot_status` | 必须 | `OK/UNMATCHED/DUPLICATE/OUT_OF_ORDER/OVERRUN`等 |
| 丢弃计数 | 必须 | BRAM过载、设备Range队列、波形缓存、传输包序号分别累计 |

当前USW2已有`boot_id`、每测量`measurement_id`、`device_tick_us`、`bs_addr`、`acoustic_slot`、`found_idx`、包序号、CRC和丢弃计数；缺少设备`cycle_id`与周期级新鲜度/超时状态。当前`cycle_log.csv`中的`cycle_id`是主机收到Range后自增的日志行号，不是设备周期ID，Site B不得继续混用。

## 时间语义

必须同时记录：

- `device_tick_us`：设备单调时钟。当前代码在BRAM完成中断中锁存，可作为“设备采集完成时刻”；它不是超声发射时刻，也不是波形第一个样本的硬件时间。
- `host_rx_monotonic_ns`：Qt回调收到并解析完成的主机单调时间。
- `host_rx_wall_iso8601`：带时区/UTC标记的主机墙钟，供录像对齐。

若PL能提供采样开始tick，增加`sample_start_tick_us`；否则在元数据中明确`device_tick_us_semantics=BRAM_COMPLETE_ISR`，不得把UART到达时间或波形传输完成时间冒充采样时刻。

## 周期关闭与缺失判定

设备时隙控制器每进入新四站轮次时递增`cycle_id`。每个轮次预期slot 0–3各一次：

1. Range包到达时写入对应`cycle_id + acoustic_slot + bs_addr`；
2. 周期结束发一条短`CYCLE_STATUS`，包含预期、收到、重复、错误时隙和超时掩码；
3. 主机仅按设备`boot_id + cycle_id`组四站，不按到达顺序启发式拼接；
4. 少站周期仍保存所有已到Range，并明确缺失位；
5. 未匹配slot必须记录错误并丢弃，不得回退为BS1。

## Site B配置快照

每个独立session开始前保存只读`config_snapshot.json`，至少包括：

- Node、四个Anchor的设备ID/逻辑地址/固件SHA256；
- `group_idx ↔ bs_addr ↔ acoustic_slot ↔ 物理标签`映射；
- Site B重新测量的Anchor `(x,y,z)`、Node声学中心高度和坐标基准；
- 声速来源、温度传感器/更新时间、默认回退值；
- 每通道固定延迟补偿及其标定依据；没有则写`MISSING`，不得填0；
- UART/LoRa参数、协议版本、波形开关/频率/缓存配置；
- v0.2归档哈希和预注册评价门；
- 操作员、session、run/round计划和时区。

## 采集流程

1. 新建session并保存配置快照；确认四站映射唯一、slot覆盖0–3。
2. 冷启动Node，确认新`boot_id`；记录一次重连测试，确认重连不改变boot ID，重启会改变。
3. 先做无遮挡静态段，再按E2既定R1/R2/R3顺序执行受控遮挡；所有物理动作由人工按键确认。
4. 每段至少等待预注册时长；120秒仅提示，不自动切换标签或停止采集。
5. 每轮按`1/2/0`产生`BLOCK_ON/OFF`，由`events.csv`记录`ACQUISITION_START/END`、`ROUND_START/END`及单调/墙钟时间。
6. 退出前人工结束采集；异常退出保留`ACQUISITION_END_ON_EXIT`或session不完整标记。
7. 现场只做完整性检查：ID唯一性、周期掩码、时间单调、事件序列、丢包计数、CSV可读；不运行Site B性能评价。

## 波形策略

默认优先保存全部Range和时间身份。Site B最低协议允许`waveform_enabled=false`；若开启，沿用低优先级、分块、按`boot_id+measurement_id+bs_addr+slot`配对的USW2机制，并报告不完整波形。波形到达与否不得删除对应Range，也不得离线回填后宣称实时可用。

