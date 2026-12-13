# USW2 测距优先波形传输说明

本文件记录 2026-10-21 的实现和验证边界。修改目标是把已有定位固件中的
测距和波形传输解耦；TOF、声速、标定、Anchor 映射、`valid_mask`、定位求解器
以及 200 ms 声学时隙均未改变。

## 实际参数与带宽预算

参数来自 `system_mobile_positioning` / `system_wave_capture` 源码、BSP 和已有
串口采集文件：

- AXI UARTLite 1：115200 baud、8N1，理论载荷上限 `115200/10 = 11520 B/s`；
  预算只使用 80%，即 `9216 B/s`。
- 4 个 Anchor，每个声学时隙 200 ms：总测量/波形产生率 5 帧/s，单 Anchor
  1.25 帧/s。
- 每帧 15625 点、156250 Hz。PL 原字为 32 位，其中 `[31:8]` 是有符号
  24 位 PCM。USW2 仅去掉冗余符号扩展字节，保存为 PCM24LE；不降位、
  不降采样、不裁窗、无缩放。
- 原始全量二进制样本需求为 `5*15625*3 = 234375 B/s`，是串口理论上限的
  20.35 倍、80%预算的 25.43 倍。旧 ASCII 实采文件约 19.6 MB/240 帧，
  平均约 81.6 kB/帧，连续 5 帧/s 约 408 kB/s。

USW2 每个满波形块 64 点：192 B 数据 + 56 B 头 + 4 B CRC = 252 B；末块
9 点为 87 B。一帧共 245 块、61575 B。默认每 12 个四站轮次选一帧，并按
slot 0/1/2/3 轮转，平均每 9.6 s 一帧、每个 Anchor 约 38.4 s 一帧：

| 项目 | 平均字节率 |
|---|---:|
| 波形（含全部分块开销） | 6414.1 B/s |
| USW2 测距（68 B × 5/s） | 340 B/s |
| 状态（80 B × 1/s） | 80 B/s |
| 合计 | 6834.1 B/s |

合计是理论串口的 59.3%、80%可用预算的 74.2%，在预算内余 2381.9 B/s。
波形入队另设 8000 B/s token 间隔；实际调度始终优先测距/状态及已有转发流。
如果 PL UART0 的其他转发流长期超过余量，设备会累计 `device_tx_drop` 或
`device_capture_drop`，正式实验前必须据实测计数再降低波形频率。

## USW2 帧

所有整数小端。帧为：`A5 5A | version=2 | type | flags | header_size=56 |
payload_len | 固定头其余字段 | payload | CRC32-IEEE`。CRC 覆盖头和 payload。
接收器按 magic、长度和 CRC 处理半包、粘包并在错误后重新同步。

固定头包含：

- `packet_seq`：同一 boot 的全部 USW2 包序号；
- `boot_id`、`measurement_id`；
- `device_tick_us`：BRAM 完成中断时设备时钟，不是已校准的首个声学样点时间；
- `node_addr`、`bs_addr`、`acoustic_slot`、`found_idx`、`valid_mask`；
- `chunk_index`、`chunk_count`、`sample_offset`、`sample_count`、`total_samples`；
- `device_capture_drop`、`device_tx_drop`。

类型 1 是 8 B 测距 payload（原 `RawTofPayload` 的 bs/tof/found_idx/mask，
浮点位不变）；类型 2 是 PCM24LE 波形块；类型 3 每秒上报 measurement 总数、
已捕获波形数、BRAM measurement overrun、快照环缓存丢弃和 TX 队列丢弃。

`measurement_id` 在 BRAM 完成中断中分配；测距包和延迟波形保留同一 ID、
同一 `device_tick_us`。`boot_id` 在首次入网后时间同步时由节点地址和同步设备
时间生成。当前硬件/源码没有非易失 boot counter，因此它是高概率会话标识，
不是断电重启后数学保证唯一的 ID；需要严格保证时应增加 NVM boot counter。

## 缓存和优先级

- 设备波形环缓存 2 帧，每帧以 `int32_t` 保存 15625 个已安全复制的 PCM，
  总样本存储 125000 B。缓存满时丢弃新快照并计数，绝不覆盖未发完帧。
- 原定位先读取 BRAM、计算 TOF并将测距 USW2 包放入高优先队列；波形从已复制
  PCM 发送，不会稍后读取已被下一次采集覆盖的 BRAM。
- 一个波形包最大 252 B，115200 8N1 最长占线约 21.9 ms。高优先包只等待
  当前小包边界，不等待整帧波形。
- 主机接收缓存上限 2 MiB，未完成波形重组上限 4 帧，磁盘写队列上限 8 帧。
  溢出、CRC、包缺口、设备 measurement/capture/TX 丢弃和不完整波形分别记录。
- PCM 后台原子保存到 session 下 `waveforms/*.pcm24le`；GUI/绘图没有接入
  PCM 高频刷新，因此不会在接收路径绘制每个波形块。

## 运行和边界

上位机：

```bash
cd host_app/slot_system_ui/build-wave-usw2
./slot_system_ui
```

上位机仍通过 `GatewayBridge` 的 TCP 输入接收。仓库没有直接 COM 接收程序；
USW2 必须由实际串口/TCP 转发设备原样送入该 TCP 流。现有网关是否透传 PL
UARTLite 1 的二进制流没有可用硬件在本机确认，正式实验前必须联调。

固件源位于 `system_mobile_positioning/vitis/Node`。必须用工程原 Vitis 2023.2
平台重新生成并烧写；本机没有 `arm-none-eabi-gcc`/Vitis，已有 build cache 仍
指向 Windows 的 `E:/Software/Xilinx/Vitis/2023.2`，不能在本机生成 ELF。

限频波形可用于共同波形可用时刻的离线三分支初步比较，但不能宣称全速在线
融合。三组必须使用同一测距、求解器、初始化并只在共同波形可用时刻评分；
完整运行窗口的定位有效率需单独报告。在线算法只能在波形真正到达后使用，
不能离线回填后称为实时性能。当前实现只采集和保存波形，未把人工 E2 event、
波形特征或波形可用性输入定位/Health。
