# Range Health v0 诊断独立复核

## 范围与方法

本复核直接重新读取 `frames_complete.csv`、`frames_incomplete.csv`、`health_diagnostics.csv`、`ablation_per_frame.csv`和 `Failure_Diagnostics/HEALTH_SOFT_R_AUDIT.csv`，并沿实际 Python 调用路径检查。没有把上次报告当作证明，也没有修改 v0 代码、配置或原始数据。Site A 已被反复检视，因而以下都是开发证据，不是独立盲测。

## A1：P5 第 25–27 帧

| 问题 | 结论 | 独立证据 |
|---|---|---|
| 第 25–26 帧 BS2 已进入 BAD | **CONFIRMED** | `health_diagnostics.csv` 的 P5/25、26 均为 `BAD` 且 `health_isolated`。|
| 第 25–26 帧 BS1 处于 RECOVERY | **CONFIRMED** | 两帧 BS1 均记为 `RECOVERY`。|
| BS1 异常 Range 仍参与正式定位 | **CONFIRMED** | 第 25/26 帧 BS1 校正 Range 为 12.1192/12.4467 m，`used_m3_full=1`，实际解算集均为 BS1/BS3/BS4。v0 在 `run_ablation.py:324-328` 对 RECOVERY 只提高 R，未排除观测。|
| BS1 实际 R 倍率为 10 | **CONFIRMED** | 两帧均为 `r_multiplier=10.0`、`m3_reason=recovery_max_r`。|
| 7.347 m 和 7.778 m 误差可复现 | **CONFIRMED** | `ablation_per_frame.csv` 重新查得 RC000635=7.3465911717 m，RC000636=7.7781516547 m。|
| 第 27 帧 BS1 先于 BS2 被隔离 | **CONFIRMED** | 当帧 BS1/BS2 皆为 BAD且 H=0，Innovation 分别 6.5615/4.2232 m。`run_ablation.py:320-323` 的排序键 `(health, -innovation, anchor)` 使 BS1 先处理；移除 BS1 后只剩 3 站，故 BS2 被 `safe_degraded_keep_bad_max_r` 保留（`329-340`）。|
| 异常更新污染预测并反向污染 Innovation | **CONFIRMED** | 第 25–26 帧的异常 BS1 使 M3 位置偏移；`run_ablation.py:277-287` 下一帧直接以该 M3 位置计算各站 Innovation。第 27 帧 BS1 当前 Range 已接近几何真值，却因被污染的参考位置得到 6.5615 m Innovation，同时 BS2 为 4.2232 m。|

补充核查：P5 的两个最大误差帧占 M3 P5 平方误差和约 94.8%；原 6 个 >1 m 帧占约 99.4%。这是失败集中于少数连续机制链的证据，不等于证明其他场地会有同样分布。

## A2：Health Soft 共同饱和

| 问题 | 结论 | 独立证据 |
|---|---|---|
| BS2 119/122 次达 10×R | **CONFIRMED** | 重算 `HEALTH_SOFT_R_AUDIT.csv` 的 `r_multiplier_used`。|
| 其他站也大部分达 10×R | **CONFIRMED** | BS1=117/119，BS3=115/122，BS4=119/122；P5 总计 470/485 个可用 Anchor 观测饱和。|
| R_eff 真正进入求解器 | **CONFIRMED** | `range_health_v0.py:116-141` 生成 R_eff；`run_ablation.py:313-315,343-347` 传入求解；`replay_core.py:88-96` 以 `1/variance` 建立 WLS 正则方程。对审计 CSV 逐帧重解与已保存 M2 输出的最大位置差为 0。|
| 求解器类型 | **CONFIRMED** | 是带固定 `1e-3` damping 的非线性 WLS，不是 EKF，没有状态协方差/运动先验项。|
| M2 接近 Raw 的主因 | **CONFIRMED** | 当 470/485 观测同时取上限时，相对权重几乎恢复到 R_base 比例，故实测回放 M2 和 Raw 几乎相同。固定 damping 意味着“共同缩放严格不变”不是纯数学恒等式；这里的结论来自实际重放，而非仅来自理论。|
| 10×上限单独不足 | **INSUFFICIENT_EVIDENCE** | 已能证明共同饱和使相对降权失效；但不调参的本轮不能把“仅提高上限”证明为充分修复。|

结论：未发现 R 传递实现 Bug。Soft 失效的已证主因是参考位置残差反馈导致多站 Health 共同饱和，从而失去站间相对权重区分。

## A3：P7 掉线与 Recovery

| 问题 | 结论 | 独立证据 |
|---|---|---|
| 94 AVAILABLE / 6 MISSING / 108 STALE | **CONFIRMED** | 对 P7-BS1 的 208 个候选周期重新计数。|
| 114 个 MISSING/STALE 没有复用旧 BS1 | **CONFIRMED** | 114 行 `used_m3_full=0`；`run_ablation.py:284-290` 不会将缺失站放入当前 measurements。|
| BS1 重新出现时立即参与 | **CONFIRMED** | v0 的可用 RECOVERY 行为 `used_m3_full=1`、`recovery_max_r`；是正式 WLS 输入，不是影子试用。|
| MISSING 错误延续连续健康计数 | **CONFIRMED** | `range_health_v0.py:92-101` 仅 STALE 调用 `mark_stale()`；普通 MISSING 不清零 Recovery 计数。P7 的帧 84/87 间断缺失后仍在帧 88 进入 NORMAL。|
| 重复 STALE 清零计数 | **CONFIRMED** | `health_state_machine.py:44-47` 每次均清零 good/hold 计数。|
| 内部重置可观测 | **REFUTED** | `mark_stale()` 不返回转移/重置日志；若下一个观测前后都为 RECOVERY，`health_state_machine.py:111` 生成空 transition。因此重复 STALE 的内部计数变化不可观测。|

## 问题定义

原 v0 诊断主链已被独立复现，没有关键结论被推翻。可修复的实现/机制缺陷是：（1）RECOVERY 观测被当作正式测量；（2）不可信更新改写下一帧的 Innovation 参考；（3）为凑足三站而保留 BAD；（4）MISSING/STALE 恢复计数与日志语义不完整。
