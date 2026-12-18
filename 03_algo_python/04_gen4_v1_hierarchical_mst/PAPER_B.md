# Paper B 论文回放与评估

从 `03_algo_python/04_gen4_v1_hierarchical_mst/` 执行。依赖与原 Gen4 相同。独立论文入口使用 B0、B1a、H1、H_hard、H2 五组。旧 `replay.py` 和 `run_session.py` 保留 B1b 与原跟踪先验。

## 运行

以下命令只读取随仓库提供的合成夹具。每次使用新输出目录。

```bash
DEMO=../../04_data_and_schemas/05_synthetic_fixtures/01_gen4_stage_a
python3 -B -m v1_hierarchical.paper_b --log-dir "$DEMO" \
  --eval-config paper_b_eval_config.yaml --gt "$DEMO/gt.json" --output out/demo
```

使用独立实测会话时，复制 [外置模板](paper_b_eval_config.yaml)，先填入本次试验的参数和轮界。模板中的 0.30 m 等值仅适用于演示。另有[几何选点、偏差扫描配置与命令](scripts/README.md)。

```bash
python3 -B -m v1_hierarchical.paper_b --log-dir /path/to/session \
  --eval-config /path/to/evaluation.yaml --gt /path/to/gt.csv \
  --events /path/to/events.csv --event-context /path/to/event_context.json \
  --output out/session_A
python3 -B -m v1_hierarchical.paper_b --aggregate \
  out/session_A/trial_metrics.csv out/session_B/trial_metrics.csv --output out/pooled
```

- 默认 `pure_snapshot`。可用 `--prior-mode gen4_prior` 覆盖配置做敏感性试验。不同先验模式、机理结果、缺组、重复试验不能合并。同一批前输入的重叠区间不可通过改名重复计算。聚合会分开不同布局、条件、现象、调度来源和评价策略摘要。
- 位置真值为按 `attempt_id` 对齐的 JSON 或 CSV（列为 `attempt_id,x_m,y_m`）。事件优先用标准 11 列及独立 PC 时钟上下文，详见[原协议](../../04_data_and_schemas/01_schemas_and_protocols/README.md)。缺 GT 可照常回放，涉及误差的指标按可评分性输出。只有确认事件清单完整且提供了文件，才可设 `events_exhaustive: true`。纯正常试验可传仅有表头的独立清单。
- `layouts` 用 `layout_id` 选择通道轴，非零向量自动归一化。可传 `anchors_xyz_m` 覆盖四站实测坐标，结构同选点工具。站序需与物理服务组一致。输入已是水平距，改高度字段不会重算距离。配置原文的字节摘要、解析内容、实际模式、有效算法参数摘要和程序摘要见 `metadata.json`。
- 每轮 `[start_s, end_s)` 为相对于适配器时间原点的秒数，轮次不可重叠。时钟与站址映射需独立确认。轮界和事件只用于事后评分，不改变在线状态。若各试验需要从冷启动开始，请各自使用独立日志再合并结果。
- `raw.bin` 存在时对其临时副本重新解码。仅 CSV 的会话标为未核验。拒收的采集也保留已录调度供排查，核验状态见 `acquisition_integrity`。应分开解释拒收结果与已验收实测。

## 判据与统计

`pure_snapshot` 复用原 WLS 的无先验路径。最终至少 3 个正权参与站，且纯测距的归一化信息矩阵 G 满足 λ_min(G) ≥ 0.10。冻结 σ₀ = 0.20 m，水平模型下等价于 λ_min(F) ≥ 2.5 m⁻²。H2 试删以剩余站的无先验解检查几何，失败保底降权。H_hard 直接隔离，不满足定位门槛时拒解。两者独立维护历史，闭环分叉后新息可能不同。常规恢复只计试用期通过回到 NORMAL，看门狗重建单列。

| 输出 | 读表要点 |
|---|---|
| `identity_audit.csv` | 分组前记录重复、同 boot 归零、乱序、空 SOLVE 等。全局身份先到先用，错误记录不进批次。分组后补列实际释放、等待和尾部。 |
| `replay_frames.csv`、`health_diagnostics.csv` | 逐时刻及逐站的在线输出。包括请求顺序、决策状态、常规恢复和重建。 |
| `schedule_audit.csv` | 外置计划按 ID 对账。未录得的预定时刻保留分母，计划外记录单列。未提供计划时范围为各轮已录 SOLVE（recorded_only），不能证明全设备计划完整。 |
| `epoch_metrics.csv`、`trial_metrics.csv` | 有效要求 VALID_ABS 且 XY 有限。五组交集再取有真值者计算二维 RMSE 和绝对投影 P95。有效率和达标率分母为同轮同分层全部计划时刻。缺有效位置的 GT 时，达标率严格估计为 NaN，同时报告上下界和可判定数。 |
| `event_recovery.csv` | 事件后常规恢复、看门狗截断、连续定位恢复分别记录。连续恢复采用冻结评估阈值 0.50 m、3 个连续时刻。 |
| `trial_summary.csv` | 先在每轮内计算指标，再按有效轮等权统计。报告有效、缺失和删失数量。 |

健康站误隔离分母取已确认健康且有新鲜可用距离的站次。分子只计决策态 ISOLATED。整帧拒解另计。严重失效集合取 `severe_event_types` 命中时刻与非空公共批次中硬件可用站数少于 `min_available_anchors` 的并集，等待批次的空 SOLVE 本身不证明低冗余。只依赖事件时可设后者为 0。错误有效输出率按集合内有效且二维误差超容差的次数除以该集合大小。

现象分层按剔除不确定边界后的原始采集时刻计算。已知静点的水平基准用每轮 `reference_ranges_m` 提供。持续有偏要求同号且达到偏差、样本数与最大间隔条件。完全丢测要求目标全无可用新距离，持续达到 `min_dropout_s` 且其他可用站或目标无效记录能证明观测覆盖。间歇、异号、部分无效等单列混合。缺证据时标不可判。上述分类只说明观测现象，物理停发需另有独立证据。
