# Site B字段与状态定义

## 身份和时间

| 字段 | 生成位置 | 语义 | 禁止解释 |
|---|---|---|---|
| `boot_id` | 首次入网后时间同步 | 该Node启动的64位同步UTC微秒身份；与`node_addr`联合使用 | 不是永久硬件序列号 |
| `cycle_id` | 调度器回卷/硬同步 | 真实0.8 s调度周期身份 | 不是主机每收四包拼出的组号 |
| `measurement_id` | BRAM完成中断 | 单次真实测量事件序号 | 不是主机到达序号 |
| `device_tick_us` | BRAM完成中断 | Node单调时钟的BRAM完成时刻 | 不是波形首采样时刻 |
| `host_rx_monotonic_ns` | Qt信号回调 | 主机收到并解析记录的单调时刻 | 不是设备采样时刻 |
| `host_rx_wall_iso8601` | Qt信号回调 | 带UTC标志的录像关联时间 | 不用于计算设备TOF |

主键推荐：测量为`(node_addr,boot_id,measurement_id)`；周期为`(node_addr,boot_id,cycle_id)`；Anchor身份必须同时保存`group_idx/bs_addr/acoustic_slot`。

## slot_status

| 值 | 名称 | 是否允许进入定位 |
|---:|---|---|
| 0 | `OK` | 是，同时还需TOF有效且周期已对齐 |
| 1 | `INVALID_SLOT` | 否 |
| 2 | `UNMAPPED_SLOT` | 否 |
| 3 | `UNALIGNED_CYCLE` | 否 |
| 4 | `DUPLICATE_MEASUREMENT` | 否 |
| 5 | `OUT_OF_ORDER` | 否 |
| 6 | `TOF_INVALID` | 否 |
| 7 | `DUPLICATE_SLOT_MAPPING` | 否 |

任何非0状态均以`MEASUREMENT_ERROR`发往主机，`tof_raw.csv`中`range_valid=false`，不得静默改成BS1。

## 周期mask

低四位按`group_idx=0..3`对应四个Anchor。`error_mask`的bit7表示无法归到任何Anchor的slot级错误。

| 字段 | 定义 |
|---|---|
| `expected_mask` | 当前服务组中配置了合法声学slot的Anchor |
| `received_mask` | 本周期看到BRAM完成且能唯一映射到Anchor；不代表TOF有效 |
| `fresh_mask` | 本周期新收到、映射唯一、TOF有效、周期已对齐并允许发布的Anchor |
| `timeout_mask` | 周期结束时`expected & ~received`，即本轮完全未收到 |
| `error_mask` | 收到但无效、重复、乱序、未对齐或无法归属的错误位 |
| `stale_mask` | 以前出现过有效值、但本周期不在`fresh_mask`；仅表示可能有历史缓存，系统不复用它 |
| `never_seen_mask` | 本次启动以来从未产生有效新测量的预期Anchor |
| `cycle_complete` | 已对齐且`fresh==expected`、`timeout=0`、`error=0` |

这些mask有意正交：例如一个Anchor可同时`timeout=1, stale=1`，表示“本轮未收到，但以前见过”；`received=1, error=1, fresh=0`表示“本轮收到但无效”。这不是矛盾。

## 周期状态示例

| 情形 | received | fresh | timeout | error | stale | never_seen |
|---|---:|---:|---:|---:|---:|---:|
| 四站正常 | 0x0F | 0x0F | 0 | 0 | 0 | 0 |
| BS1首次缺包 | 0x0E | 0x0E | 0x01 | 0 | 取决于历史 | 取决于历史 |
| BS1收到但TOF无效 | 0x0F | 0x0E | 0 | 0x01 | 取决于历史 | 取决于历史 |
| 非法raw slot | 其余站决定 | 其余站决定 | 其余站决定 | bit7=1 | 按历史 | 按历史 |
| BS1恢复 | 0x0F | 0x0F | 0 | 0 | 0 | 0 |

## CSV文件

- `tof_raw.csv`：每个USW3 Range或Measurement Error一行；错误行保留raw slot、状态和身份，TOF留空。
- `cycle_status.csv`：每个真实调度周期结束一行，保存全部mask、丢包/队列/CRC计数。
- `events.csv`：仅人工按钮/按键事件；`event_time_semantics=operator_confirmation_after_physical_action`，默认不确定性`UNKNOWN`。
- `config_snapshot.json`：每个独立session原子创建一次；未知物理参数写`UNKNOWN`，不写0冒充标定。
- 原`cycle_log.csv`、`position_log.csv`、`status_log.csv`和`waveform_index.csv`继续保留，USW3元数据不进入Health或定位计算。

## 溢出和重启

`cycle_id`是32位无符号数；在0.8 s周期下约109年回卷，配合不变的`boot_id`按模序比较。Node重启必须产生新`boot_id`并允许`cycle_id`从0重新开始。主机重连不能改变Node的boot身份，也不能清空同一session日志。
