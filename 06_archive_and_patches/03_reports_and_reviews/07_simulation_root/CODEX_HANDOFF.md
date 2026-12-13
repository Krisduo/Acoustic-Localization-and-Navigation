# Codex 项目交接文档

更新日期：2026-09-09（Asia/Shanghai）  
项目根目录：`/home/xyhi/jrj/GCC-PHAT_SRP-PHAT_simulation`

> 本文是后续 Codex 的工程执行入口，不是聊天流水账。结论按证据强度标记为：
> **已验证**（代码、结果表或清单可直接复核）、**有记录**（项目文档声称已执行，但缺少完整终端日志）、
> **待验证**（尚不能由现有产物确认）。当前目录的 `.git/` 为空，`git status` 和 `git log`
> 均不可用，因此本文不能可靠恢复提交历史或区分已提交/未提交修改；“当前代码状态”以现存文件、
> 修改时间、manifest、报告和测试源码为准。

## 1. 项目目标

本项目最终要解决的是四基站超声/声学定位系统从算法仿真到真实部署的可信验证问题：

1. 在波形级仿真中验证 GCC-PHAT、SRP-PHAT、TOF、DOA 与 EKF 链路；
2. 在轻量动态仿真中量化速度、轮询、延迟、NLOS 和 dropout 对 LS/EKF 的影响；
3. 用真实静态日志建立无真值泄漏、可审计、可重复的 range-level replay，识别瞬时异常和持续偏差；
4. 将 height-aware LS、时序约束、三站降级和诊断移植到节点侧 C 模块；
5. 最终通过独立静态 session、动态外部真值和真机 BSP/LoRa 闭环，形成可供论文/答辩/审稿使用的图、表、统计指标与限制说明。

当前最直接的交付目标是：**把 2026-09-04 新采集数据转化为独立验证证据，在不重新调参的前提下检验两轮 S1/S2 上得到的鲁棒门限候选，并更新中期报告；随后完成动态真值和真机闭环。**

## 2. 当前任务背景

项目已经从“仿真可行性”推进到“真实静态跨 session 鲁棒性验证”，但尚未达到生产参数定型或动态系统精度验收阶段。

当前技术路线如下：

- 波形级：pyroomacoustics + RIR/AWGN + GCC-PHAT/SRP-PHAT + TOF/DOA + EKF；
- range-level：TOF 转三维斜距，使用 height-aware LS、Huber、leave-one-anchor-out（LOO）、因果测距门限和 acoustic-only EKF；
- 节点侧：C 实现四站/三站 height-aware LS、时间一致性检查、异常诊断与运行时配置；
- 证据分层：波形级仿真、轻量几何仿真、真实静态回放、C 合成/一致性测试互不混为“系统精度”。

实验和审稿约束：

- 真值只能用于估计完成后的离线评分和离线稳定段定义，不能参与 gate、Huber 权重、LOO 选择、LS 初值或 EKF 更新；
- CSV 的单条基站 TOF 不是独立定位样本；真实 replay 必须以不重叠轮询周期组帧；
- S1/S2 上的门限扫描没有独立测试 session，只能称为探索候选，不能称为生产阈值；
- 仿真误差、静态实测误差和 C 单元测试不得合并为单一系统精度；
- 当前真实日志没有同步多通道原始音频，不能用 range-level CSV 评价 GCC-PHAT、SRP-PHAT、DOA、PSLR 或峰值选择；
- 新增或修改代码必须遵守根目录 `AGENTS.md`：同步写清晰、详细的中文文件级/函数级/关键逻辑注释，尤其说明时间、坐标、单位、公式、公平对照、真值泄漏和异常处理。

## 3. 当前项目目录与关键文件

### 3.1 顶层入口与数据

| 路径 | 作用 |
| --- | --- |
| `AGENTS.md` | 当前代码协作约定；任何代码改动前必须阅读。 |
| `README.md` | 四条实验链路总览和统一运行目录约定。所有命令从项目根目录执行。 |
| `requirements_gcc_srp.txt` | Python 依赖：numpy、scipy、matplotlib、pandas、openpyxl、PyYAML、python-pptx、pyroomacoustics。 |
| `两次对比数据/` | S1/S2 两轮真实静态 XLSX 原始输入，共四份工作簿。 |
| `声学定位新一轮CSV/` | 上述 S1/S2 的规范化 CSV 与人工汇总/质量清单；当前 canonical replay 输入。 |
| `2026.9.4华理声学静态实验数据/` | 2026-09-04 新采集数据：实验 1/2/3 的 position、tof、ranging CSV 和实验备注 XLSX；尚未进入现有 replay 结果。 |

### 3.2 核心代码

| 路径 | 作用与当前状态 |
| --- | --- |
| `code/real_data_replay/analyze_two_session_replay.py` | S1/S2 标准化、时间对齐、不重叠轮询组帧、LS/Huber/LOO/因果 gate/EKF 对比、统计、图、报告和 manifest 的主入口。 |
| `code/real_data_replay/tests/test_two_session_replay.py` | 回归测试坐标符号、损坏 Excel 时间、原始 BS 映射、轮询组帧、稳定段保留异常、微秒 datetime 单位。 |
| `code/real_data_replay/analyze_real_static_ls.py` | height-aware LS 及旧五点静态分析，被两轮 replay 复用。 |
| `code/real_data_replay/analyze_real_static_ekf_robust.py` | `StaticSlantRangeEKF`、Huber 和斜距模型，被两轮 replay 复用。 |
| `code/real_data_replay/real_data_io.py` | 基站、声学日志和真值读取。 |
| `code/acoustic_simulation/gcc_srp_room_sim.py` | 波形级主仿真入口；体量大，修改前先读取对应配置与旧结果 manifest。 |
| `code/dynamic_cart_simulation/dynamic_cart_sim.py` | 轻量动态定位主仿真；默认随机种子 12345。 |
| `code/dynamic_cart_simulation/analyze_dynamic_cart_results.py` | 动态批量结果汇总。 |
| `code/embedded_ultrasonic_locator/` | 节点侧 C 实现、Makefile、测试及固件集成说明。关键接口见其 `README.md` 和 `FIRMWARE_INTEGRATION.md`。 |
| `code/maintenance/build_midterm_progress_report.py` | 从已落盘结果生成中期汇报 CSV、`artifact.json`、来源说明和图表映射；不重跑算法。 |
| `code/maintenance/build_midterm_presentation.py` | 从中期汇总与 replay 结果生成 5 张图和 9 页可编辑 PPTX，并重开 PPTX 做结构检查。 |

### 3.3 关键结果与说明

| 路径 | 作用 |
| --- | --- |
| `results/real_data_replay/current/two_session_csv_robust_replay/` | 当前 S1/S2 canonical 真实 replay。重点读 `REPORT.md`、`manifest.json`、`method_summary_by_session_point.csv`、`gate_threshold_sweep.csv`、`data_quality_issues.csv`、`supplied_summary_validation.csv`。 |
| `results/real_data_replay/current/two_session_robust_replay/` | 直接从 XLSX 生成的同类结果；不是中期报告引用的 canonical 目录。 |
| `results/real_data_replay/current/real_static_range_study/` | 2026-07-20 旧五点真实静态 LS、TOF/声速偏移、EKF/门控、标定 Huber 分阶段结果。 |
| `results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/` | 中期报告引用的波形级 200 帧长跑；`run_config.json` 保存完整命令与参数。 |
| `results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/20260704_163114/` | 中期报告引用的动态扫参；`case_manifest.csv` 定义案例，`batch_summary.csv` 含 72 条方法结果。 |
| `reports/midterm/2026-09-05/` | 当前中期交付：HTML、9 页 PPTX、5 张图、汇总 CSV、`artifact.json`、`SOURCE_NOTES.md`、`CHART_MAP.md`。 |
| `documents/guides/acoustic_static_test_handover_2026-07-26.md` | 旧五点真实静态阶段的详细实验边界、单位、声速与后续采集建议。 |
| `documents/plans/real_scene_experiment_data_and_plan_2026-07-04.md` | 真实场景实验计划。 |
| `documents/indexes/EXPERIMENT_INDEX.md`、`experiment_index.csv` | 历史实验索引；最后集中更新时间为 2026-07-26，未覆盖 9 月最新主线。 |

## 4. 已经完成的工作

以下按可由项目文件还原的实际顺序排列。

1. **波形级仿真基线与批量实验（2026-06）——已验证有产物。**
   已建立 GCC-PHAT/SRP-PHAT、ring9/tracking5、RIR/AWGN、TOF/DOA 和 EKF 链路；保留大量 benchmark、sweep 和 tracking 结果。中期报告选用 2026-06-30 的 200 帧 rectangle 长跑作为代表证据。
2. **动态小车轻量仿真扫参（2026-07-04）——已验证有产物。**
   已覆盖 clean、nominal、速度、轮询、延迟、NLOS、dropout 和组合异常；中期汇总读取 `20260704_163114/batch_summary.csv`，共 72 条方法结果。
3. **旧五点真实静态 range-level 分析（2026-07-20 至 07-26）——已验证有完整分阶段结果。**
   已完成 P1–P5 的静态 LS、聚合窗口、三站/四站公平对比、LOO、TOF/声速/偏移诊断、EKF/稳健门控和 calibrated Huber 探索，并形成静态测试交接指南。
4. **节点侧 C 定位模块（2026-07-27）——代码与测试二进制存在；9 月 5 日测试结论为“有记录”。**
   已实现 height-aware LS、运行时 Tag 高度、时间跨度/超时、四站冷启动、三站降级、时间回退、声速回退诊断、Huber/残差门限可选配置、C/Python 一致性测试和固件接入层。
5. **S1/S2 两轮数据标准化和鲁棒 replay（2026-09-01）——已验证有代码、测试和结果。**
   从 XLSX 生成过一套结果，又使用 `声学定位新一轮CSV/` 作为唯一输入生成 canonical 结果；输入 SHA-256 已写入 manifest。所有原始行保留，异常/无效时间/窗外数据通过标志排除。
6. **S1/S2 关键口径回归测试（2026-09-01）——测试源码存在；本次交接未重跑。**
   测试覆盖最容易被破坏的六类规则，不把一次实验指标固化为算法真值。
7. **2026-09-04 新一轮现场采集——数据已存在，但分析未完成。**
   采集目录含实验 1 三个时间截点、实验 2 两个时间截点、实验 3 两个时间截点的 position/tof/ranging 文件，以及实验备注。各组后一个文件与前一个文件共享相同开头记录、行数递增，强烈表明它们是累计导出快照；在完整去重/边界核查前，不能当成 7 次独立 session。
8. **中期报告和 PPT（2026-09-05）——已验证产物存在。**
   已生成结构化汇总、便携式 HTML、9 页 PPTX 和 5 张配图。报告正确分离仿真、真实静态与 C 测试证据，并把 0.15 m 门限标成同数据探索候选。
9. **本次交接盘点（2026-09-09）——已完成，只读。**
   已核对根 README、关键脚本、manifest、结果表、实验备注、CSV 表头/行数和文件时间；没有修改核心代码，也没有重跑耗时实验。

## 5. 已经确认的技术结论

### 5.1 真实 S1/S2 数据

- **已验证：** canonical 输入是 `声学定位新一轮CSV/` 的四份规范化测量 CSV；`supplied_summary_validation.csv` 中全部人工汇总与重算差异在 `1e-9` 以内。
- **已验证：** 六个 `session×点位` 序列分别为 S1/S2 × `(1.803,1.68)`、`(4.5,3.36)`、`(8.116,5.04)`；标签正 x 映射为软件坐标负 x。
- **已验证：** 原系统稳定段主体误差：
  - S1 左下 mean 2.81 cm、P95 3.42 cm、强异常 0；
  - S1 中心 mean 2.37 cm、P95 3.41 cm、强异常 0；
  - S1 右上 mean 3.59 cm、P95 4.06 cm、`>0.5 m` 强异常 4 条；
  - S2 左下 mean 1.30 cm、P95 2.70 cm、`>0.5 m` 强异常 4 条；
  - S2 中心 mean 1.37 cm、P95 2.14 cm、强异常 0；
  - S2 右上 mean 3.24 cm、P95 12.64 cm、强异常 0。
- **已验证：** S2 右上均值略改善而 P95 明显恶化，说明均值会掩盖持续偏移/长尾；现有结果把它指向持续 BS3/场次偏移，但具体物理原因仍待拆分，不能写成已经确认的硬件故障。
- **已验证：** 默认 `0.20 m` 的 `LS_causal_range_gate` 在六序列等权宏平均上 mean 4.923 cm、P95 7.094 cm、有效率 99.543%，序列最大误差的宏平均 12.557 cm；它是当前默认参数下 P95 最低的方法。
- **已验证：** 同数据门限扫描中 `0.15 m` 的因果 gate 得到最低宏 P95 6.163 cm、mean 5.121 cm、有效率 97.489%，最差序列最大误差仍 30.329 cm。它只能作为预冻结的独立验证候选。
- **已验证：** Huber/LOO 在四基站几何和个别尖峰上可能误删或错误收敛。宏汇总中 Huber 最大误差宏平均 66.710 cm，LOO 为 64.325 cm；不能把它们单独包装成安全方案。
- **已验证：** 实际 replay 轮询帧数为 S1 左下 46、S1 中心 121、S1 右上 93、S2 左下 142、S2 中心 117、S2 右上 146，共 665 个不重叠轮询帧。原始 CSV 行数不能代替这个样本数。
- **已验证：** 数据质量表有 7 条 session/点位级问题：S1 三点窗外 TOF 分别 1、1、79 条；S2 中心缺失 z 501 条；S2 右上有 1 个非法时间戳；S2 左下/中心各 1 条窗外 TOF。连续重复 TOF 约 50%–80%，所以必须按轮询周期统计。

### 5.2 仿真与 C 模块

- **已验证：** 波形级 200 帧长跑 raw mean 0.1764 cm、P95 0.3888 cm；EKF mean 0.1756 cm、P95 0.3879 cm。它只证明该仿真配置下链路稳定，不代表真实硬件精度。
- **已验证：** 动态轻量仿真 nominal realistic 组中 acoustic EKF mean 0.741 cm、LS mean 0.968 cm；NLOS-only 组平均中 EKF 5.31 cm、LS 8.81 cm；速度扫描组平均中 EKF 1.25 cm、LS 0.96 cm。因此 EKF 对部分 NLOS 条件有收益，但在高速/轮询/延迟条件下并非总优于 LS。
- **已验证（代码/测试设计）：** C 模块的几何残差使用三维斜距
  `sqrt((x-anchor_x)^2 + (y-anchor_y)^2 + (tag_z-anchor_z)^2)`，Tag 高度必须运行时显式配置；未配置时返回明确状态。
- **有记录但本次未重跑：** `reports/midterm/2026-09-05/SOURCE_NOTES.md` 记录 2026-09-05 执行 `make test`，六组测试/诊断通过；中期表记录 C/Python 最大 XY 差 `6.1e-7 m`。项目中没有保存该次完整终端日志，接手后应先做快速复验。

### 5.3 2026-09-04 数据

- **已验证：** 文件已经采集并可读，字段分别是 position：`timestamp,node_addr,x_m,y_m,z_m`；TOF：`timestamp,node_addr,bs_addr,tof_ms,bs_group_idx,valid_mask`；ranging：`timestamp,node_addr,bs_addr,speed_m_s,acoustic_slot`。
- **已验证：** 实验备注给出第一轮九个真值点，覆盖 3×3 网格：x 约为 `-8.12/-5.41/-1.8 m`，y 为 `5.04/3.36/1.68 m`。点 6 到点 7 之间及点 7 可能含 BS1 掉线，备注称电池线松动导致断联。
- **已验证：** 第一轮基站物理坐标记录为 BS1 `(-9.92,6.72)`、BS2 `(0,6.72)`、BS3 `(0,0)`、BS4 `(-9.92,0)`；逻辑地址 `0x0001..0x0004` 对应 group_idx `0..3`。
- **已验证：** 实验 2 的文字说明为“交换 BS1 与 BS3 的位置”；实验 3 为“恢复第一轮位置，先做强遮挡”。
- **待验证：** 各累计文件的精确切分点、实验 2/3 的点位顺序/真值时间窗、哪些文件是最终完整导出、遮挡开始/结束时刻。现有备注不足以安全自动推断这些边界。
- **待验证：** 这批数据能否严格充当 S1/S2 参数的独立 Session C。它在时间上晚于 9 月 1 日 replay，但中期报告生成于 9 月 5 日且没有引用它；需要先冻结参数和预注册评价规则，再分析。

## 6. 关键参数、阈值和统一口径

### 6.1 S1/S2 canonical replay（必须沿用，除非发现明确错误）

| 项目 | 统一值/规则 |
| --- | --- |
| 坐标单位 | 米；误差源表为米，中期图表展示为厘米。 |
| 点位真值 | `(-1.803,1.68,0)`、`(-4.5,3.36,0)`、`(-8.116,5.04,0)` m。 |
| 配置基站 A1–A4 | `(0,0,1.21)`、`(-9.92,0,1.23)`、`(-9.92,6.72,1.27)`、`(0,6.72,1.18)` m。 |
| 原始 BS 到配置基站 | raw BS1→A3，BS2→A4，BS3→A1，BS4→A2；代码下标 `{1:2,2:3,3:0,4:1}`。不可使用 `bs_id-1`。 |
| 固定声速 | `346.0 m/s`。斜距 `range_m = tof_ms × 346 / 1000`。温湿度和逐站声速尚未纳入此 replay。 |
| 样本定义 | 每遇 `bs_group_idx == 0` 开始新周期；周期内同站重复保留最后一条；至少 3 个不同基站；站间时间跨度 `<=3.0 s`。 |
| 稳定段 | 首次连续 10 个有效定位输出满足二维真值误差 `<=0.5 m` 时开始；开始后的强异常不再截断。该规则读取真值，只能离线筛选。 |
| 强异常 | `position_error_m > 0.5 m`；主体分布为 `<=0.5 m`，但逐行结果必须完整保留。另报告 `>0.1 m` 比例。 |
| 系统定位对齐 | 最近时间匹配，最大间隔 `1.0 s`。 |
| 默认因果/EKF gate | `0.20 m`。因果 gate 至少用前 3 次已接受历史初始化，之后比较最近最多 20 次历史的中位数；不看未来。 |
| 探索扫描 | `0.10, 0.15, 0.20, 0.30, 0.50 m`。0.15 m 是最低宏 P95 候选，0.20 m 是有效率更平衡的基线。 |
| LOO 残差门限 | `0.15 m`；只在四站初解最大绝对残差越界时尝试删一站。 |
| Huber delta | `0.08 m`。 |
| EKF 静态策略 | `process_std=0.05`；门控后少于 3 站则保持上一位置、速度清零，协方差保留预测增长。只能用于静态 acoustic-only 对照，不能直接迁移动态小车。 |
| 汇总权重 | 先按 6 个 session×点位序列分别统计，再等权宏平均，避免长序列支配。 |
| 真值使用 | `POINT_TRUTH`、`nearest_position_error_m`、强异常标签只用于估计后评分；LS 初值为有效基站几何中心。 |
| 随机性 | 此真实 replay 无随机抽样和随机种子，应为确定性输出。 |
| 时间 | 无时区本地采集时间；Excel serial `<40000` 或年份 `<2020` 判无效；内部明确换算为秒，防止 `datetime64[us]` 缩放错误。 |

### 6.2 波形级代表长跑

以该结果目录的 `run_config.json` 为准：rectangle，20 s，10 Hz，200 帧，tag speed 0.5 m/s，RT60 `0.35 s`，SNR `20 dB`，AWGN，采样率 `192000 Hz`，chirp `23–27 kHz`，单帧信号时长 `0.05 s`，随机种子 `7`，TOF peak mode `hybrid`，TOF offset `-38 samples`，DOA `mf_peak + spherical`，`lambda_doa=0.1`，EKF 开启，gate threshold `2.0`，range residual threshold `0.5 m`，PSLR threshold `3.0`。

### 6.3 动态轻量仿真

- 主脚本默认 `random_seed=12345`；具体历史案例必须读取每个 case 的 `run_config.json`，不要仅假设默认值。
- `case_manifest.csv` 是 20260704 扫参条件真源：速度 0.1/0.3/0.5/1.0 m/s，轮询间隔 0.02/0.05/0.1 s，延迟 0/0.05/0.1/0.2 s，NLOS 概率 0/0.05/0.1/0.2，dropout 概率 0/0.02/0.05/0.1/0.2，按实验组组合。

### 6.4 2026-09-04 独立验证的预冻结原则

- 在查看算法误差后不得再选择 0.15/0.20 m；应先声明二者的角色：建议把 0.20 m 作为主基线、0.15 m 作为预先声明的候选敏感性对照，或在新任务开始时形成等价的预注册文件。
- 第一轮、交换 BS1/BS3、强遮挡必须作为不同实验条件报告，不能混合调参。
- `ranging` 中有逐站 `speed_m_s`，而旧 replay 固定用 346 m/s。独立验证至少应报告固定 346 的主结果；若研究逐站声速，应作为预先定义的额外消融，不得用真值选择声速后再报同集误差。
- 9 月 4 日备注的 BS 物理布局与 S1/S2 raw→A 映射表述方式不同，且实验 2 有换位。必须按每轮真实物理位置建显式映射，禁止机械复用旧 `RAW_BS_TO_ANCHOR_INDEX`。

## 7. 当前代码状态

### 7.1 可运行/已有结果的代码

- `analyze_two_session_replay.py` 已能从 XLSX 或规范化 CSV 运行，并生成完整 replay 产物；canonical 结果创建于 2026-09-01 17:52。
- 两轮 replay 的六项不变量测试已编写；本次未重跑，不能将“源码存在”误写成“当前环境刚验证通过”。
- `build_midterm_progress_report.py` 可从已落盘结果重建汇总 CSV 和 artifact；`build_midterm_presentation.py` 可重建 PPTX 并检查 9 页结构。
- C 模块拥有独立 Makefile 和测试入口；历史构建二进制存在。

### 7.2 最近明显新增/修改的文件（基于时间，不等同 Git diff）

- 2026-09-01：`code/real_data_replay/analyze_two_session_replay.py`；
- 2026-09-01：`code/real_data_replay/tests/test_two_session_replay.py`；
- 2026-09-01：`code/real_data_replay/README.md`；
- 2026-09-05：`code/maintenance/build_midterm_progress_report.py`；
- 2026-09-05：`code/maintenance/build_midterm_presentation.py`；
- 对应结果目录和 `reports/midterm/2026-09-05/`。

由于 `.git/` 为空，无法确认这些文件相对某一提交“改了什么”，也无法证明工作树干净。后续如需版本控制，先向用户确认是否应恢复/初始化 Git，不能擅自 `git init` 或覆盖现有文件。

### 7.3 尚有问题或缺口的代码

- 现有两轮脚本把 session/点位结构、三点真值和 raw BS 映射写成常量，**不能直接读取 9 月 4 日的九点、换站和遮挡实验**。需要新增独立适配入口或安全泛化，不能破坏 S1/S2 回归。
- 9 月 4 日文件很可能是累计快照；当前没有专用脚本完成快照选择/去重、点位时间窗标注、换站映射或遮挡区间标注。
- 中期 HTML 的生成过程没有对应本地 Python 入口：`build_midterm_progress_report.py` 只写 artifact/CSV/说明，不写 HTML。现有 `midterm_progress_report.html` 可用，但完全复现 HTML 的工具链未记录。
- 中期 PPT 只有结构级重开检查；目录中没有专门的 PPT 页面渲染/视觉 QA 记录。
- C 模块仍使用主机侧 `lora_*` 和 `xil_printf` 适配，真实 BSP/LoRa 未接入；默认声速回退为 340 m/s，鲁棒门限默认关闭。

## 8. 已经运行过的命令 / 脚本

### 8.1 有项目内明确证据的历史命令

波形级 200 帧结果的 `run_config.json` 保存了原始命令行（历史输出路径已在归档时迁移，复跑时应指定新目录，不能覆盖 current）：

```bash
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py \
  --mode tracking5 \
  --trajectory rectangle \
  --trajectory-duration 20 \
  --tracking-rate 10 \
  --max-frames 200 \
  --use-ekf \
  --tof-peak-mode hybrid \
  --doa-mode mf_peak \
  --doa-steering-model spherical \
  --tof-offset-samples -38 \
  --progress-every 10 \
  --out <新的结果目录>
```

`SOURCE_NOTES.md` 明确记录 2026-09-05 执行过以下测试，但没有保存终端日志：

```bash
make -C code/embedded_ultrasonic_locator test
```

### 8.2 由 README/脚本确定的复现顺序

安装依赖（已有 `.venv`，除非缺依赖不要重复安装）：

```bash
.venv/bin/python -m pip install -r requirements_gcc_srp.txt
```

快速回归测试：

```bash
.venv/bin/python -m unittest code/real_data_replay/tests/test_two_session_replay.py
make -C code/embedded_ultrasonic_locator test
```

从 XLSX 重建两轮结果（建议输出到新目录，避免覆盖证据）：

```bash
.venv/bin/python code/real_data_replay/analyze_two_session_replay.py \
  --data-dir 两次对比数据 \
  --out results/real_data_replay/current/<新验证目录>
```

从 canonical CSV 重建当前口径（只有明确需要原位刷新时才加 `--overwrite`）：

```bash
.venv/bin/python code/real_data_replay/analyze_two_session_replay.py \
  --normalized-csv-dir 声学定位新一轮CSV \
  --out results/real_data_replay/current/<新验证目录>
```

当前 canonical 目录的历史生成命令应等价于：

```bash
.venv/bin/python code/real_data_replay/analyze_two_session_replay.py \
  --normalized-csv-dir 声学定位新一轮CSV \
  --out results/real_data_replay/current/two_session_csv_robust_replay \
  --overwrite
```

更新中期结构化报告和 PPT（先报告数据，后 PPT）：

```bash
.venv/bin/python code/maintenance/build_midterm_progress_report.py
.venv/bin/python code/maintenance/build_midterm_presentation.py
```

注意：第一条维护命令会覆盖 `reports/midterm/2026-09-05/` 内若干 CSV、artifact 和说明；第二条会覆盖 PPT 与 PNG。处理 9 月 4 日数据时应优先新建按日期命名的报告目录并让脚本支持参数化，而不是直接覆盖 9 月 5 日证据快照。

### 8.3 本次交接执行情况

本次只执行了只读盘点命令（文件枚举、`sed`/`rg`、CSV/XLSX 只读查看、`stat`）；尝试 `git status/log` 时确认当前不是有效 Git 仓库。未执行定位算法、批量仿真、C 测试或报告重建。

## 9. 当前实验/数据状态

### 9.1 已使用的真实数据

1. `experiments/real_data_replay/dataset/P1_static_replay` 至 `P5_static_replay`：旧五点一次连续静态采集，已用于 7 月 range-level 研究；只适合探索，不是跨环境验证。
2. `声学定位新一轮CSV/`：S1/S2、3 个重复静态点、2 个 session，已用于 9 月 canonical replay 与中期报告。对应原始 XLSX 在 `两次对比数据/`。

### 9.2 已使用的仿真数据

- 波形级：中期报告引用 200 帧 rectangle AWGN/RIR 长跑；其他 sweep/benchmark 仍在 `results/acoustic_simulation/`，证据等级相同但不是当前主报告重点。
- 动态轻量：中期报告引用 20260704 的 acoustic factor sweeps，共 72 条方法结果，覆盖 7 个实验组。
- C：使用合成异常、P1 单帧夹具和 C/Python 一致性测试；这些不是系统精度样本。

### 9.3 尚未使用/尚未形成结论的真实数据

`2026.9.4华理声学静态实验数据/` 尚未出现在任何 current replay、manifest 或中期汇总来源中：

- 实验 1：3 个累计截点，最终文件约含 position 5155 行、TOF 5191 行、ranging 188 行；备注定义 9 点网格并记录 BS1 掉线；
- 实验 2：2 个累计截点，最终文件约含 position 1730 行、TOF 1739 行、ranging 68 行；BS1/BS3 交换位置；
- 实验 3：2 个累计截点，最终文件约含 position 2090 行、TOF 2050 行、ranging 80 行；恢复基站位置并先做强遮挡。

这些“最终文件”只是按时间和行数判断的最晚快照，**尚未验证是否完整、是否含前导/跨实验累计记录、是否应以文件尾时间作为采集截止**。不能直接把所有文件拼接。

### 9.4 已得到的结果与仍缺失的结果

已得到：S1/S2 原系统定位复核、8 种方法逐帧结果、门限扫描、质量清单、输入哈希、波形长跑、动态扫参、中期 HTML/PPT、C 模块测试设计。

仍缺失：

- 9 月 4 日数据的可审计标准化数据、点位/条件时间窗、显式基站映射、独立盲测结果、质量清单与 manifest；
- 固定 346 m/s 与逐站 `speed_m_s` 的预注册公平消融；
- 20–30 点且每点至少 3 个独立 session 的完整空间覆盖（实验 1 有 9 点，但独立重复和边界尚未确认）；
- 动态小车 `>=10 Hz` 外部真值、统一时钟/同步事件、3–5 次重复；
- 同步多通道原始音频闭环；
- 真实 LoRa/BSP 集成、实测 `tag_z`、真机回归；
- 新数据纳入后的新版 HTML/PPT/论文表格和视觉 QA。

## 10. 尚未完成的任务

### P0：必须继续完成

1. **冻结独立验证协议。** 在计算 9 月 4 日误差前，将 S1/S2 既有参数、0.20 m 主基线、0.15 m 候选、评价指标、真值使用边界和失败统计写入新的预注册/manifest 草案。
2. **审计并标注 9 月 4 日数据。** 确认累计快照关系，只选择每个实验的最终完整原始文件或按时间去重；从备注和日志建立每个点/条件的开始结束时间、真值、基站物理映射、换站和遮挡标签。缺少信息时向用户询问，不能根据定位输出反推真值窗后又当盲测。
3. **实现独立的新数据 replay 适配。** 优先新增配置驱动入口，或安全泛化现有脚本；保留 S1/S2 常量与回归不变量，添加详细中文注释和新测试。不要直接把 9 月 4 日数据硬塞进 `analyze_two_session_replay.py` 的三点/两 session 常量。
4. **运行 9 月 4 日独立验证。** 输出标准化原始行、轮询帧、质量问题、逐帧方法结果、按点/实验条件汇总、0.15/0.20 预冻结对照、强异常计数、有效率、manifest 和输入哈希。交换基站与强遮挡必须分组报告。
5. **确认或否定既有结论的泛化。** 重点验证因果 gate 是否仍抑制瞬时尖峰、0.15/0.20 的有效率/尾部取舍、持续 anchor/session bias 是否仍存在；无论结果好坏都保留。
6. **更新交付材料。** 新建日期化报告目录，更新进度矩阵、真实数据图、方法对比、限制说明和 PPT；不得覆盖 `reports/midterm/2026-09-05/` 历史快照。

### P1：重要但可后做

1. 采集/整理更多独立静态重复：20–30 点、每点至少 3 session、每 session 100–200 个完整轮询周期；记录温湿度、重启、重新摆放、LOS/NLOS、人员/风扇状态和 Tag 声学中心高度。
2. 对持续 bias 做预注册建模：温湿度声速、逐通道 delay/offset、声学中心外参、多径分别消融；禁止同点标定同点评分。
3. 建立动态真实验证：外部真值 `>=10 Hz`，统一时钟或同步事件，直线/矩形/S 形/启停/转弯，多速度，每轨迹 3–5 次；评价延迟、失锁、重捕获和尾部误差。
4. 集成真实 BSP/LoRa，实测并配置 `tag_z`，关闭或显式审计默认声速回退，执行真机端到端回归。
5. 补齐中期 HTML 的本地可复现生成路径，以及 PPT/HTML 的桌面和移动视觉 QA。

### P2：优化项

1. 恢复可靠版本控制和工作树状态；在用户确认后再处理空 `.git/`。
2. 参数化中期报告日期和输入目录，避免脚本硬编码 `2026-09-05` 与 S1/S2 路径。
3. 更新实验索引、目录 README 和 `current_experiment_summary_table.csv` 以覆盖 9 月主线。
4. 清理或标注 `__pycache__`、历史 build 二进制和 legacy 结果，避免把生成物当源码；不要在无备份/无 Git 情况下删除。
5. 为数据协议增加显式 `session_id`、`point_id`、`condition`、`anchor_physical_id`、`tag_z_m`、温湿度、raw/compensated TOF 和采集边界字段。

## 11. 下一步推荐执行顺序

1. 完整阅读本文件、`AGENTS.md`、`code/real_data_replay/README.md`、S1/S2 `REPORT.md`/`manifest.json` 和 9 月 4 日实验备注。
2. 先运行两个快速回归入口：Python 两轮口径测试和 C `make test`；记录真实终端输出。失败时先诊断，不要立即改算法参数。
3. 新建一份例如 `documents/plans/session_20260904_validation_protocol.md` 的预注册文件，固定输入选择规则、0.20/0.15 m 角色、固定 346 m/s 主口径、指标和分组；这一步必须早于误差计算。
4. 只读审计 9 月 4 日每个 CSV 的首尾时间、重复/包含关系、地址集合、group_idx/valid_mask、缺失和乱序；确认每个实验应使用哪个最终快照。
5. 根据备注建立配置表；对无法从文件证明的点位切换时间、实验 2/3 点位顺序和遮挡边界，集中向用户提出最少量明确问题。
6. 新增配置驱动的标准化/replay 入口和测试。输出到全新目录，例如 `results/real_data_replay/current/session_20260904_independent_validation/<run_id>/`；所有输入写 SHA-256。
7. 先跑小样/单点 smoke，检查坐标方向、BS 物理映射、TOF×声速数量级、轮询帧跨度、至少三站比例和无真值泄漏；通过后再跑全量。
8. 生成主结果：原系统定位、LS_raw、因果 gate 0.20、预声明候选 0.15、必要的 EKF 对照；分正常、换站、强遮挡、掉线条件报告 mean/median/RMSE/P95/max、`>0.1 m`、`>0.5 m`、有效率和完整周期数。
9. 做公平消融：固定 346 m/s 为主，逐站 `ranging speed_m_s` 为附加；保持同帧配对和同一真值窗，不用结果反调参数。
10. 更新报告/PPT到新日期目录，检查每个数字能回溯到 CSV/manifest；渲染 PPT/HTML 做视觉 QA；最后再更新本交接文档与实验索引。

## 12. 禁止重复或禁止修改的事项

- 不要重新从头论证“CSV 行是否是独立样本”；已经确认必须按不重叠轮询周期组帧。
- 不要把 S1/S2 raw BS 编号直接当 A1–A4，也不要把旧映射机械套到 9 月 4 日换站实验。
- 不要用点位真值、最近定位误差或强异常标签参与在线 gate/LOO/Huber/EKF；稳定段用真值的事实必须明确标成离线样本选择。
- 不要删除原始行或静默修复非法时间；只增加审计标志，并在 replay 中显式排除。
- 不要把 0.15 m 写成生产阈值；它是在 S1/S2 同数据上选出的探索候选。0.20 m 也只是当前平衡基线。
- 不要把仿真厘米级数字、C/Python 一致性误差或单帧夹具误差写成真实系统精度。
- 不要用静态 EKF 的“无足够观测就保持位置并清零速度”策略直接处理动态小车。
- 不要因 height-aware replay 改善就声称生产算法此前忽略高度；生产 C 模型已经使用三维斜距，真正缺口是现场实测 Tag 声学中心高度。
- 不要覆盖 `results/real_data_replay/current/two_session_csv_robust_replay/` 或 `reports/midterm/2026-09-05/`；新实验使用新目录。
- 不要把 9 月 4 日所有时间截点简单拼接，它们疑似累计快照。
- 不要擅自初始化 Git、清理 legacy 结果或删除 build/缓存；当前没有可用版本历史，删除难以恢复。
- 不要重新运行大规模波形仿真或动态扫参，除非新任务明确需要；现阶段 P0 是利用已采集真实数据完成独立验证。

## 13. 已知问题与风险

1. **版本历史不可用：** `.git/` 为空，无法区分用户修改、历史提交或未提交状态；这是工程追溯风险。
2. **中期报告与数据状态冲突：** 9 月 5 日报告写“下一步采 Session C”，但 9 月 4 日目录已存在新数据。正确解释是“采集已发生、验证未完成”，不是“数据不存在”。
3. **新数据元数据不足：** 实验备注只完整列出实验 1 九点；实验 2/3 的点位顺序和时间窗不完整，遮挡边界未量化。
4. **累计快照风险：** 同实验后续 CSV 包含较早记录；若全部拼接会重复计数并虚增样本量。
5. **基站身份/物理位置变化：** 9 月 4 日实验 2 交换 BS1/BS3；算法必须区分硬件、逻辑地址、group_idx、物理位置，映射错误会产生看似算法异常的系统性误差。
6. **独立验证污染风险：** 新数据已经在项目目录中，但尚未计算结果。必须先固化评价协议，避免看结果后调门限再称盲测。
7. **固定声速局限：** S1/S2 固定 346 m/s；9 月 4 日有逐站 ranging 声速。绝对偏差中可能混有空气声速、硬件 delay、坐标和声学中心误差。
8. **四站几何歧义：** 单异常识别能力有限；LOO/Huber 已出现错误收敛或大最大误差，不能只看主体 P95。
9. **真实数据覆盖不足：** 已分析数据仅 2 session×3 重复点；9 月 4 日虽增加点与条件，但独立重复数量、摆放和完整周期尚未审计。
10. **动态证据缺口：** 没有高频外部动态真值，无法确认 EKF 动态收益、轮询时间展宽、滞后与失锁。
11. **波形证据缺口：** 真实数据没有原始同步多通道音频，无法闭环检验 GCC/SRP/DOA。
12. **固件接入风险：** 主机适配不等于真实 BSP/LoRa；默认声速回退、实测高度和运行时配置仍需真机确认。
13. **报告复现缺口：** HTML 生成工具链没有本地脚本记录；PPT 缺少已保存的视觉 QA。
14. **历史“测试通过”证据等级：** 9 月 5 日 C 测试只有来源说明和汇总结论，没有日志；接手后应快速复验再引用。

## 14. 完成判据

当前阶段只有同时满足以下条件，才可认为真正完成：

1. 9 月 4 日输入有明确的文件选择/去重规则、点位/条件时间窗、每轮基站物理映射和 SHA-256 manifest；所有不确定元数据已向用户确认或明确标为不可评分。
2. 独立验证协议在误差计算前冻结，0.20 m/0.15 m、固定声速/逐站声速、评价指标和失败分母均有书面记录。
3. 新 replay 代码有中文文件级/函数级/关键逻辑注释，并通过旧 S1/S2 回归、新数据解析/映射/组帧测试和 C 快速测试。
4. 新结果目录至少包含：标准化原始数据或引用清单、轮询帧、逐帧结果、点位/条件汇总、数据质量表、失败/剔除统计、输入哈希 manifest、中文报告和关键图。
5. 正常、BS1/BS3 换位、BS1 掉线和强遮挡分开统计；报告 mean、median、RMSE、P95、max、`>0.1 m`、`>0.5 m`、有效率与独立完整周期数。
6. 明确回答既有结论是否被独立数据支持：因果 gate 对尖峰、0.15/0.20 取舍、持续 bias；不支持或结果变差同样算有效结论，不得隐藏。
7. 新日期的 HTML/PPT/CSV 表完成数字溯源和视觉 QA；旧 2026-09-05 快照保持不变。
8. 后续系统级最终完成还需：20–30 点×至少 3 session 的静态覆盖、`>=10 Hz` 动态真值×3–5 次重复、真实多通道音频闭环（若论文要评价 GCC/SRP/DOA）以及真实 BSP/LoRa 真机回归。

## 15. 给下一位 Codex 的启动指令

可直接复制以下 prompt 到新聊天窗口：

> 请先完整阅读项目根目录的 `CODEX_HANDOFF.md` 和 `AGENTS.md`，不要重新从头分析项目。先检查当前代码和文件状态，注意当前 `.git/` 为空、不可依赖 Git diff。已有技术结论、S1/S2 参数口径和证据边界除非发现明确错误，否则不要擅自修改。先运行快速回归测试并保存结果，然后从 P0 第一项开始：在查看 2026-09-04 新数据的定位误差之前，先冻结独立验证协议；随后审计累计 CSV、点位时间窗、BS1/BS3 换位和遮挡元数据。新结果必须写入新目录，禁止覆盖 S1/S2 canonical 结果和 2026-09-05 中期报告。所有新增/修改代码按 `AGENTS.md` 补充详细中文注释，并严格防止真值泄漏。
