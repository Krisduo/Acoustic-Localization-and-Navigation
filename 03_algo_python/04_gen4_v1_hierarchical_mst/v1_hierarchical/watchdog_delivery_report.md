# H2 死锁诊断、参考重建与 Stage A 单命令回放

交付日期：2026-12-09。工程结构补全，不是历史调参、统计显著性结论或板级验收。

## 1. 保护与证据顺序

先读取原结果并完成只读诊断，再修改算法；原 89 项测试在修改前通过。冻结 YAML、原始报告、全部既有结果、旧版本归档与固件源码均未修改。2,593 个受保护路径的 SHA256 校验全部通过，其中原保护清单包含 2,545 个旧归档/固件路径。

- [原冻结配置](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/config.yaml)：SHA256 `017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe`。
- [保护清单](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/baseline_snapshot/preserved_sha256.json)：包含修改前源码快照和原结果。
- [修改前只读诊断报告](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/diagnostics/deadlock_review/report.md)：保留首次诊断结果及输入前后摘要。
- [诊断复现结果](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/diagnostics/deadlock_review_reproduced/report.md)：改动后仍从已验证的原源码快照解释原决策，不拿新引擎冒充原版本。
- [新历史复核结果](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_watchdog_check/report.md)：仅写入新目录。

GT/物理事件只由回放完成后的评价器读取；未用于位置初始化、健康计算、隔离、重建、参数拟合或调度筛选。

## 2. 原 17.67% 有效率的定量诊断

分母均为 1,505 次重建调度尝试，而非真实设备全部计划周期。GT 是近似静态开发标注，并非盲测连续真值。各方法的误差只统计其各自 GT-scored 有效子集。

|方法|有效数 / 有效率|GT-scored|RMSE / P95 / P99（m）|mean NEES|95%覆盖率|guard 帧 / 站决策|隔离区间 / 右删失|
|---|---:|---:|---:|---:|---:|---:|---:|
|B0|1382 / 91.827%|1335|0.835641 / 1.607589 / 2.348708|37.048966|88.390%|0 / 0|0 / 0|
|B1a|1379 / 91.628%|1333|0.309167 / 0.867352 / 1.247920|2.023638|90.323%|0 / 0|0 / 0|
|B1b|1259 / 83.654%|1241|0.102131 / 0.241940 / 0.249981|0.467361|100%|0 / 0|32 / 0|
|H1|309 / 20.532%|304|0.075025 / 0.128882 / 0.204282|0.170809|99.671%|0 / 0|0 / 0|
|H2|266 / 17.674%|263|0.077863 / 0.134298 / 0.209133|0.182562|99.620%|1126 / 1505|2 / 2|

所有方法的未恢复**物理事件数均为 NA，不是零**，因为没有独立事件真值。算法隔离区间不等于物理事件。

H2 的 1,239 次非有效输出互斥分解：

- 冷启动不足三站：1 次。
- 已跟踪但候选不足两站：203 次。
- 候选数量足够、健康加权 `lambda_candidate < lambda_crit`：1,035 次。
- 求解器或最终几何失败：0 次。

其中 1,116 次 B0 有效，占 H2 非有效输出的 90.073%；1,019 次仍有至少三个原始可用站。H1 也只有 20.532% 有效率，说明软健康权重导致的几何限制同样重要，不能把低有效率全部归咎于 H2 的硬隔离或输入稀疏。

非有效输出对应 4,956 个站级槽位：4,170 条新鲜可用观测、551 条 MISSING、235 条 STALE。所有 STALE 都没有当前输入，**新到测量因超龄被排除为零**。STALE 出现在 225 帧，guard 出现在 1,126 帧；隔离/STALE/guard 是重叠暴露，不能相加当作原因分区。

### 功能性恢复死锁

四站全部隔离的帧数为零。BS1 在 RC000136、BS4 在 RC000167 进入隔离，两个入口均仅满足 CUSUM 门槛；这是相邻日志推断，不是原代码记录的精确转移原因。

最长连续预测为 RC000296–RC001505，共 1,210 帧，日志时间跨度 2,261.980 秒。期间收到 4,126 条新测量，始终有两站隔离，却只有 0–1 个当前可用、健康 NORMAL 参考站。1,019 帧满足“至少三站新输入、恢复参考不足、恢复创新非有限”的功能性瓶颈特征，未进入 PROBATION。只能确认观测期间的持续失败，两段隔离到日志末右删失，不能宣称永久死锁。

### B0 残差

5,064 个身份精确匹配、已提交且输出有效的因子，残差定义为 `horizontal_range - distance(B0_xy, anchor)`：中位数 0.019805 m，MAD 0.023316 m，1.4826MAD 0.034569 m，Q05/Q95 为 −0.150153/1.072824 m。与冻结 σ₀=0.20 m 的比较仅是描述：拟合后位置吸收测量误差，混合偏差、运动和异步采样使这些数值不能直接成为无偏噪声估计。没有导出拟合参数，也没有改 σ₀。

## 3. 通用参考重建机制

实现入口：[watchdog.py:15](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/watchdog.py#L15)、[engine.py:283](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/engine.py#L283)。

仅 H2 在连续 10 次 PREDICTED_ONLY 后考虑重建；10 是预先固定的工程计数，不是对 1,505 帧搜索得到的最优值。其他门槛全部复用冻结配置：至少三站、6 秒新鲜窗口、`tau_rec × sigma0 = 0.4 m` 残差/候选模式距离门槛、`lambda_crit = 0.10`、`P0 = 25 I m²`。策略仍未统计验证。

1. 仅保留已通过身份与硬件有效性检查的新测量，按站保留最新值；无效的新读数使该站缓存失效。有效后验更新和重建成功后清空初始化缓存。
2. 三站子集构造代数、反射与圆交点初值，使用无先验稳健求解和一致内点精化；保留局部解分支，不让“只返回最佳初值”的求解器隐藏另一模式。几何不足、不一致或等支持但分离的模式均拒绝重建。
3. 成功只重置当前参考位置和大 P₀，并清零一致内点的健康历史，作为新的跟踪参考期。选择用户允许的“重置参考位姿 + 大 P₀”路径，不让所有站进入仍缺少 NORMAL 参考的 PROBATION。
4. 成功帧仍是 PREDICTED_ONLY，最后一次接受的有效后验不变；不使用这批初始化因子再做一次信息更新。下一次 VALID_ABS 必须来自新身份因子。
5. 普通决策的状态/权重仍留在诊断列中；`state_after_reference_reset` 和 `watchdog_epoch` 单独记录重建后的状态。全局 NORMAL 重置不等于独立单站恢复认证。

策略摘要：[watchdog_policy.json](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_watchdog_check/watchdog_policy.json)，SHA256 `dfb755e3e0b47098fcd90437527e973424a0f87fdd6e5d7652a23b66860fcc6a`。

独立审阅发现并通过新增回归修正了三个边界：

- 求解器先择优导致第二局部模式被隐藏：新增 [solver.py:148](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/solver.py#L148) 的分支返回接口；原四组求解调用的数学与数值保持不变。
- 同 boot 计数回绕重用已经进入后验的身份：看门狗跨清缓存保留每站/boot 的 ID 高水位，不接受同 boot 回绕作为新证据。
- 已知非零速度下旧测量把当前参考拉回过去：这种情况下只允许当前时间戳因子初始化，否则保守不重建；不伪造时间对齐。无速度时仍采用新鲜窗口内的 range-only 随机游走假设，不宣称已补偿未记录的运动。

多初值搜索是工程防护，不是全局唯一解的数学证明；多站一致偏差仍可能与真实运动不可辨识。不能由重建成功推断物理遮挡已结束。

## 4. 固定参数历史复核

原输入摘要保持 `134efc452f95322017221b291fad9b0f7d558583c281e29410a53a8896963d56`，仍为 1,505 尝试、7,525 方法行、30,100 站级诊断行。B0/B1a/B1b/H1 的所有原有逐帧字段及 method_valid 指标完全一致；五方法 common_valid 交集因 H2 改变而扩展，不要求其条件指标不变。

|H2 指标|原结果|重建后|
|---|---:|---:|
|VALID_ABS|266|1278|
|有效率（分母1505）|17.6744%|84.9169%|
|PREDICTED_ONLY / INVALID|1238 / 1|226 / 1|
|GT-scored|263|1251|
|RMSE / P95 / P99（m）|0.077863 / 0.134298 / 0.209133|0.096198 / 0.228974 / 0.287650|
|mean NEES|0.182562|0.324360|
|95%覆盖率|99.6198%|99.9201%|
|guard 帧 / 站决策|1126 / 1505|48 / 96|
|参考重建次数|不适用|6|

新增有效尝试 1,012 次，原有效尝试没有丢失。原/新共有的 266 个有效尝试（263 个有 GT）中，位置、协方差和误差逐项一致。因此这里证明的是这份日志上的**可用性恢复**，不是同样本精度改善；新增较难样本使有效帧条件误差变大，不能隐藏这个变化。

新五方法 common_valid 为 295 尝试、292 个 GT 样本；新 H2 在该交集上 RMSE/P95/P99 为 0.052683/0.074748/0.134865 m。不要把新交集与原 253 尝试、251 GT 的交集当成相同样本直接比较。

六次重建：RC000305、RC000614、RC000763、RC001019、RC001218、RC001378，内点数依次为 4、3、4、3、3、4；六帧全部保持预测类型。

新非有效原因：冷启动不足三站 1 次、跟踪候选不足两站 175 次、候选几何不足 50 次、求解/最终几何失败 1 次。没有为消除剩余失败调参。

最长预测按**帧数**为 12 帧（RC001010–RC001021），但这些重建帧的代理时间戳相同，跨度为零；按**日志时间跨度**最长为 18.539 秒（RC001369–RC001378，10 帧）。计数触发不等价于实际设备经过了固定秒数，这不是独立事件的恢复延迟评价。未恢复物理事件数仍为 NA。

[历史四联图](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_watchdog_check/timeline.png) 已打开检查。置信界仅为模型条件诊断；高覆盖率不能视为协方差已完成经验标定。

## 5. Stage A 单命令使用

本节接口说明已按整理工作区中的活动实现更新；第1–4节历史数值和第6节176项测试是原交付证据，不代表本次接口升级的测试数量。实现入口为同目录 `run_session.py`、`event_csv.py`、`evaluate.py`；从整理工程父目录执行：

```bash
cd /home/xyhi/jrj_organized/03_algo_python/04_gen4_v1_hierarchical_mst
python3 -B -m v1_hierarchical.run_session \
  --log_dir /ABS/CAPTURE \
  --events /ABS/events.csv \
  --event-context /ABS/event_context.json \
  --gt /ABS/gt.json \
  --output /ABS/NEW_RESULT
```

`--events`、`--gt` 可省略；缺失的评价项保留 NA。默认输出为整理工作区 `05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results` 下唯一 UTC 命名的新目录，也可使用 `--output /ABS/NEW_RESULT`。禁止非空目录覆盖，也禁止向原采集目录内部输出。支持 `--config` 指向符合契约的新会话配置，但不会修改冻结配置；实际锚点几何和高度必须独立核验。

- 有 raw.bin 时，调用只读保留的既有解码工具重新解码，忽略相邻可编辑 CSV/统计文件。解码退出码零不等于 acceptance=true；拒收结果明确警告并记录，但不筛掉失败 SOLVE。
- 只有 meas.csv/solve.csv 时也能回放，明确记为 UNVERIFIED_CSV_ONLY；摘要不是 CRC 认证。
- POS/USED_REF 只作为采集完整性证据和输入副本保留，不参与估计器输入选择。
- 验收接受也仅覆盖已观察记录，采集首尾、设备队列是否排空、全部真实计划调度仍未知。
- 多 boot 且时钟重启的会话明确拒绝；需先分开独立会话或提供真实外部对齐，工具不会编造跨 boot 时间。

### 异步批次与分母

四个名义 200 ms 声学槽与至少 100 ms 的 SOLVE 间隔可能使每次 SOLVE 只有零或一个新测量。入口缓存未消费测量，在全站到齐、同站新身份开始下一轮或原 stale_s 超时处因果释放；所有方法得到同一批次。每个原 SOLVE 都保留，不释放时输入为空。原 ISR/处理时间不刷新，硬件无效读数不会变为有效；没有 cycle_id，不伪称完整硬件周期，complete 始终为 false。

没有 EOF 追溯补齐或缓存因子反复提交；未释放尾部和最后 SOLVE 之后的测量分别计数。release_count 不能替代全部 SOLVE 作为有效率分母。

### 标注契约

JSON 真值仅在最终评价中按精确 attempt_id 对齐，例：

```json
{"samples":[{"attempt_id":"7:1","x_m":-5.0,"y_m":3.0}]}
```

也接受同结构的数组或已有 CSV `attempt_id,x_m,y_m`。Stage A ID 为 `boot_id:solve_id`；JSON 拒绝重复、未知 ID、非有限/非数值坐标和畸形字段。缺少某个已知 ID 只表示该帧无真值，不插值、不按数组顺序猜配、不回退到静态点。

当前标准事件表头为 `event_id,session_id,round_id,event_type,target_bs_idx,target_bs_addr,start_ts_pc_us,end_ts_pc_us,confirm_source,time_uncert_ms,notes`。原生支持 OCCLUSION/STOP_TX/POWER_OFF/COMM_DROP/NODE_REBOOT，保留 BIAS/DROPOUT；idx为一基，地址必须与显式context交叉校验。PC时间是整数Unix微秒，不是设备时间；context须独立声明PC/设备原点、boot、scope、全站地址和对齐误差，不能由事件/GT反推。空end始终表示物理结束未确认。

历史五列 `anchor_id,event_type,start_s,end_s,independent_truth` 及明确别名在评价入口继续兼容。相对秒必须已与 `timestamp_s=(device_us-timestamp_origin_us)/1e6` 同基；独立性须逐行为1。缺失会话/地址标为未验证，未知不确定度不补0；严格标准check仍拒绝旧表头。完整字段、别名及修改前逐列对照见 `../../../04_data_and_schemas/01_schemas_and_protocols/README.md`。

自动边界敏感性：正半宽 `u=(time_uncert_ms+alignment_uncert_ms)/1000` 秒，起点及非空终点分别形成闭窗口，按站取并集，只剔除评价观察，不改变任何算法输入输出。零宽不剔除；未知误差只能输出名义结果，排除变体为NA。恢复连续序列遇到边界帧会中断，延迟仍从原名义端点计算。

按session/round及精确类型输出汇总。context可增加成对 `round_start_ts_pc_us` / `round_end_ts_pc_us`，轮界按 `[start,end)` 截取完整调度并限制恢复；多轮缺界时暴露分母为NA，不按首尾遮挡猜测正常段。Qt按钮原生输出标准区间和真实 `rounds.csv`，仍需独立完成PC/设备对时；缺测本身不算检测成功。

输出包括五组 replay_frames.csv、health_diagnostics.csv、scored_frames.csv、metrics.csv、event_metrics.csv，新增名义/排除对照 event_sensitivity.csv 与分轮分类型 event_round_metrics.csv，以及四联图、配置/策略/源码摘要、保护校验和输入证据副本。artifact_sha256.json 覆盖输入证据副本，不仅覆盖顶层文件。

## 6. 测试与复现

[完整测试日志](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/pytest_watchdog_check.log)：176 passed；[JUnit](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/pytest_watchdog_check.xml)。包含原 89 项、只读诊断 30 项、看门狗 22 项和入口 35 项。

覆盖同步位置跳变、三站一致/单站离群、全不一致、竞争局部模式、共线镜像、少于三站、身份回绕/重复/旧 boot、缓存过期、已知运动时拒绝旧几何、初始化不重复计信息、四组历史逐帧不变、GT 隔离、原始 EXL1 重解码及真假验收状态、全部 SOLVE 分母、输出保护与完整摘要。

[Stage A 合成演示四联图](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/stage_a_cli_synthetic_check/timeline.png) 已打开检查；演示是明确标记的合成 CSV，不是实机采集。10 次 SOLVE 中各方法均 6 次初始化 INVALID、1 次 VALID_ABS、3 次 PREDICTED_ONLY；一次完整因果释放，1 条未释放尾部，没有删掉空调度来虚增有效率。原始二进制 CRC 解码路径另外由真实子进程合成测试覆盖。

```bash
cd /home/xyhi/jrj/system/PaperB_RH0_Development
python3 -m pytest v1_hierarchical/tests -q
python3 -m v1_hierarchical.diagnose_failure --output /ABS/NEW_DIAGNOSTICS_SUBDIR
python3 -m v1_hierarchical.replay --source . --format historical --output /ABS/NEW_HISTORICAL_RESULT
```

诊断输出必须位于 v1_hierarchical/diagnostics 下的新空子目录。已有交付结果均不可覆盖。

当前没有新实机日志，未进行 Vivado/Vitis 构建、烧录或板级验证。下一步应采集独立且对齐的 Stage A 会话、GT 和物理事件，再评估可用性、尾部误差、恢复延迟及协方差覆盖；本次历史复核不替代这些证据。
