# 本次聊天工作总结

整理日期：2026-12-10  
当前活动工作区：[jrj_organized](file:///home/xyhi/jrj_organized)  
范围：代码审计、实验①采集与失败传播改造、纯 Python 分层健康定位、恢复死锁诊断、工作区镜像整理，以及 events.csv 读写和评价接口统一。

> 本文汇总聊天中已经完成的工作与已有验证证据，不代表本次重新执行全部测试。历史交付主要形成于2026-12-07至2026-12-09，证据目录保留原日期。软件通过、历史回放结果与真实硬件验收严格区分。

## 1. 总体结论

- 已完成实验①的 PS/PC 采集改造及独立 PL 失败传播补丁，保留分阶段补丁、原件备份和软件回归记录。
- 已建立独立的纯 Python 分层 Range-only Health 框架，支持五种对照方法；完成 H2 恢复死锁诊断与通用参考重建机制。
- 已通过复制建立六模块镜像工作区，原目录保留；后续事件接口修改仅发生在整理后的活动代码中。
- 已统一标准11列 events.csv，实现两套 Qt 原生导出、Python 严格读写、旧格式兼容、五类物理事件、边界敏感性分析和分轮统计。
- 最终事件接口升级验证为 **Gen4 655/655、整理工具26/26通过**，另完成两套 Qt 构建、真实控件自动化及 Qt→Python 联调。
- **未完成 Vivado/Vitis 目标构建、bit/XSA/ELF更新、烧录、真实串口采集或板级验收。** 历史与合成数据不能替代独立新实验。

## 2. 工作阶段与交付状态

| 阶段 | 工作内容 | 结果与边界 |
| --- | --- | --- |
| 代码理解与审计 | 阅读原代码包，核查声学测量、定位、Health、通信与日志链路 | 后续修改以真实源码、协议与调用路径为依据，不把离线研究能力当成固件已有能力 |
| 实验① Stage A | 测量身份、严格槽位映射、一次性ToF消费、原子窗口快照、EXL1日志和PC采集器 | 已修改并形成35文件补丁；软件回归通过，未目标构建或部署 |
| 实验① Stage B | PL数值失败锁存、收敛/有效状态、PS失败传播 | 独立4文件补丁；RTL仿真通过，未综合或烧录 |
| 构建与板测预检 | 核验工具链、目标板、工程引用和部署前提 | 构建机及板卡不可用，明确阻断，没有伪造产物或验收结果 |
| Gen4初版 | 五方法统一回放、身份/新鲜度、分层健康、隔离恢复、独立评价 | 初版89项测试通过；发现历史H2可用性严重不足 |
| H2结构补全 | 先诊断，再增加通用参考重建及Stage A单命令入口 | 176项测试通过；冻结参数未改，历史可用性恢复不等于精度全面改善 |
| 工作区迁移 | 先审计映射，获授权后复制执行；保留固件层级和冻结字节 | 50,224项源映射核验；176项Gen4及26项整理测试通过 |
| events第一轮统一 | 标准11列、显式时钟上下文、旧P03转换、模板与文档 | 470项Gen4及26项整理测试通过 |
| events第二轮升级 | 五类事件、Qt原生标准输出、兼容别名、边界排除和分轮汇总 | 最终655项Gen4及26项整理测试通过，并完成跨语言联调 |

各阶段测试数量是当时的完整套件快照，**不能相加称为互不重复的测试总数**。

## 3. 实验①：采集身份、快照与PL失败传播

依据：[实验①交付记录](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_delivery.txt)。

### 3.1 Stage A：PS与PC采集

完成的关键修改：

1. **唯一身份与启动握手**：采用PC持久递增计数分配非零boot_id；测量以boot_id/meas_id关联。握手前boot=0记录不事后追认为有效身份，不猜测或写入Flash区域。
2. **严格槽位映射**：无匹配、非法槽位、重复槽位均显式失败，不再回退到首个基站。
3. **最新ToF一次性消费**：按单调200ms节奏尝试上传，保存原始身份与地址；reported表示发送尝试，不表示无线ACK，也不是逐测量无损上传队列。
4. **原子窗口快照**：在保留IRQ状态的临界区复制完整30帧窗口及测量身份；AXI写入、有效计数和USED_REF均来自同一副本，避免实时环形窗口被覆盖后产生来源错配。
5. **独立EXL1采集通道**：使用PS UART1，不向原LoRa UART0插入新帧；头部、类型、长度、序号、boot与CRC显式编码，stdout文本也封装为记录。
6. **可审计解码与采集**：原始字节优先保存，输出测量、求解、引用和位置表；检查CRC、序号、身份、引用闭合与传输损失，不把解码成功等同于定位精度合格。
7. **非阻塞日志**：64KiB队列整帧丢新，保留dropcount/highwater等诊断；不以缓冲容量掩盖持续超带宽。

保留30帧定位窗口、固定声学缩放s_US=100、原布尔准入及通信帧布局；此阶段没有把Health软降权或隔离状态机接入固件。另明确修复STOP在Q12中量化为0的问题，改为原始整数1，并加入100ms最小求解尝试间隔；这些是已披露的行为变化，不能概括为所有数值行为完全不变。

### 3.2 Stage B：PL状态可信性

- 锁存本轮任意solver失败，后续迭代成功不能抹除失败历史。
- 区分DONE、收敛和est_valid：完成计算不等于有效定位，跑满迭代不视为提前收敛。
- 状态寄存器保留既有地址，并提供版本、实际迭代数、数值失败与有效性信息。
- PS对超时、数值失败、不收敛、旧版状态ABI分别记录原因，不复用旧坐标冒充新成功结果。
- PS阶段与PL阶段补丁独立，未重新综合时旧PL只能得到显式UNSUPPORTED及无效位置，不能据此宣称已经板测可运行。

补丁与记录：

- [Stage A补丁](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_stage_A_ps.patch)：35个文件。
- [Stage B补丁](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_stage_B_pl.patch)：4个文件。
- [Stage A清单](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_stage_A_manifest.json)与[Stage B清单](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_stage_B_manifest.json)：逐文件摘要。
- [修改前备份](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_before)：用于补丁应用与逐字节复核。

当时源目录不是Git仓库，交付的是补丁与摘要，不是Git提交；现有源码已含这些修改，不应重复应用补丁。

### 3.3 已完成验证与构建阻断

| 验证 | 结果 |
| --- | --- |
| 日志与PC采集回归 | 46项通过 |
| PS生产代码场景 | 11场景分别在O0和O2+UBSan运行，共22项通过 |
| RTL状态仿真 | 9项通过 |
| 使用实际BSP头的主机语法检查 | 26个Node C文件退出0；有警告，不等于ARM编译或链接 |
| 补丁应用核验 | A、B及顺序A+B均在临时原始副本实际应用并核对 |

[构建预检记录](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_build_preflight_2026-12-08.json)明确记录工具链、构建机和目标板不可用。历史时序报告不适用于新Stage B，不能拿来宣称新实现时序通过；用户选择的实时负载策略是“先测基线，不判通过”，相应板测尚未执行。

## 4. 纯Python分层健康定位与恢复机制

依据：[Gen4初版交付报告](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/delivery_report.md)和[H2诊断与重建报告](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/watchdog_delivery_report.md)。

### 4.1 五方法统一框架

| 方法 | 作用 |
| --- | --- |
| B0 | 固定测量方差基线 |
| B1a | 标准Huber IRLS，无时序健康记忆 |
| B1b | 卡方FDE及迟滞接纳，无软健康/CUSUM/隔离几何保护 |
| H1 | 仅软健康权重，不硬隔离 |
| H2 | 完整分层健康、几何保护、隔离和恢复 |

五方法共用输入与求解框架、各自保持独立状态。实现了测量身份去重、采集/到达时间分离、新鲜度约束、有符号新息、双侧CUSUM、留一法恢复验证、PROBATION权重爬坡，以及VALID_ABS/PREDICTED_ONLY/INVALID输出区分。

GT坐标和物理事件只进入回放结束后的评价器，不参与初始化、健康计算、参数拟合、隔离恢复或输入筛选。历史dxy_m已经是水平距离，不重复投影；缺少真实速度时不编造运动补偿。

### 4.2 先诊断H2低可用性，再补全结构

初版历史回放覆盖1,505次主机重建候选调度，H2只有266次VALID_ABS，有效率17.6744%。诊断表明既存在候选几何不足，也存在恢复所需健康参考不足的持续失败；不能把所有问题归因于硬隔离，更不能用较低的有效子集误差掩盖大量预测输出。

通用参考重建机制仅对H2启用：

- 连续10次预测输出后才考虑重建；使用有效、新鲜、未重复消费的测量身份。
- 至少三站构造并检查多个候选模式；不一致、弱几何或竞争模式无法排除时拒绝重建。
- 成功时重置当前参考与大协方差，并重置一致内点健康历史。
- 重建当帧仍为PREDICTED_ONLY，不将初始化因子重复计入信息更新；下一次有效定位必须使用新身份因子。
- 冻结YAML阈值没有为1,505帧历史结果重新调节。

固定参数历史复核结果：

| H2指标 | 原结果 | 参考重建后 |
| --- | ---: | ---: |
| 有效绝对定位数 | 266 | 1,278 |
| 有效率，分母1,505 | 17.6744% | 84.9169% |
| 参考重建次数 | 不适用 | 6 |
| 各自有效且有GT子集RMSE，m | 0.077863 | 0.096198 |
| 各自有效且有GT子集P95，m | 0.134298 | 0.228974 |

原有效尝试未丢失，共有有效样本的位置、协方差和误差保持一致；B0/B1a/B1b/H1原有逐帧结果保持一致。这里证明的是这份已观察日志上的可用性恢复，**不是同样本精度改善，也不是独立盲测结论**。新增困难样本使条件误差增大，必须同时报告。

历史日志没有独立物理事件真值，物理检测/恢复延迟和未恢复事件数仍为NA，不使用算法状态、缺测或旧阶段标签反造events。

### 4.3 Stage A单命令回放

新增统一入口支持：

- 优先从raw.bin重解码，不信任旁边可编辑CSV来替代原始证据。
- CSV-only会话明确标记为未验证输入；解码退出0不等于整段采集验收通过。
- 保留所有SOLVE调度作为分母，包括空输入和失败调度。
- 因果缓存异步测量，在满足释放条件时一次性提供批次；不在EOF追溯补齐或重复使用因子。
- 不拼接没有独立对齐的跨boot重启时钟。
- 输出新目录，拒绝覆盖历史结果或向采集目录内写结果。

## 5. 镜像工作区整理与保护

依据：[工作区总索引](file:///home/xyhi/jrj_organized/00_README_WORKSPACE_MAP.md)、[迁移状态](file:///home/xyhi/jrj_organized/MIGRATION_STATE.json)及[第二阶段完成报告](file:///home/xyhi/jrj_organized/06_archive_and_patches/08_migration_verification/phase2_completion.md)。

### 5.1 六模块结构

| 模块 | 内容 |
| --- | --- |
| [01_lower_firmware_ps_pl](file:///home/xyhi/jrj_organized/01_lower_firmware_ps_pl) | 完整PS/PL与相关固件工程，保持内部目录层级 |
| [02_upper_host_pc](file:///home/xyhi/jrj_organized/02_upper_host_pc) | 两套Qt、PC网关与采集导航 |
| [03_algo_python](file:///home/xyhi/jrj_organized/03_algo_python) | 四代Python代码和整理工具，区分旧版与活动实现 |
| [04_data_and_schemas](file:///home/xyhi/jrj_organized/04_data_and_schemas) | 协议、Schema、历史数据、标定及合成fixture |
| [05_results_and_figures](file:///home/xyhi/jrj_organized/05_results_and_figures) | 分代历史结果与后续独立验证证据 |
| [06_archive_and_patches](file:///home/xyhi/jrj_organized/06_archive_and_patches) | 冻结快照、补丁、交付报告、迁移审计及适配前原件 |

### 5.2 迁移核验

- 先完成审计与映射，在用户明确授权第二阶段后才复制执行。
- 共核查50,224项：43,333普通文件、6,879目录、12符号链接；文件按原字节摘要、链接按链接文本、目录按存在与类型核验。
- 仅适配9个获准的Gen3/Gen4 Python路径引用；修改前原字节另行冻结保存，活动文件记录真实新摘要。
- 完整固件工程内的Vivado、BD、CMake相对层级保持不变；没有机械重命名内部路径。
- 原始归档、Stage A/B补丁、历史数据、Gen1/Gen2与冻结YAML未在迁移时改写。
- 测试时隐藏旧源目录，在只读隔离环境验证新布局不依赖旧路径；当时176项Gen4和26项整理测试通过。

**保护时间边界：**早期实验①按授权修改过原固件源码，早期Gen4也在原开发树中建立；“原目录零改动”是后续镜像迁移及事件接口工作的保护基线，不能误写为整个聊天从未修改过原目录。

历史根清单是迁移完成时的快照。后续活动接口升级分别有独立变更清单和摘要，未回写旧清单掩盖变化；本文同样是新增汇总文件，不在先前清单或测试证据的覆盖范围内。

## 6. events.csv读写规范统一

完整规范与修改前逐列核查见[Schema说明](file:///home/xyhi/jrj_organized/04_data_and_schemas/01_schemas_and_protocols/README.md)。

### 6.1 标准11列

```csv
event_id,session_id,round_id,event_type,target_bs_idx,target_bs_addr,start_ts_pc_us,end_ts_pc_us,confirm_source,time_uncert_ms,notes
1,exp2_p3_e2_20261210,R1,OCCLUSION,1,0x02,1733820120000000,1733820240000000,MANUAL_BTN,200.0,BS1挡板到位_距基站0.3m_其余链路净空
```

此为用户提供的格式示例，不是实测证据；会话名称不用于推导或纠正时间戳，示例地址与200ms也不是实物默认配置。

下表的“升级前”指第二轮扩展开始时：第一轮已建立Python标准11列接口，但Qt尚未原生导出同样的事件区间。

| 目标字段 | 第二轮升级前读取端 | 第二轮升级前Qt写入端 | 最终约定 |
| --- | --- | --- | --- |
| event_id | 已读正整数 | E2E操作点ID，不是区间ID | 正整数；ON/OFF共享同一区间ID |
| session_id | 已校验非空 | 同名字段 | 显式会话，不从路径猜测 |
| round_id | 已保留，未分轮评价 | R1–R3 | 分轮、分类型汇总，保留声明的无事件轮 |
| event_type | OCCLUSION/BIAS/DROPOUT | BLOCK_ON/BLOCK_OFF等操作点 | 五类原生物理事件，保留两类历史类型 |
| target_bs_idx | 一基编号 | 缺失，仅target_anchor | 一基1–255；不可直接复制EXL1零基bs_idx |
| target_bs_addr | 已校验并与context核对 | 缺失 | 显式16位非零地址，与idx交叉校验 |
| start_ts_pc_us | PC Unix微秒 | ISO墙钟与单调纳秒 | 正整数PC UTC Unix微秒 |
| end_ts_pc_us | 微秒或空 | OFF另起一行 | 同一区间的终点，未确认时为空 |
| confirm_source | 已有来源检查 | 主线缺失；SiteB语义列不同 | MANUAL_BTN等明确来源声明 |
| time_uncert_ms | 已保留，尚未边界剔除 | 主线缺失；SiteB为秒 | 显式毫秒，与对时误差合成评价窗口 |
| notes | 已支持文本 | 缺失 | 支持中文、逗号、引号和换行 |

PC参考网关没有标准events导出器，不把控制台记录冒充标准写入端。

### 6.2 Python读取与评价

主要活动文件：[event_csv.py](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/event_csv.py)、[evaluate.py](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/evaluate.py)、[run_session.py](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/run_session.py)。

- 严格读写器要求精确11列及顺序，验证类型、范围、重复ID、地址关系、时间先后和有限不确定度；写入前全量校验，拒绝覆盖。
- 原生事件类型为OCCLUSION、STOP_TX、POWER_OFF、COMM_DROP、NODE_REBOOT，继续支持BIAS/DROPOUT。标准源CSV保留大写，派生评价表沿用内部小写枚举。
- 兼容层接受旧五列和明确别名，并按列名显式换算秒、毫秒、微秒；重复别名、单位冲突、相对/绝对时间混用均拒绝。
- 不把EXL1的bs_idx作为一基编号别名。旧数据缺失scope、地址或不确定度时如实标记，不伪造认证、轮次或0ms。
- PC时间与设备时间通过独立context显式对齐，核验boot、设备原点、session/round、全站地址和对齐来源；不从GT、第一事件或目录名称反推时钟。
- 开放事件保留空终点，退出或停止采集不会被推断为物理恢复。

### 6.3 边界敏感性与分轮评价

已知误差时，窗口半宽为：

```text
u_seconds = (time_uncert_ms + alignment_uncert_ms) / 1000
```

- 起点和已确认终点分别建立闭窗口，同一基站取并集，重叠不重复计数。
- 正窗口包含恰好位于边界的样本；零窗口不剔除，未知不确定度不当作零。
- 只过滤评价观察，不更改任何定位/Health输入、调度或算法输出。
- 恢复连续命中遇到剔除帧必须中断，不能跳过边界拼接成功；延迟仍从名义端点起算。
- 分轮暴露采用真实观测边界，不用首末事件猜轮次。声明的无事件轮也参与汇总。
- 多轮缺少边界时，相关暴露分母为NA；缺测本身不算故障检测成功，其他故障类型不被算作正常段。

新增派生输出：event_sensitivity.csv保存名义/排除对照，event_round_metrics.csv保存分轮及分类型汇总；event_metrics.csv保留全局和逐事件评价。

### 6.4 两套Qt原生写入

共享实现：[StandardEventLog.h](file:///home/xyhi/jrj_organized/02_upper_host_pc/StandardEventLog.h)；控件与写入回归：[StandardEventsRuntimeTests.h](file:///home/xyhi/jrj_organized/02_upper_host_pc/StandardEventsRuntimeTests.h)。

- 主线与SiteB两套Qt均增加五类型选择；ON后锁定类型，OFF后解锁。
- 按钮只确认人工已执行的物理动作，**不会发送断电、停发或重启命令**。
- 保留旧P03操作日志，另外原生维护标准events.csv与真实rounds.csv。
- ON建立开放区间，OFF更新同一数字ID；MANUAL_BTN作为来源，旧操作ID和确认语义保存在notes。
- 首次写入拒绝覆盖，后续采用原子快照；检测到墙钟倒退拒绝写入，不补造时间。
- 实际时钟分辨率仍为1ms，虽然字段按整数微秒保存。
- 启动E2需要显式地址和不确定度配置，缺失/非法配置阻止E2，但不阻止普通P03采集。
- 退出只结束轮次观测，不虚构物理OFF；同毫秒操作不人为增加持续时间。

示例文件：[Qt配置模板](file:///home/xyhi/jrj_organized/04_data_and_schemas/01_schemas_and_protocols/05_events_v1/events_config.template.json)、[五类型合成事件](file:///home/xyhi/jrj_organized/04_data_and_schemas/01_schemas_and_protocols/05_events_v1/events.types.synthetic.csv)、[两轮合成上下文](file:///home/xyhi/jrj_organized/04_data_and_schemas/01_schemas_and_protocols/05_events_v1/event_context.rounds.synthetic.json)。模板中的待填值与合成配置不能直接作为实物校准。

旧P03转换器仍只将BLOCK_ON/OFF解释为OCCLUSION，不从旧操作名猜测五类新故障；无OFF不补结束时间。

## 7. 回归结果与证据索引

### 7.1 最新完整验证

依据：[最终验证摘要](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/validation_summary.json)。

| 项目 | 已记录结果 |
| --- | --- |
| Gen4全量pytest | 655通过，0失败、0错误、0跳过 |
| 工作区整理工具pytest | 26通过，0失败、0错误、0跳过 |
| Qt构建 | 两套应用及两套runtime，共4个构建目标 |
| 旧Qt运行模式 | 12种；包括预期拒绝/不完整路径，并非全部判定数据合格 |
| 实际Qt控件自动化 | 2套，offscreen平台 |
| 原生标准事件表严格Python读取 | 14份通过 |
| 原生Qt→Python评价联调 | 6个会话完成 |
| 原目录保护检查 | 50,224项，changed为空 |
| 原第一阶段审计保护 | 14件，changed为空 |
| 最新接口阶段变更范围 | 23个既有活动文件修改、7个新增活动文件、0删除；不含本文及独立验证产物 |
| 最终证据包 | 768个文件纳入产物摘要 |

兼容与敏感性回归主要见[test_event_compatibility.py](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_event_compatibility.py)和[test_event_sensitivity.py](file:///home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_event_sensitivity.py)。覆盖五类型、别名、单位冲突、地址冲突、时钟上下文、边界端点、重叠窗口、未知误差、无事件轮、缺失诊断、删失与恢复连续性。

CLI无泄漏回归比较了标准事件、旧版事件及无事件运行的定位帧、健康诊断、评分帧与定位指标，相关输出逐字节一致，算法input_hash一致。

### 7.2 主要证据

| 内容 | 位置 |
| --- | --- |
| 最新655项测试日志 | [gen4-final.log](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/gen4-final.log) |
| 最新测试结构化记录 | [gen4-final.junit.xml](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/gen4-final.junit.xml) |
| 当前阶段工作区完整性 | [workspace_integrity.json](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/workspace_integrity.json) |
| Qt/Python桥接结果 | [qt_python_bridge.json](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/qt_python_bridge.json) |
| 最新接口变更补丁 | [events_rounds.patch](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/events_rounds.patch) |
| 最终证据包文件摘要 | [artifact_sha256.json](file:///home/xyhi/jrj_organized/05_results_and_figures/04_events_rounds_validation_20261209/artifact_sha256.json) |
| 第一轮接口470项验证 | [第一轮验证摘要](file:///home/xyhi/jrj_organized/05_results_and_figures/03_events_interface_validation_20261209/validation_summary.json) |

最终校验记录中的冻结配置SHA256：

```text
017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe
```

保留未改写的迁移根清单SHA256：

```text
c6818f28723d5dc7704e7049b984d795d912e8aa6785afd73bfff10b3b9d6559
```

## 8. 仍需注意的限制与未完成事项

1. **硬件构建与部署未执行**：仍需实际Vivado综合/实现与时序报告、XSA导出、Vitis平台更新、ARM ELF编译链接、版本核验及受控部署。
2. **真实板级场景未执行**：日志ON/OFF负载、单站停发恢复、受控重启、PL失败路径和短日志真实回放仍需实机证据；没有真实串口或Flash操作。
3. **软件UI验证不等于人工操作验收**：已完成Qt offscreen控件测试，但没有人工桌面或物理设备验收。
4. **独立标注和时钟对齐尚需实际提供**：物理站址、PC/设备时钟映射、GT、事件来源与误差范围必须独立测量；当前对齐模型为定偏移，不估计时钟漂移。
5. **NODE_REBOOT事件不授权跨时钟拼接**：记录了重启类型，不代表可以把设备重启前后不连续时间直接合并回放。
6. **SiteB既有wave检查器问题保留**：cycle_id=7与旧“会话序号连续”检查不兼容，修改前后均出现；未放宽检查，已验证非时钟CSV字段与PCM字节和基线一致。
7. **带宽与实时性仍需板测**：115200/8N1的容量有限，满窗引用日志可能远超吞吐；缓存不能保证长期无损，日志也可能影响IRQ和主循环时延。
8. **历史结构风险未隐藏**：保留大小写敏感目录冲突、旧Windows绝对路径和旧环境符号链接；镜像整理不等于旧环境自动可移植。
9. **历史算法结果不是独立实验结论**：不可继续针对已观察历史数据调冻结阈值，再将改善称为独立验证；无事件真值的指标保持NA。
10. **不覆写历史证据**：后续运行应使用新采集、新结果目录和独立摘要，不更新旧报告来掩盖已有数值或失败。

## 9. 建议下一步顺序

1. 在明确授权的构建机上完成Stage A独立构建，再进行Stage B综合和部署验证，保留真实产物摘要。
2. 核实UART电平、接线、站址/槽位/几何及持续保存的boot计数器，不将模板值当成现场配置。
3. 使用Qt原生事件记录和真实轮次边界，独立完成PC/设备对时，并采集新Stage A原始日志与GT。
4. 在新输出目录回放，以全部实际观察到的SOLVE作为分母，同时报告有效率、尾部误差、恢复删失、边界敏感性和分轮结果。
5. 完成独立数据与板级验收后，再讨论参数或算法调整，不用本次软件通过替代实验验收。

---

本次文档整理只新增本文件；未修改业务代码、固件、冻结配置或先前验证证据，也未重新运行上述历史测试。
