# 聊天工作交接：超声定位 P0-3 采集基础设施

交接日期：2026-10-15。工作目录：`D:\居人杰\system`。

## 1. 当前目标与用户约束

用户研究室内超声定位。当前最高优先级是完成 P0-3 Event-marked Directed
Occlusion Experiment 的原始数据与人工事件记录，不是移植或优化 Range Health。
机器人固定在 P3，不运动。每次 run 人工依次触发：

| 按键 | code | event_name | 操作 |
|---|---|---|---|
| s | 100 | RUN_START | 开始独立 run |
| l | 110 | LOS_START | 无遮挡约5分钟 |
| 1 | 201 | BS1_BLOCK_ON | 完全遮挡BS1约5分钟 |
| 2 | 202 | BS1_BLOCK_OFF | 恢复无遮挡约5分钟 |
| 3 | 211 | BS2_BLOCK_ON | 完全遮挡BS2约5分钟 |
| 4 | 212 | BS2_BLOCK_OFF | 恢复无遮挡约5分钟 |
| e | 900 | RUN_END | 结束run |

重要约束：

- 事件必须由人工输入，禁止根据 TOF/位置/Health 推断 Ground Truth。
- 事件标签不能输入 Health、solver 或改变算法决策。
- 不改变 TOF、LS、valid_mask、Anchor映射、发射接收时序。
- 当前找不到的 Health 字段留空，明确 NOT AVAILABLE；不要根据离线算法猜着实现。
- 使用实际单调时间戳，禁止用帧数乘名义周期推算持续时间。
- session/run 不得覆盖历史数据；优先最小侵入修改并复用现有功能。
- 用户要求遇到影响结论的缺口及时指出，不能声称已经实现严格同步。
- 代码手工编辑使用 apply_patch；保留用户已有修改，不做无关重构。

## 2. 工程结构及代码A/B的真实含义

```text
D:\居人杰\system
├─ host_app/
│  ├─ TimeSlotSystem/TIMESLOTSYSTEM/   C++网关，LoRa通信/调度/TCP监视
│  └─ slot_system_ui/                Qt/C++上位机，当前修改目标
├─ system_fixed_positioning/         Vivado + Vitis固定定位版本
├─ system_mobile_positioning/        Vivado + Vitis移动定位版本
├─ system_wave_capture/              Vivado + Vitis波形采集版本
│  ├─ vitis/Node/src/main.c、bram.c   采集到DDR后UART1批量输出
│  ├─ vivado/.../new/pdm_rx.v        PDM接收、滤波、写BRAM
│  ├─ vivado/.../new/pdm_tx.v        超声发射生成
│  ├─ tools/                        MATLAB离线CSV查看
│  └─ data/                         实验数据
├─ waveform_data_analysis.py
├─ waveform_today_ordered_analysis.py
├─ waveform_method_compare.py
└─ waveform_analysis_outputs/
```

代码A可对应Qt上位机的状态/位置/TOF接收；代码B实际上是Zynq波形采集导出固件，
没有找到独立实时波形绘图接收程序。MATLAB view_waveform_csv.m 是离线工具。
不能把Zynq固件与Qt main简单合成同一个进程。

源码阅读确认的链路：

- 网关 `host_app/TimeSlotSystem/TIMESLOTSYSTEM/src/main.cpp` 配置LoRa网络连接；
  GatewayServer提供TCP 9000监视接口。
- Qt `GatewayBridge.cpp` 使用QTcpSocket readyRead解析，发出
  rawTofReported、positionReported、rangingReported、logMessage等信号。
- 原 `MainWindow.cpp` 在信号槽中获取墙上时间并保存历史，点击后导出CSV。
- 定位固件 `bram.c` 读取PCM，调用calculate_distance，再交给us_locator及LS。
- 波形固件采满60个完整四基站周期（240帧）后停止采集、关闭中断，
  以PS UART1、115200 baud输出ASCII，结束后停在无限循环。
- 波形每帧15625点，156250Hz，100ms；声学时隙200ms，四基站周期800ms。
- 当前波形输出FRAME只有seq、bs、slot、samples，没有采样时间戳；
  内部周期编号没有导出，丢弃周期后导出seq仍连续，不能恢复真实间隔。
- 波形版BRAM读取从偏移0开始，定位版从4字节开始，尚未完成硬件地址核对。
- 115200串口不支持连续全量PCM：5帧/s×15625×3字节约234kB/s，
  而115200 8N1理论有效吞吐约11.5kB/s，ASCII更慢。

## 3. 本轮已经修改的文件

以下文件已实际保存，交接时再次确认存在：

| 文件（相对当前目录） | 修改 |
|---|---|
| host_app/slot_system_ui/ExperimentLog.h | 新增共享时间戳、CSV后台线程、EventLogger、CycleLogger和Qt观察接线 |
| host_app/slot_system_ui/MainWindow.h | 新增experimentBridge()观察入口，约第56行 |
| host_app/slot_system_ui/main.cpp | include日志头，并在MainWindow创建后实例化ExperimentLog，约第21行 |
| host_app/slot_system_ui/slot_system_ui.pro | HEADERS增加ExperimentLog.h |
| host_app/slot_system_ui/P03_ACQUISITION.md | schema、字段来源、运行步骤、同步及持久化限制 |
| host_app/slot_system_ui/check_p03_logs.py | 实验结束后的CSV结构与事件顺序检查 |
| host_app/slot_system_ui/test_p03_schema.py | 合成数据schema测试，打印两份CSV各5行示例 |

新增关键段使用 `// NEW` 标注。没有修改GatewayBridge.cpp、MainWindow.cpp或嵌入式算法文件。
工作区根目录没有Git仓库，因此无法靠根目录git diff恢复或证明基线。
其他文件可能有用户并行修改；下一位应重新读取，不可覆盖。

## 4. 当前日志实现

- 运行目录为 `当前工作目录/p03_logs/<session UUID>/`。
- 每次进程启动新session；按s创建run UUID；e结束，之后s可以再启动新run。
- event_id在session内递增；cycle_id在session内按收到的TOF报告递增。
- 所有时间使用同一host进程的steady_clock纳秒；wall为UTC ISO8601毫秒。
- QApplication事件过滤器处理按键；不处理自动重复、带修饰键、QLineEdit编辑时的按键。
- 它依赖Qt GUI事件循环，不是全局键盘钩子或独立键盘线程。
- EventLogger不接收算法输出；CycleLogger不接收event code/name，run ID仅控制记录。
- 后台CsvSink有事件优先队列，每行写后QFile.flush；正常销毁排空队列。
- 内存队列上限100000，写盘失败/溢出qFatal，非静默丢弃。

### event_log.csv（严格字段）

```csv
session_id,run_id,event_id,event_code,event_name,target_anchor,timestamp_monotonic_ns,timestamp_wall_iso8601,operator_note
```

operator_note当前为空；target_anchor来自人工键BS1/BS2，不由算法推断。

### cycle_log.csv（要求字段 + 原始透传字段）

```csv
session_id,run_id,cycle_id,timestamp_monotonic_ns,timestamp_wall_iso8601,anchor_logical_id,anchor_physical_id,raw_valid,fresh,timeout,stale,tof_ms,range_m,sound_speed_m_s,mad_ms,jump_rate,innovation_m,risk_mad,risk_jump,risk_innovation,health_range,health_state,reason_bit,reject_mask,fusion_weight,used_anchor_mask,solver_used,position_x_m,position_y_m,node_addr,reported_valid_mask,timestamp_source
```

真实字段来源：

- anchor_logical_id = 原信号found_idx，0-based服务组索引；255留空。
- anchor_physical_id = bs_addr，十进制输出，不更改映射。
- node_addr = 原上报node_addr。
- tof_ms = 原上报float，9位有效数字保存。
- raw_valid = 1仅表示协议解析成功并发出报告，不能理解为solver采纳。
- reported_valid_mask = 原valid_mask，独立保存，不替代其他语义。
- timestamp_source = host_callback。
- cycle_id仅是接收报告编号，不是设备端共同周期号。

NOT AVAILABLE / 留空：fresh、timeout、stale、range_m、mad_ms、jump_rate、
innovation_m、risk_mad、risk_jump、risk_innovation、health_range、health_state、
reason_bit、reject_mask、fusion_weight、used_anchor_mask、solver_used、同周期position。
当前声速在独立异步消息中可获取，但不能证明用于该次TOF，所以cycle内声速留空。

### position_log.csv与status_log.csv

位置上报单独保存时间、node、x/y/z；不把上次位置伪装成本周期solver结果。
status_log保存原logMessage文本和声速下发（BsSpeedEntry.bs_addr/speed），
它不是不存在的Health状态机日志。

### waveform_index.csv

```csv
session_id,run_id,waveform_frame_id,anchor_id,timestamp_monotonic_ns,timestamp_wall_iso8601,sample_rate_hz,sample_count,waveform_file,valid
```

当前只有表头。没有上位机PCM输入，也没有原始采样时间，不能填入上传时间冒充采样时刻。
**本轮未完成waveform与cycle的实际同步。**

## 5. 已执行验证与未验证内容

已经执行：

- check_p03_logs.py Python语法检查通过。
- test_p03_schema.py通过：7条合成事件、5条合成TOF行、CSV宽度、ID、
  时间单调性、run边界、事件顺序；注入损坏CSV行后正确拒绝。
- 示例明确SYNTHETIC / TEST_ONLY；不是实验数据，不是C++日志器运行结果。
- 核实main.cpp / .pro / MainWindow.h接线已存在。

未完成：

- Qt C++编译及链接。
- C++日志器实际键盘、落盘、退出flush和压力测试。
- 同一网关输入下修改前/后TOF float bits、position、valid_mask、Anchor ID回放比较。
- 硬件时延和采样时间映射验证。
- waveform接收、保存和实际索引。
- 完整Health日志（实时工程接口不存在）。

因此不能说“能编译”“结果完全一致”“已严格同步”或“可直接正式实验”。

## 6. 当前阻塞：Qt工具链路径

Qt源码已在当前目录，不需要用户重新提供上位机源码。
旧Makefile指向 `E:\Software\QT\6.10.2\mingw_64\bin\qmake.exe`。
当前可见C/D盘，没有E盘。用户明确说Qt路径移动过。

已搜索C/D盘qmake.exe、qmake6.exe、qtpaths6.exe，没有找到；
只发现STM32CUBE和腾讯会议自己的Qt6Core.dll，不能用来编译。
已向用户询问**移动后的Qt安装目录**，等待回复。
不要重复要求用户提供现有源码，也不要擅自下载安装Qt。

## 7. 下一步建议执行顺序

1. 获取新Qt路径，找到匹配的qmake和MinGW；在新的构建目录运行qmake，
   避免直接编辑旧生成Makefile或污染旧构建产物。
2. 编译当前工程，修复新增日志模块的编译问题，保持算法和协议不变。
3. 审阅ExperimentLog.h的线程退出、文件错误、schema和键盘焦点行为，
   测试正常退出及无RUN_END情况。
4. 创建可复现网关输入fixture，比较新增观察器接入前/后的原始信号输出。
   没有基线就明确记录验证范围，不要声称已经比较。
5. 用人工按键烟雾测试生成真实logger输出，再执行完整性检查。
6. 决定是否扩展设备端采样事件ID/时间戳和PCM接收；这是当前尚未完成的范围，
   必须先明确采样起点、设备时钟与host时钟映射，不能只加host接收时间。

Python运行时：

```powershell
& 'C:\Users\15321\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' host_app/slot_system_ui/test_p03_schema.py
& 'C:\Users\15321\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' host_app/slot_system_ui/check_p03_logs.py '<session目录>'
```

## 8. 必须保留的风险说明

- monotonic采集点是GUI回调/按键派发，不是网卡到达、设备采样或物理遮挡发生时刻。
- GUI阻塞会推迟按键及数据时间戳；人工反应时间和通信延迟不能由日志自动消除。
- 异步事件优先写入并flush，存在按键入队到写盘间隔，异常退出可能丢队列事件；
  QFile.flush也不保证掉电持久性。严格事件确认落盘尚未实现。
- 每行flush提高写盘频率，尚需实际负载测试；不承诺日志对时序零影响。
- cycle_log只能覆盖收到的报告，无法恢复缺失量测和设备侧丢周期。
- steady_clock跨进程/主机/重启不能不加验证直接比较。
- 最近时间匹配必须带session/run/node及容差，并报告匹配时差；不能当成同周期证明。
- 启动schema信息部分是设计声明，不能替代运行后的实际完整性检查。
- event顺序在事后validator中检查；当前按键接口不强制全部阶段依次执行。
- 检查脚本通过只证明结构，不证明采集完整、物理同步或算法一致。

## 9. 之前波形分析背景（非当前实现目标）

实验数据来自2026-10-12及2026-10-13。后者遮挡BS1保留59完整周期，
遮挡BS2保留60完整周期；不完整周期已在离线分析中剔除。
现有算法是包络检测而不是匹配滤波。原calculate_distance输出ms，
额外加 `(50/fs + 330us)`，fs=156250Hz时合计0.650ms。
之前波形比较把部分原始采样时刻直接和补偿后TOF比较，存在口径错误；
例如无遮挡BS1输出8.0548ms对应原始时刻7.4048ms。
遮挡BS1自适应包络原始约7.4176ms；仅支持弱首达候选仍可能存在，
不能把它直接确认为已恢复真实TOF。

已有method_compare.py经验模板选取及时间标记也需要重新审查，
不能沿用未统一时间口径的宽窗相关比较结论作为最终算法验证。
用户曾要求设计门控首达检测器，但未授权在本次P0-3中迭代定位算法。
麦克风原理图型号IM72D128V01XTMA1，数字PDM直连Zynq；SELECT接地。
micro_ctl作用没有原理图依据，不得猜作增益控制。

## 10. 给接手者的简短任务

先读本文件和 `host_app/slot_system_ui/P03_ACQUISITION.md`，再读日志模块。
当前优先工作是找到Qt移动后的工具链、完成编译及同输入回放验收。
保留现有算法，补齐可靠采集验证；不要将尚未完成的waveform同步或Health状态
描述为已实现。用户偏好直接推进有依据的工作，遇到关键缺口明确说明。
