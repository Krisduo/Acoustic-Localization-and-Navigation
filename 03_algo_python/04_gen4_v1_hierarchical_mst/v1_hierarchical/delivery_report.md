# Hierarchical Range-only Health v1 交付报告

日期：2026-12-08。范围：独立离线纯软件实现；不是固件接入、板级验收或论文参数验证。

## 1. 审计结论与改动边界

- 旧 [v0_2/range_health_v0_2.py:70](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v0_2/range_health_v0_2.py#L70) 使用绝对新息/MAD/jump，方差膨胀最多 10 倍，没有本次设备身份数据契约。
- 旧 [replay_core.py:17](file:///home/xyhi/jrj/system/PaperB_RH0_Development/replay_core.py#L17) 与 GT 常量同模块，采用斜距模型；没有直接导入此模块。
- 旧 [run_ablation.py:106](file:///home/xyhi/jrj/system/PaperB_RH0_Development/run_ablation.py#L106) 用 GT/阶段标签校准，旧回放还按点位重置状态。本次没有加载这些校准值、筛选算法输入或按标签重置。
- [Stage A 日志 Schema](file:///home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c/experiment1_delivery.txt#L149) 中 dxy_m 已是水平距离，不能再次投影。proc_ts_us 用于到达排序，isr_ts_us 用作采集就绪时间代理以判断 stale，不声称它是声学发射时刻。
- 新增/本次修改全部位于 v1_hierarchical。没有修改历史算法、归档、FPGA/RTL、硬件寄存器或现有固件主链；没有新增 C 固件实现。
- [保护核验](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_verified/protected_verification.json)：2,545 个历史/固件/硬件源文件哈希一致，changed=[]。

### 新增文件清单

| 文件 | 职责 |
| --- | --- |
| [model.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/model.py) | 不含 GT/事件的 Measurement、Attempt；配置/输入散列 |
| [config.yaml](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/config.yaml) | 五组共用工程冻结参数，不含点位 GT 或操作标签 |
| [solver.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/solver.py) | 共同水平测距 MAP/Huber 求解器、解析二维最小特征值 |
| [engine.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/engine.py) | 身份、新鲜度、先验、CUSUM、几何保护、隔离/恢复、输出状态及协方差 |
| [adapters.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/adapters.py) | 历史主机重建帧与 Stage A CSV；不读取点位/阶段作算法决策 |
| [replay.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/replay.py) | 同输入、同顺序、独立状态 B0/B1a/B1b/H1/H2；只在回放完成后调用评估 |
| [evaluate.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/evaluate.py) | 唯一 GT/事件评估边界、CSV/Markdown、NEES、删失指标、四联图 |
| [tests/test_hierarchical.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/tests/test_hierarchical.py) | 五类核心场景和算法边界回归 |
| [tests/test_adapters.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/tests/test_adapters.py) | Schema、身份、时间、全调度、标签不变性 |
| [tests/test_evaluate.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/tests/test_evaluate.py) | 分母、NEES、共同有效集、左右删失、恢复连续性、绘图 |
| [tests/run_synthetic_benchmark.py](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/tests/run_synthetic_benchmark.py) | 可复现合成慢漂基准及已知干预事件；不是实测 |
| [protected_manifest.json](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/protected_manifest.json) | 修改前受保护文件的散列清单 |
| results/historical_verified、results/synthetic_verified | 最终复核后的结果、图、配置副本、输入/源代码或产物散列 |
| results/pytest_verified.log、pytest_verified.xml、consistency_verified.json | 最终测试与一致性证据 |

results/historical 与 results/synthetic_tail_check.json 是复核前运行记录，不作为最终交付口径；以带 verified 的结果为准。

## 2. 实现约定

- B0 固定 R；B1a 标准 Huber IRLS，无时序健康记忆；B1b 卡方 FDE，6.635 进入、3.841 退出并连续 3 个通过帧后接纳，无软权重/CUSUM/隔离几何保护；H1 仅软健康权重、不硬隔离；H2 全层级。
- 五组共用相同求解器和输出安全检查，各自持有独立后验、身份和状态。B1b 没有方向几何隔离保护，但求解器仍不把不足约束的结果伪装为有效绝对定位。
- 冷启动用基站几何中心，不用 GT 初值；首次有效位姿前 H=1，不计算新息。
- 可选 velocity_xy 的契约是上一调度到当前调度的平均平面速度，积分为 velocity_xy×dt；历史及当前 Stage A 适配器不伪造速度。纯测距使用位置随机游走先验。
- 有符号归一化新息、双侧 CUSUM、健康指数、H_min 方差下限按配置实施。正侧 kappa=0.25，小于负侧 0.75。
- 每个测量身份仅消费一次；采集时间与到达时间分开；boot 变化或 ID 归零重置历史。无效身份不能使正常 boot 失效；乱序旧采集不能用“新 boot”绕过时间检查。
- stale 和未出现的新因子均不复用缓存。一次 attempt 内同站多个新读数均更新 Level 1，最终仅最新有效读数进入当前定位；恢复按新 attempt 计数，且该站这一批新读数必须全部通过。
- 先处理 PROBATION 的失败/超时，再判定新隔离。多个同时隔离请求先按最终 H_min 保底权重检查剩余几何，避免后续保底降权推翻先前几何保护。
- 恢复位姿只用至少三个其它 NORMAL 健康站、不含目标因子和目标参与过的先验。少于三个健康参考时保守地不证明恢复。跟踪定位及隔离保护允许两个有足够二维几何的站；这是局部先验辅助跟踪，不声称两圆全局唯一。
- PROBATION 从 m=1 线性爬坡，失败或超时回 ISOLATED。权重为零的隔离站仍接收新测量。
- 共同求解器不将 max_iterations 当收敛；对小步长驻点检查真实目标的负曲率，必要时使用确定性的几何偏移初值重启。
- 输出 VALID_ABS/PREDICTED_ONLY/INVALID；预测不算有效绝对定位，不覆盖最后有效参考后验。有效时后验协方差由测量信息和先验信息相加后求逆。

冻结配置 SHA256：`017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe`。

该 YAML 在合成测试、首次历史回放、边界修正及最终回放间保持不变；没有根据历史 RMSE 反向调参。“工程冻结”不等于独立统计验证。

## 3. 验证

[最终 pytest 日志](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/pytest_verified.log)：**89 passed**。

五类要求均覆盖：单帧多径只软降权；慢漂由 CUSUM 隔离并 PROBATION 恢复；停发/重启/ID0；狭长弱几何保护；五组输入一致且禁止算法读取标注文件。另有协方差公式、预测后验保留、LOO 去自证、恢复中无效/中间坏帧、卡方迟滞、未收敛、负曲率驻点、延迟 ISR、乱序 boot、同时隔离、评估删失和全调度分母回归。

[一致性核验](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/consistency_verified.json)验证了每次实际提交数量、隔离站零权重、不提交不可用因子、H1 不硬隔离、B0 固定权重、五组输入散列一致，以及最终源代码/产物散列。

### 合成慢漂（不能外推为实测结论）

种子 2208；180 个完整调度；BS2 从 40 s 起每帧 +0.15 m，最高 +7.5 m，130 s 撤除；生成噪声 sigma=0.04 m，算法冻结 sigma0=0.20 m。该噪声差异也意味着协方差不应被宣称已校准。

| 方法 | 有效数/180 | RMSE m | P95 m | P99 m |
| --- | ---: | ---: | ---: | ---: |
| B0 | 180 | 2.950965 | 5.339805 | 5.352021 |
| B1a | 180 | 0.244008 | 0.370978 | 0.390633 |
| B1b | 180 | 0.116035 | 0.127686 | 0.622977 |
| H1 | 131 | 0.630728 | 1.307497 | 1.321176 |
| H2 | 180 | 0.057938 | 0.064121 | 0.283638 |

H2 首次隔离为 47 s，即延迟 7 s；撤除后 132 s 进入 PROBATION，即接纳延迟 2 s；误差连续三帧恢复的确认延迟为 2 s。H2 最终回 NORMAL。H1 在观察窗口内未达到定义的误差恢复条件，右删失随访 50 s，延迟为 NA，不填 0。

[合成完整报告](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/synthetic_verified/report.md) · [合成事件指标](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/synthetic_verified/event_metrics.csv) · [带已知合成事件阴影的四联图](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/synthetic_verified/timeline.png)。

## 4. 历史实机数据结果

完整处理 1,505 个主机重建候选调度，不按点位/阶段/旧 replay_eligible 筛选算法输入或重置状态。含 1,014 个 strict_complete 候选，但该完整性仍是主机重建分组完整性，不是设备原子周期真值。共 7,525 条方法结果、30,100 条站级诊断；有 1,454 个候选具备可评分的近似静态标签。

### 各方法自身有效集

所有有效率分母为 1,505；所有方法另有 1 次 INVALID。误差、NEES 仅在有效绝对定位且存在可用 GT 的行计算。

| 方法 | VALID_ABS | PREDICTED_ONLY | 有效率 | GT评分数 | RMSE m | P95 m | P99 m | 平均NEES | 95%椭圆覆盖 | geom_guard_cnt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B0 | 1382 | 122 | 91.83% | 1335 | 0.8356 | 1.608 | 2.349 | 37.05 | 88.39% | 0 |
| B1a | 1379 | 125 | 91.63% | 1333 | 0.3092 | 0.8674 | 1.248 | 2.024 | 90.32% | 0 |
| B1b | 1259 | 245 | 83.65% | 1241 | 0.1021 | 0.2419 | 0.2500 | 0.4674 | 100% | 0 |
| H1 | 309 | 1195 | 20.53% | 304 | 0.07502 | 0.1289 | 0.2043 | 0.1708 | 99.67% | 0 |
| H2 | 266 | 1238 | 17.67% | 263 | 0.07786 | 0.1343 | 0.2091 | 0.1826 | 99.62% | 1505 |

geom_guard_cnt 是站级阻止隔离的判定次数，不是独立物理事件数；H2 共 1,126 个 attempt 出现过保护。没有设置走廊方向，因此纵/横向误差为 NA。

### 五组共同有效集

交集只有 253 个候选，其中 GT 可评分 251 个。它不是新的有效率分母：共同有效率为 253/1505=16.81%。

| 方法 | RMSE m | P95 m | P99 m | 平均NEES | 95%椭圆覆盖 |
| --- | ---: | ---: | ---: | ---: | ---: |
| B0 | 0.1506 | 0.2492 | 0.2510 | 0.9265 | 100% |
| B1a | 0.1506 | 0.2492 | 0.2510 | 0.9265 | 100% |
| B1b | 0.1525 | 0.2499 | 0.2714 | 0.9409 | 100% |
| H1 | 0.05466 | 0.09183 | 0.1352 | 0.1168 | 100% |
| H2 | 0.05230 | 0.08667 | 0.1351 | 0.1136 | 100% |

**不能据此宣称 H2 整体优于基线。** H2 在多数历史调度上已失去有效绝对定位输出，且诊断中没有完成 PROBATION 恢复；其低有效集误差伴随严重可用性损失和样本选择。当前默认 H1/H2 不能作为历史连续回放已经通过工程验收的证据。NEES/覆盖率也是模型条件诊断，不是独立校准合格证明。

### 不可计算的实测指标

历史数据没有独立物理事件真值。正常误拒、异常漏收、物理隔离延迟、重新接纳延迟、物理事件后的误差恢复时间及未恢复物理事件数均为 **NA**；不能用旧 phase、测距缺失或健康状态自行构造 events。完整事件 CSV 表头保留，合成基准另行验证了指标和右删失实现。

主机行号替代 meas_id 只能验证离线去重逻辑，不能证明设备真实新鲜度；历史高度未经独立验证、设备完整计划调度未知。这里报告的是“全部重建候选回放调度有效率”，不是已证实的设备全计划有效率。该场历史数据已被检查，不是盲测或独立重复实验。

[历史完整 Markdown](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_verified/report.md) · [全部100行统计 CSV](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_verified/metrics.csv) · [历史四联图](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_verified/timeline.png) · [历史事件指标 NA 表](file:///home/xyhi/jrj/system/PaperB_RH0_Development/v1_hierarchical/results/historical_verified/event_metrics.csv)。

## 5. 复现与下一阶段边界

在 v1_hierarchical 目录运行，输出目录必须是新目录：

```bash
python3 -m pytest tests -q
python3 replay.py --source .. --format historical --output results/new_historical_run
python3 tests/run_synthetic_benchmark.py --output results/new_synthetic_run
```

Stage A 用 --format stage-a 和含 meas.csv/solve.csv 的采集目录；--truth、--events 仅进入回放完成后的评估器。多 boot 的未对齐设备时间不能拼成真实秒，适配器会拒绝，需先独立对齐或分段分析。CSV 适配不是 CRC/来源完整性验证，也没有真实 Stage A 板级采集验收结论。

下一阶段应先用独立连续运动数据、明确计划调度和人工操作真值验证可用性与误隔离/恢复，再决定参数或算法修订；不能用本轮已观察历史结果继续调参后冒充独立验证。本次没有修改或部署固件。
