# Paper B 门控预实验

在 Gen4 根目录执行。两个工具均读取外置 YAML 或 JSON，在新目录写结果。示例数据仅用于说明格式。正式试验应预先锁定实测站址、标签高度、主轴、已验收的两处正常日志、参考坐标、目标站与注入方案。每次运行的 `metadata.json` 保存外置配置内容、原文件 SHA256、工具及核心代码和冻结配置摘要、`prior_mode`。工具不会改写测距日志或冻结配置。

## 1. 选定同一候选站下的强、弱横向约束点

将以下示例另存为 `screen.yaml`。长度和标准差均以米计。每个候选点使用同一已知标签高度，标准差可给一个值或按 BS1 到 BS4 分别指定。

```yaml
anchors_xyz_m:
  BS1: [0, 0, 1.1]
  BS2: [10, 0, 1.1]
  BS3: [10, 3, 1.1]
  BS4: [0, 3, 1.1]
candidates_xy_m:
  A: [1, 1]
  B: [7, 0.2]
tag_z_m: 0.4
corridor_direction_xy: [1, 0]
range_domain: horizontal
sigma_m: {BS1: 0.2, BS2: 0.2, BS3: 0.2, BS4: 0.2}
```

```bash
python3 -B -m scripts.geometry_screen --config screen.yaml --output out/screen
```

`geometry.csv` 每个点含全站及各删一站共五行。主轴归一化后取左法向 n。水平距模式 `horizontal` 下，J 的每行为平面位移除以水平距。斜距模式 `slant` 下分母为三维斜距。请提供对应距离域的标准差，工具不会跨域换算噪声。

- F = JᵀWJ，W 为独立观测的逆方差对角矩阵。`lambda_min_F_m_inv2` 单位为 m⁻²。`sigma_cross_m` 为 √(nᵀF⁻¹n)，`sigma_cross_ratio` 为相对全站的倍率。计算始终使用纯观测信息。
- `lambda_min_G` 沿用在线判据，G 由各站健康权均为 1 的二维水平方向构成，无量纲。低于冻结门槛标注 `degraded`。雅可比未定义或信息矩阵秩亏时标注 `singular`，无法计算的字段留空。`reason` 区分这些情形。
- `r_BS1` 至 `r_BS4` 为在用观测的局部冗余度 1 − wᵢ jᵢ F⁻¹ jᵢᵀ。满秩时总和为在用站数减 2。被删站本列留空，`removed_r_before` 保留删前值。

固定同一 `removed_station`，优先比较删后横向标准差及增幅，并检查最小特征值与冗余度。强弱分组在注入前登记。

## 2. 两处正常日志的配对偏差扫描

每处静点各提供一个独立 Stage A 只读目录，优先使用 `raw.bin` 的临时副本解码。也可提供 `meas.csv`、`solve.csv`，此时记录为未校验 CSV。相对路径以配置文件所在目录为准。每处均使用相同的 BS1 到 BS4 映射。以下 `mechanism.yaml` 示例展示外置参数。

```yaml
anchors_xyz_m:
  BS1: [0, 0, 1.1]
  BS2: [10, 0, 1.1]
  BS3: [10, 3, 1.1]
  BS4: [0, 3, 1.1]
sites:
  strong:
    run_id: normal_A
    log_dir: sessions/normal_A
    reference_xy_m: [1, 1]
    corridor_direction_xy: [1, 0]
  weak:
    run_id: normal_B
    log_dir: sessions/normal_B
    reference_xy_m: [7, 0.2]
    corridor_direction_xy: [1, 0]
range_domain: horizontal
injection_anchor_id: BS3
bias_levels_m: [0, 0.2, 0.5, 1, 2]
prior_mode: pure_snapshot
mechanism_oracle_only_weight: 0.1
```

```bash
python3 -B -m scripts.bias_scan --mode mechanism_oracle_only --config mechanism.yaml --output out/mechanism
python3 -B -m scripts.bias_scan --mode automatic --config automatic.yaml --output out/automatic
```

`automatic.yaml` 复制同一试验参数并**删除** `mechanism_oracle_only_weight` 一行。自动模式拒收强制动作及机理权重。两个入口使用各自的输出目录。机理产物不能纳入正式消融。

- 仅在离线注入器中使用 `injection_anchor_id` 指定偏差来源。每档都从干净副本和全新引擎开始。输入为已投影的水平距 `dxy_m`，仅对目标站原有且有效的新距离加常量。缺测、无效、重复或已过期距离不补值。必须含零档。默认全程注入，也可增加 `window_s: [10, 50]`，按采样时刻左闭右开，相对 Stage A 适配器的时间原点。窗口外保留正常测量，整个会话都参与评分。
- `run_mechanism_oracle_only` 使用公共 B0 计算路径，在指定窗口内分别强制删站、按固定比例乘以原权重，二者使用相同公共解算门槛。固定系数严格介于 0 和 1 之间。零档仍应用对应动作。每行以及图题标记 `mechanism_oracle_only=true`。
- `run_automatic` 接收测距序列、四站坐标与先验模式。目标、事件时间、幅度、参考真值、动作均不传入。只比较 `H_hard` 与 `H2`，标记 `mechanism_oracle_only=false`。两模式默认 `pure_snapshot`，要求至少三站且 WLS 无位置先验。显式 `gen4_prior` 可用于独立复测。
- `frames.csv` 保留无解、仅预测、有效时刻，标明是否共同有效。`summary.csv` 按几何组、轮、档和动作汇总。`bias_scan.png` 按强弱分面，纵轴为同组同档两策略共同有效位置的横向绝对误差 P95。交集空时表格留空，曲线断开。面板注明分母来源，图下注明共同样本数、各策略有效输出数及有效率。
- `metadata.json` 另存输入、各档副本摘要及合格测量数。同一日志的不同偏差档位是配对结果，不能计作多个独立试验。两处日志的正常性、站址对应关系、强弱分组及参考坐标均须由独立证据支持。

### 可选的独立调度

在各自的 `sites.strong`、`sites.weak` 下增加 `schedule`。以下每项为一条预定调度，ID 采用 `boot_id:solve_id`，时间单位为秒。

```yaml
    schedule:
      - {attempt_id: '1:1', timestamp_s: 0.1}
      - {attempt_id: '1:2', timestamp_s: 0.2}
```

独立计划仅在回放后按 ID 对账，`external_plan` 以整份计划为分母。缺录项标记 `UNRECORDED`，保留在分母并计入 `n_unrecorded`。计划外记录另计 `n_unplanned`。缺录可能来自采集缺口，不能据此归咎于算法。未提供计划的点位以全部已记录 SOLVE 为分母，含空 SOLVE，标记为 `recorded_only`。只有独立证据证明计划完整，才可解释为全预定覆盖率。
