# v0.1 代码变更记录

## 规范锁定

实现依据是 `B_V01行为规范.md`，实现前最终 SHA256 为：

`9b3f9a0ae5f99169a9d5a0e3096e641ad70b9d9a2e95c2ec0b5a096b8e1f2b2b`

本目录为独立开发候选；上级 v0 源码、配置、CSV 和历史报告未改写。

## Before / After

| 主题 | v0 Before | v0.1 After | 依据与影响 |
|---|---|---|---|
| 状态命名 | `BAD` | `ISOLATED` | 使状态语义明确为不参与正式解算。|
| RECOVERY | 以 10×R 参与正式 WLS | 纯观察，不参与 | P5 第 25–26 帧证明异常 Recovery 观测能直接产生 7 m 级误差。|
| BAD 安全降级 | 不足 3 站时保留 BAD 且设 10×R | 不足 3 个新鲜 NORMAL 直接 `NO_TRUSTED_SOLUTION` | 禁止用隔离站凑足三站。|
| Innovation 参考 | 上一次任何有效 M3 解 | 仅最后正式 trusted solve；无解时保持 | 切断 P5 异常更新→污染预测→多站误判链。|
| 启动 | 直接用固定中心计算 Innovation | 内部 LOO bootstrap，不计为位置输出 | 解决“尚未定位却要先评分 Innovation”的循环；歧义时拒绝强制选站。|
| 缺失恢复计数 | MISSING 不清零；STALE 重置不单独记录 | MISSING/STALE 均清零，每次写 `reset_reason` | 修复 P7 恢复连续性与日志可观测性。|
| 输出类型 | `valid` 布尔值 | `MEASUREMENT_UPDATE / NO_TRUSTED_SOLUTION`，保留 `PREDICTION_ONLY` 统计位（当前为 0） | 防止内部参考或历史位置冒充新测量定位。|

## 新增文件与关键位置

- `health_state_machine_v0_1.py:14-132`：四状态机、MISSING/STALE 重置、连续恢复和日志快照。
- `range_health_v0_1.py:48-112`：保留 v0 H/R 公式，增加启动 LOO 状态证据入口；实际 H 仍全量记录。
- `run_v0_1.py:73-162`：LOO 校准、候选与歧义策略。
- `run_v0_1.py:165-357`：M4 回放、仅 NORMAL 参与、可信输出和逐 Anchor 诊断。
- `run_v0_1.py:380-485`：M0–M3 精确复现校验、五方法统一分母与 common-valid 指标。
- `range_health_v0_1.yaml`：仅记录 v0.1 语义差异，数值参数继承 `../range_health_dev.yaml`。
- `tests/`：状态机、P5 25–27、P7 缺失/过期、两站退化、多异常站竞争、v0 一致性及 P8 保护门。

## 重要的负面结果

这些修改不是已可冻结的成功版本。它们除去了 P5 灾难输出，但对 P8/P9 产生严重误杀。因此本目录保留为可复现的失败候选，不覆盖 v0，也不将其参数标记为已冻结。
