# 04_data_and_schemas/01_schemas_and_protocols

协议、标定、历史原始/派生数据与合成输入，严格区分证据等级。原件按迁移时根SHA256清单核验；以下活动接口的后续变更不回写冻结包、固件或迁移快照。

## ACTIVE：events.csv v1（11列）

Python实现：`../../03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/event_csv.py`；两套活动Qt通过 `../../02_upper_host_pc/StandardEventLog.h` 写入同一标准。

```csv
event_id,session_id,round_id,event_type,target_bs_idx,target_bs_addr,start_ts_pc_us,end_ts_pc_us,confirm_source,time_uncert_ms,notes
1,exp2_p3_e2_20261210,R1,OCCLUSION,1,0x02,1733820120000000,1733820240000000,MANUAL_BTN,200.0,BS1挡板到位_距基站0.3m_其余链路净空
```

`05_events_v1/events.template.csv` 为表头模板，`events.example.csv` 保留上述用户示例原样。示例仅说明格式，不构成实测证据；session名称不用于推导或修正时间戳。`events.types.synthetic.csv` 与 `event_context.rounds.synthetic.json` 是配套的五类型、两轮合成示例，只可用于软件检验；后者的设备原点0、boot=1及站址不是实物配置。

| 字段 | 接口约定 |
| --- | --- |
| event_id | 正整数；在 `(session_id, round_id)` 内数值唯一；标准输入保留原始文本，不重编号 |
| session_id / round_id | 非空文本，不允许控制字符及首尾空白；标准输入不得从目录名猜测 |
| event_type | `OCCLUSION`、`STOP_TX`、`POWER_OFF`、`COMM_DROP`、`NODE_REBOOT`；继续支持历史 `BIAS`、`DROPOUT`，未知类型报错 |
| target_bs_idx | 一基编号：`1=BS1`，范围1–255；EXL1设备 `bs_idx` 是零基，不能直接复制 |
| target_bs_addr | 非零16位地址，`0x` 加2–4位十六进制字符；与索引关系必须显式提供，不能假设 `addr=idx+1` |
| start_ts_pc_us | PC UTC Unix epoch微秒，正整数；不使用浮点epoch、科学计数法或本地时区 |
| end_ts_pc_us | 同上，且不早于开始；允许空值，表示结束未确认；物理区间 `[start,end)`，不由退出时间补齐 |
| confirm_source | 非空来源声明；评价认可 `MANUAL_BTN`、`VIDEO_REVIEW`、`EXTERNAL_TRIGGER`，不自动证明物理真实性；`SYNTHETIC` 仅限明确标记确定性合成的回放 |
| time_uncert_ms | 有限非负毫秒，上限 `1e12`；标准输入必须显式填写，未知不能伪填0或照抄示例200 |
| notes | 自由文本；中文、逗号、引号、换行经标准CSV quoting保留 |

- 标准 `read_events`、`write_events` 和CLI `check` 要求表头顺序及列数完全一致。写入UTF-8、无BOM、LF行尾；读取兼容UTF-8 BOM与CRLF，使用Python `csv` strict方言；未引用字段内的裸引号按字面保留，写回时规范引用，未闭合引用拒绝。
- event_id及PC时间上限为 `2^63-1`。先做整数差再转相对秒，避免丢失微秒精度。
- 同session/round内索引与地址必须一一对应；上下文再次交叉核验。未知、冲突、倒置区间、损坏列宽均拒绝，不修复或删行。
- `read_events(path)` 返回字符串字典列表；`write_events(path, rows)` 校验全部行后独占创建，拒绝覆盖。数值字段可传整数/有限数值；空结束时间必须为 `""`。
- 任一确认来源未获认可，整份事件评价为NA，而非过滤该行后算分。GT和事件始终仅进入定位/Health回放完成后的评价。

### 本次修改前的真实接口核查

下表描述升级前状态，不把新增功能冒充既有能力。原读取实现为 `event_csv.py` / `evaluate.py`；写入实现为两套 `slot_system_ui/ExperimentLog.h`。历史 `watchdog_delivery_report.md` 第5节原先只描述旧五列相对秒输入。

| 目标11列 | 修改前读取端 | 修改前Qt写入端 |
| --- | --- | --- |
| event_id | 正整数，保留 | `E2E00001` 是操作点ID，不是区间ID |
| session_id | 同名非空字段 | 同名字段 |
| round_id | 校验并保留，未分轮汇总 | R1–R3 |
| event_type | 仅OCCLUSION/BIAS/DROPOUT | `event=BLOCK_ON/BLOCK_OFF`及生命周期点 |
| target_bs_idx | 一基1–255 | 缺失；只有 `target_anchor=BSn` |
| target_bs_addr | 十六进制，与context交叉校验 | 缺失 |
| start_ts_pc_us | PC Unix微秒 | 缺失；使用 `t_wall_iso` 和单调 `t_mono_ns` |
| end_ts_pc_us | 微秒或空 | 缺失；OFF是另一行 |
| confirm_source | 来源声明及可信来源检查 | 主线缺失；SiteB为确认布尔及语义列 |
| time_uncert_ms | 毫秒保留并加时钟误差，未剔除边界 | 主线缺失；SiteB `event_uncertainty_s` 为秒 |
| notes | 自由文本 | 缺失 |

修改前Python标准写入器和新模板已含11列；历史五列CSV不回写。PC参考网关仅输出控制台记录，没有标准events导出器。

### 显式 PC／设备时钟对齐与轮次范围

非空标准PC事件表必须同时提供 `--event-context`；`check` 只验证格式，输出 `clock_alignment=NOT_CHECKED`。上下文模板 `05_events_v1/event_context.template.json` 中的空值故意不能运行，须用独立测量证据填写。

| 上下文字段 | 要求 |
| --- | --- |
| session_id / round_id | 明确对应事件范围 |
| timestamp_origin_us / boot_id | 与回放metadata中的设备原点和boot完全一致；重启时钟不得拼接猜测 |
| timestamp_origin_pc_us | **设备原点时刻对应的PC Unix微秒**，不是第一事件时刻，也不默认是串口到达时间 |
| anchor_addresses | 全部配置站点到实物地址的JSON对象；无缺站、额外站或地址重复 |
| alignment_source | 非空独立校准来源/证据引用；声明不是软件完成物理校准 |
| alignment_uncert_ms | 独立对齐不确定度，非负毫秒，显式填写 |
| round_start_ts_pc_us / round_end_ts_pc_us | 可选但必须成对；真实轮次观测边界，正整数PC微秒、end>start；同session各轮不重叠 |

单轮可用一个对象，多轮用对象数组，必须列全已观测轮次（包括无事件轮），禁止重复scope；每个对象为上述必需8字段，或8字段加成对轮次边界。事件开始必须位于对应轮次 `[start,end)`，已确认事件结束不能越过轮次末端；未确认结束仍为空。不同session分开回放。

`relative_s=(timestamp_pc_us-timestamp_origin_pc_us)/1e6` 仅在最终评价中计算。这是定偏移模型，不估计漂移，不用事件/GT反推校准。地址一致性检查不认证实物地址或采集完整性。Qt `rounds.csv` 可提供真实轮次PC端点，需人工按scope填入已独立校准的context；它不能替代PC/设备时钟校准。

### 自动边界排除与分轮汇总

对已知不确定度，半宽 `u=(time_uncert_ms+alignment_uncert_ms)/1000` 秒。每个事件在开始和已知结束处建立闭窗口 `[端点-u,端点+u]`，同一站的窗口取并集；正半宽包含恰好落在边界上的样本，u=0不剔除任何样本。开放事件没有虚构的结束窗口。

- `event_metrics.csv` 保持全局summary加逐事件行，主结果使用自动排除；保留原11字段、相对秒、组合误差、窗口端点及排除计数。不是新的输入表。
- `event_sensitivity.csv` 并列输出 `nominal` 与 `boundary_excluded`，便于检查对窗口的敏感性；未知误差不冒充零，相关敏感性明确不可用。
- `event_round_metrics.csv` 按session/round汇总，并按轮次/event_type分别汇总。显式轮界使用完整调度的 `[start,end)` 切片，不跨轮寻找恢复；多轮缺少轮界时保留事件数/可判定事件延迟，但正常及异常暴露分母为NA，标记 `round_bounds_unavailable`。单轮无轮界只能明确以整个已观测会话为范围。
- 正常暴露判定始终考虑全部类型的事件，不能把其他故障类型算作正常。OCCLUSION/BIAS的异常测量准入与STOP_TX/POWER_OFF/COMM_DROP/NODE_REBOOT/DROPOUT的可用性故障分开；测量缺失本身不等于成功检测。
- 边界剔除只作用于评价观察，不修改调度、定位/Health输入或算法输出。恢复连续命中序列遇到被排除帧须中断，而非跳过该帧拼成连续成功。延迟仍以原名义事件端点为起点，不扣减u，不宣称为误差界。
- 正常暴露率仍以事件清单完整为前提；软件不能证明物理标注完整。

### 旧版简略输入兼容（仅回放评价入口）

`load_evaluation_events` / `run_session --events` / `replay --events` 接受旧五列 `anchor_id,event_type,start_s,end_s,independent_truth`。相对秒必须已经与回放设备时间原点同基；不自动猜测时基。`independent_truth=1` 保留为 `LEGACY_INDEPENDENT_TRUTH`，任何0关闭整份事件评价；缺少来源和独立性声明时报错。

无context时缺失scope标记 `LEGACY_UNSPECIFIED`，缺失event_id按行生成并在notes注明，地址留空并注明未交叉认证。未知不确定度保留未知，仅可做名义评价；不捏造轮次、地址或0ms。提供context后才允许填入显式scope/地址并进行PC转换；秒转微秒必须精确，拒绝小于微秒的精度截断。

支持的明确别名如下，多个名字映射到同一字段、重复列、混用相对秒与PC时间均拒绝：

| 兼容列 | 规范含义 |
| --- | --- |
| id / session / round / type（或event） | event_id / session_id / round_id / event_type |
| target_idx / anchor_idx | 一基target_bs_idx；**不接受模糊的bs_idx** |
| anchor_addr / bs_addr | target_bs_addr |
| target_anchor / target_bs | `anchor_id=BSn`，与显式idx再次核对 |
| start_us / start_pc_us；end_us / end_pc_us | start_ts_pc_us；end_ts_pc_us |
| start_ts_pc_ms / end_ts_pc_ms | 明确PC毫秒，整数乘1000转微秒 |
| source / uncertainty_ms / time_uncertainty_ms / note | confirm_source / time_uncert_ms / time_uncert_ms / notes |
| event_uncertainty_s | 明确秒乘1000转毫秒；与毫秒列并存时报错 |

旧类型允许大小写归一；保留bias/dropout语义，不把dropout擅自等同于某一种物理断链原因。标准 `check` 仍严格检查11列，不承担兼容加载。

### Qt原生导出与旧P03转换

两套Qt保留 `p03_events.csv`（主线8列、SiteB11列）和原 `event_log.csv`；E2按钮另外维护标准 `events.csv` 与轮次观测表 `rounds.csv`。事件类型从五种新标准类型中选择，ON后锁定，到OFF才解锁；按钮仅记录人工物理确认，不发送断电/停发命令。

启动E2前，工作目录的 `events_config.json` 必须显式提供 `anchor_addresses`、`time_uncert_ms`，可选notes；模板见 `05_events_v1/events_config.template.json`。地址必须一基标签、非零16位且互异，不默认照抄示例。无效配置拒绝E2启动，但不禁止普通P03采集。Qt时间由UTC毫秒整数乘1000，存储单位是微秒、实际分辨率仍是1ms。

ON创建开放区间、OFF更新原ID，快照原子写入；首次创建不覆盖已有文件。退出不会伪造OFF。`rounds.csv` 四列为 `session_id,round_id,start_ts_pc_us,end_ts_pc_us`，由实际轮次按钮记录，记录轮次结束不等于物理事件结束。

旧P03操作点可用 `events.py convert-p03` 显式转换，原 `event_log.csv` 不是该转换器输入。转换仅将BLOCK_ON/OFF解释为OCCLUSION；新类型应直接使用原生标准表，不从旧BLOCK名猜测。已知生命周期点被忽略；未知操作、孤立OFF、重复ON、跨轮未闭合、倒退时钟均报错。UTC ISO毫秒转整数微秒，wall与mono自首点的增量差须在1ms量化容差内；不修补调钟或长延迟。无OFF保留空end。

转换需显式站址与确认来源；旧不确定度未知时须传 `--time-uncert-ms`，已有值取ON/OFF/显式值最大值。区间ID按ON顺序生成，原始操作ID保留在notes。转换不等于完整E2验收；原检查器仍独立检查序列和测量。所有历史CSV、既有结果、原目录及冻结证据不改写。
