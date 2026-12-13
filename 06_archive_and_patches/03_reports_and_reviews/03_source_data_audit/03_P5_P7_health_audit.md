# 03 — P5/P7异常与Range Health v0审计

## 1. 数据已找到，但可执行Health实现未找到

- 【已由数据验证】原始包包含第一轮P5/P7的逐条TOF和Position；本次生成 `P5_frame_diagnostics.csv`（545条TOF）和 `P7_frame_diagnostics.csv`（859条TOF）。每行保留源行、主机时间、Anchor、TOF、mask、同Anchor间隔、严格轮ID和重建Range。
- 【缺少证据】压缩包和整个工作区没有Range Health Python源码、notebook或可执行配置，也没有用户候选式中 `R_Innov/R_MAD/R_Jump` 的窗口、Q90–Q99.5映射、缺测更新和BAD/Recovery实现。
- 【已由数据验证】归档的 `Range_Health_v0_Frozen.md` 是一份“尚未读取原始日志、尚未运行算法”的设计规范，不是运行实现；它定义的是 `u`、`g=exp[-0.5 max(0,u-1)^2]`、非对称EMA和 `R_eff=R0*min(25,1/max(H,0.2)^2)`，与本任务给出的乘积候选式不同。
- 【缺少证据】因此不能任选其中一套公式补成“现有算法”。诊断CSV中的 `innovation_m/MAD/Jump/H/R_eff/BAD/Recovery` 列保持空白，并明确标注 `NOT_COMPUTED_MISSING_EXECUTABLE_IMPLEMENTATION`。

## 2. P5：持续异常明确集中在BS2

Range为按主机声速报告重建，不是设备直接记录；完整表见 `P5_P7_anchor_bias_summary.csv`。

| Anchor | 行数 | TOF中位数(ms) | 重建Range中位数(m) | 源码几何斜距(m) | 中位偏差(m) |
|---|---:|---:|---:|---:|---:|
| BS1 | 140 | 16.554 | 5.754 | 5.730 | +0.024 |
| BS2 | 144 | 26.916 | 9.386 | 6.461 | **+2.926** |
| BS3 | 135 | 18.679 | 6.496 | 6.467 | +0.028 |
| BS4 | 126 | 16.471 | 5.737 | 5.733 | +0.004 |

- 【已由数据验证】约3 m异常是P5的BS2专属持续偏差；其他三站中位误差均小于3 cm。这排除了“所有Anchor统一声速或共同固定延迟”作为主要解释。
- 【已由数据验证】P5原设备Position共538条：RMSE 1.666 m、Median 1.615 m、P95 1.628 m、P99 5.010 m、最大5.231 m，见 `P5_P7_phase_position_metrics.csv`。
- 【合理怀疑】持续稳定偏差可能同时具有低MAD和低Jump；若Innov不持续提供绝对一致性证据，软Health会在异常稳定后回升。归档RH0规范也明确承认“稳定偏置可能 `u≈0` 被漏检”。这能解释“固定门控可能优于Health”的机制，但不是对缺失实现的运行证明。
- 【合理怀疑】P5 BS2的物理原因可能是多径/错误首峰、BS2通道延迟或局部声路；缺少该次同步波形与通道标定，不能把它定性为NLoS。

## 3. P7：掉线、陈旧值与异常恢复

【已由数据验证】BS1关键返回/异常记录见 `P7_BS1_gap_trace.csv`：

| 主机时间 | TOF(ms) | 距上次BS1(s) | 报告mask | 阶段标签 |
|---|---:|---:|---|---|
| 14:49:25.780 | 15.959 | 19.518 | `0x0f` | intermittent_recovery |
| 14:50:00.681 | **92.247** | 0.398 | `0x0f` | bs1_dropout_gap2 |
| 14:51:07.076 | 15.946 | 66.395 | `0x0f` | intermittent_recovery |
| 14:53:26.376 | 15.940 | 86.089 | `0x0f` | prolonged_intermittent_dropout |
| 14:56:02.265 | 15.940 | 155.889 | `0x0f` | retest_clean |

- 【已由源码证明】旧Node没有每Anchor timeout/stale清除；mask置位后保持，任一新TOF仍会让全部缓存参与求解：`system_fixed_positioning/vitis/Node/src/us_locator.c:101-153`。
- 【已由数据验证】14:50:00.681的BS1 92.247 ms后，14:50:00.740输出位置约 `(−0.120, −8.236)`；这是异常BS1进入滚动解的直接数据证据。
- 【已由数据验证】P7各阶段Position表现：clean_pre_fault RMSE 0.084 m；gap1 0.077 m；gap2 **12.741 m**；intermittent_recovery 0.918 m（Median仅0.084 m，少量巨大跳变）；prolonged_intermittent_dropout约0.086 m；retest_clean 0.085 m。
- 【合理怀疑】长掉线阶段看似误差小，是静态点上沿用旧BS1恰好仍接近真值，不代表freshness正确；移动场景或旧值异常时会产生严重风险。评价必须把stale正确性和位置误差分开报告。
- 【缺少证据】归档掉线阶段由TOF异常/间隔推断，不是独立操作日志；可以证明链路长时间未上报和mask陈旧，但不能用这些标签无偏地评价检测延迟。

## 4. 当前异常处理是否正确

| 环节 | 结论 | 证据 |
|---|---|---|
| 旧固件 `valid_mask` | 不正确：历史有效被当作当前可用 | 【已由源码证明】【已由数据验证】 |
| 旧固件timeout/stale | 未实现；掉线期间继续用旧BS1 | 【已由源码证明】 |
| 旧固件Recovery | 无连续好帧/迟滞状态，第一条返回即可覆盖并参与 | 【已由源码证明】 |
| P5异常Anchor隔离 | 设备原始Position仍受BS2约+2.93 m偏差影响 | 【已由数据验证】 |
| Python Health降权/隔离 | 无可执行源码，无法核查是否正确 | 【缺少证据】 |

## 5. 四方法同输入消融

`04_ablation_comparison.csv` 只给出可直接验证的Raw设备Position描述统计；其状态明确是 `DESCRIPTIVE_ONLY_NOT_COMMON_CYCLE_REPLAY`。其余方法保留为 `NOT_COMPUTED`，不是零分或失败结果。

| 数据 | Raw设备Position RMSE / P95 | Fixed Gate | Health软降权 | Health隔离 |
|---|---|---|---|---|
| P5 | 1.666 / 1.628 m | 未计算 | 未计算 | 未计算 |
| P7 | 3.999 / 12.742 m | 未计算 | 未计算 | 未计算 |

- 【缺少证据】Fixed Gate的可执行阈值/代码缺失。
- 【缺少证据】候选Health的Q90–Q99.5映射、窗口、`R_base`语义、BAD和Recovery缺失；归档RH0又是另一套未运行规范。
- 【已由源码证明】设备Position使用滚动缓存，不是严格四站周期；若直接与严格组帧回放输出比较，会违反“同输入、同求解器、同窗口”。
- 【合理怀疑】严格完整周期子集会系统性排除P7掉线窗口，不能用来单独评价timeout/recovery；公平评价需要共同时间网格，缺失Anchor按missing/stale计入，并单报全窗口输出率。

因此，“固定门控优于当前Health”在这批归档中**没有可复现的运行证据**。【合理怀疑】P5的稳定偏置漏检是最可信机制；【缺少证据】参数、组帧、标定或代码错误各自贡献无法排序。

## 6. 可冻结项与必须待验证项

可冻结的只有原则：【合理怀疑】严格因果、不用未来帧/位置真值决定当前Health；四方法共享同一TOF、声速/offset、组帧、求解器、初值和评价时间网格；missing/stale不回填；全窗口有效率单报；Recovery采用显式迟滞。

必须保持待验证：【缺少证据】具体Health公式版本、Q90–Q99.5映射、MAD/Jump窗口、创新预测、`R_base/R_eff`单位、固定门限、timeout、BAD、隔离和Recovery阈值。

**冻结结论：Range Health v0目前不能冻结。** 原因不是原始数据缺失，而是可执行实现、参数来源、独立标签和公平同窗消融仍缺失。
