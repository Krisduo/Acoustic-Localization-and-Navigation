# 真实声学测距 replay 与仿真对照实验方案

## 1. 目标与边界

使用 `experiments/real_data_replay/dataset` 中 P1–P5 的四基站静态测距数据，完成以下五类实验：

1. 真实测距数据的多基站 LS 定位；
2. acoustic-only EKF、门限与离群值剔除测试；
3. 各基站固定偏差、随机噪声和异常率统计；
4. 用真实误差分布替换动态仿真中的理想高斯测距噪声；
5. 仿真结果与五个真实静态点的对照验证。

本方案只覆盖 range-level 后端。数据中没有多通道原始音频、DOA、有效 peak、PSLR 或 SNR，
因此不得把结果表述为 GCC-PHAT、SRP-PHAT 或声场前端的真实数据验证。

本轮只形成方案，不执行实验、不生成结果目录。

## 2. 输入、公共约定与输出

### 2.1 固定输入

- 数据根目录：`experiments/real_data_replay/dataset/`
- 点位：`P1_static_replay` 至 `P5_static_replay`
- 每个点读取：`anchor_config.yaml`、`acoustic_log.csv`、`total_station_truth.csv`、
  `experiment_metadata.yaml`
- 全量辅助表：`acoustic_log_all_converted.csv`、`point_conversion_summary.csv`、
  `sound_speed_log.csv`、`system_pose_reported.csv`

### 2.2 公共约定

- 坐标统一使用 `software_world`，单位为米，anchor ID 使用文件中的 1–4，不改成 0–3。
- 距离字段必须区分物理测量值和算法输入值：`range_slant_m = TOF × 声速` 是三维传播斜距；
  `range_horizontal_m = sqrt(max(range_slant_m^2 - dz^2, 0))` 才是高度补偿后的二维 LS 水平距离。
  当前数据包为兼容旧接口仍保留 `range_meas`，但它等同于 `range_slant_m`，不能直接代表生产二维 LS 输入。
- 静态 replay 的聚合窗口固定从候选集 `{1.5, 2.0, 2.5, 3.0}` 秒中选择；2.5 秒作为基准值。
- 每个定位帧必须至少有 3 个不同基站，优先保留 4 基站帧。
- 始终保存每个基站原始测量时间，并统计一帧内 `max_anchor_time_span_s`。
- 原始 `range_valid` 不能视为无异常标签；离群判断必须由真值残差或无真值稳健规则另行产生。
- 禁止使用真值初始化 EKF；基准方案使用首个有效 LS 初始化。
- 数据拆分必须按连续时间块或完整轮询组进行，不能随机逐行拆分，避免重复测距值泄漏。
- P1–P5 真值只有两个端点且坐标恒定，只能作为静态真值使用。

### 2.3 建议输出根目录

后续执行统一写入：

```text
results/real_data_replay/current/real_static_range_study/<run_timestamp>/
```

至少包含：

- `manifest.json`：输入文件哈希、代码版本、参数和随机种子；
- `data_quality_by_point_anchor.csv`；
- `range_error_model.json`；
- `ls_window_sweep.csv`；
- `ekf_gate_sweep.csv`；
- `outlier_method_comparison.csv`；
- `simulation_real_comparison.csv`；
- `figures/`；
- `REPORT.md`。

## 3. 阶段 A：输入审计与可复现基线

### A1. 预检

对 P1–P5 分别调用现有输入检查逻辑，但先只产生审计结果，不进行定位。检查：

- 列名、数值类型、单位、anchor 映射和坐标系；
- timestamp 单调性、重复值、间隔分布和四基站轮询顺序；
- truth 与 acoustic 时间覆盖；
- 每个窗口候选值下，至少 3/4 个可用基站的帧比例；
- 空字段只允许出现在数据源未提供的 peak/PSLR/SNR/yaw 等字段；
- 非正、非有限或大于 50 m 的测距；
- 每点、每基站的记录数与有效率。

### A2. 聚合窗口选择

比较 1.5、2.0、2.5、3.0 秒，输出：

- 三基站及以上帧率；
- 四基站帧率；
- `max_anchor_time_span_s` 的中位数、95%分位数和最大值；
- LS 有效帧率、平均误差、95%误差。

选择规则：先保证三基站及以上帧率不低于 95%，再选时间跨度最小者；若某点无法达到，
在报告中单独说明，不通过增大到 3 秒以上来掩盖数据缺口。基准对照仍保留 2.5 秒结果。

### A3. 基线冻结

建立两个不做校正的基线：

- `LS_raw`：窗口聚合后的原始有效测距；
- `EKF_raw`：首个有效 LS 初始化，沿用现有 RangeEKF，记录所有 innovation 和拒绝原因。

验收条件：五个点都能生成结果；每个结果能追溯到 source line 和原始 timestamp；无真值初始化。

## 4. 阶段 B：多基站 LS 与离群值方法比较

### B1. LS 方法组

至少比较：

1. `LS_all`：所有可用基站；
2. `LS_leave_one_out`：四基站时依次删除一个基站，以最小稳健残差选择解；
3. `LS_Huber`：基于 range residual 的 Huber 加权；
4. `LS_calibrated`：仅减去训练集估计的基站固定偏差；
5. `LS_calibrated_robust`：固定偏差校正加稳健剔除。

离群规则不得使用当前帧真实位置。真值只用于离线标注和最终评分。可实现的无真值规则包括：

- 四基站 leave-one-out 后其余测距残差显著下降；
- 测距相对该基站滚动中位数发生不合理跳变；
- 与预测位置的 innovation 超过门限。

### B2. 指标

按点位和总体分别报告：

- 定位 MAE、RMSE、median、P90、P95、最大误差；
- 有效帧率和丢帧数；
- 大于 0.2、0.5、1.0 m 的定位异常率；
- 使用基站数分布；
- 被拒绝基站及原因分布；
- 计算耗时。

主结论以五个点“等权宏平均”为准，同时提供按帧加权结果，防止 P2 因记录较多主导总体结果。

## 5. 阶段 C：acoustic-only EKF、门限和离群剔除

### C1. 参数矩阵

在固定数据和固定窗口下进行：

- `range_sigma_m`：由阶段 D 的稳健噪声估计给出基准，并测试基准的 0.5、1、2 倍；
- `range_gate_m`：`0.10, 0.20, 0.30, 0.50, 1.00`；
- 预拟合一致性检查：开/关；
- position fallback：开/关；
- 偏差校正：开/关；
- 离群规则：无、leave-one-out、Huber/稳健规则。

### C2. 防止静态数据误导

由于五个点完全静止，EKF 很容易通过时间平滑得到看似更好的结果。除定位误差外必须报告：

- 收敛前 5 秒与收敛后结果；
- innovation 均值、标准差和超门限率；
- 接受/拒绝/回退比例；
- 首次有效输出时间；
- 离群发生后的恢复时间；
- EKF 相对同帧稳健 LS 的误差差值。

参数选择采用 leave-one-point-out：每次用 4 个点选择参数，在剩余 1 个点验证，循环 5 次。
不得在同一点的全部数据上调参后再宣称该点为独立验证结果。

### C3. 推荐判定规则

候选方案只有同时满足以下条件才视为优于基线：

- 五点宏平均 P95 定位误差下降；
- 最大误差或大于 0.5 m 的异常率不恶化；
- 有效帧率下降不超过 2 个百分点；
- 至少 4/5 个留一验证折上改善，而非只改善 P2。

## 6. 阶段 D：各基站真实误差模型

### D1. 统计口径

默认测距误差模型针对原始 TOF 斜距，令 `e_slant = range_slant_m - range_true_slant_m`。
如果后续确认生产二维 LS 使用高度补偿后的水平距，则另行统计
`e_horizontal = range_horizontal_m - range_true_horizontal_m`。两类误差不能混在同一模型中。
按 `point_id × anchor_id` 和 `anchor_id` 两层统计：

- 固定偏差：median 与截尾均值；
- 随机噪声：MAD 标准差 `1.4826 × MAD`、IQR、普通标准差；
- 尾部：P90/P95/P99 绝对误差和最大绝对误差；
- 异常率：`|e - median| > max(3 × robust_sigma, 0.10 m)`；
- 正/负异常率与异常幅度经验分布；
- 连续相同 `range_slant_m` 比例、游程长度和误差自相关；
- 声速与误差的相关性；
- point、anchor 以及 point×anchor 的方差贡献。

不要只用普通均值和标准差，因为 P1、P2、P3、P4、P5 均存在少量大误差。

### D2. 训练与验证

真实误差模型提供两种版本：

- `global_anchor_model`：每个基站一个偏差、稳健噪声和异常模型；
- `geometry_conditioned_model`：在样本量允许时，按真实距离或房间区域分箱。

采用 leave-one-point-out 检查模型是否能预测未见点位的误差分布。若几何条件模型不能稳定优于全局模型，
最终只保留更简单的 `global_anchor_model`。

## 7. 阶段 E：把真实误差分布接入仿真

### E1. 实现范围

后续 Codex 在 `dynamic_cart_sensors.py` 中新增可选噪声模型，保留当前 Gaussian 为默认值：

- `gaussian`：当前理想高斯模型；
- `real_empirical`：从训练集按 anchor 重采样中心化残差；
- `real_parametric`：anchor 固定偏差 + 稳健核心噪声 + 稀疏异常分量；
- 可选 `real_block_bootstrap`：按连续块抽样以保留重复值和短期相关性。

需要新增显式参数，例如：

```text
--acoustic-noise-model gaussian|real_empirical|real_parametric|real_block_bootstrap
--real-range-model <range_error_model.json>
--apply-anchor-bias
--empirical-block-length <N>
```

不得改写 `--acoustic-range-sigma-m` 的既有含义，也不得让默认仿真结果发生变化。

### E2. 防止数据泄漏

对每个待验证点 Pi：

1. 仅用其余四点拟合真实误差模型；
2. 用该模型在 Pi 真值位置生成仿真测距；
3. 与 Pi 的真实测距和定位结果比较；
4. 对五个点循环执行。

随机仿真每个条件至少使用 100 个固定种子重复；所有方法共享同一组种子。

### E3. 静态仿真支持

现有动态仿真只有 line/rectangle/s_curve。后续应新增 `static` 轨迹或独立静态对照入口，
允许传入 P1–P5 的精确坐标、真实 anchor 坐标、真实轮询间隔和对应记录时长。
静态对照不得用动态轨迹在点位附近近似。

## 8. 阶段 F：五个真实静态点的仿真对照

每个点比较以下数据源：

1. `SIM_gaussian`：原理想高斯；
2. `SIM_real_empirical_LOPO`：留一法训练的经验模型；
3. `SIM_real_parametric_LOPO`：留一法训练的参数模型；
4. `REAL_raw`：真实原始测距；
5. `REAL_calibrated_robust`：偏差校正与稳健处理后的真实测距。

### F1. 测距分布指标

- 每基站 bias、robust sigma、P95/P99、异常率；
- Wasserstein 距离或 KS 统计量；
- 连续相同值比例和误差自相关；
- 四基站误差相关矩阵。

### F2. 定位指标

- LS 与 EKF 的 MAE、RMSE、P95、最大误差和有效率；
- 定位误差 CDF；
- 每点估计散点与误差椭圆；
- 仿真与真实指标的绝对差和相对差。

### F3. 模型接受标准

真实误差模型相对 Gaussian 至少应满足：

- 五点宏平均的测距 P95、异常率和定位 P95 更接近真实数据；
- 5 个点中至少 4 个点的定位误差分布距离下降；
- 不依赖被验证点自身的数据；
- 固定种子重跑结果一致。

若未达到，不应强行替换默认 Gaussian；保留为可选模型，并在报告中记录失败原因。

## 9. 后续 Codex 的建议执行顺序

1. 新建结果目录和 manifest，运行阶段 A；
2. 冻结窗口与原始基线；
3. 实现独立的误差统计脚本及单元测试，完成阶段 D；
4. 完成 LS/离群方法比较；
5. 完成 EKF 参数矩阵和 leave-one-point-out 验证；
6. 为动态仿真增加可选真实误差模型与 `static` 轨迹，保持默认行为兼容；
7. 用固定种子执行五点留一仿真对照；
8. 汇总 CSV、图和 `REPORT.md`；
9. 运行既有 smoke test，确认旧 Gaussian 仿真没有回归。

## 10. 交付检查清单

- README 命令实际可运行，使用 `--acoustic-log`；
- 真实静态日志显式设置聚合窗口，不依赖 0.05 秒默认值；
- 所有统计区分 point、anchor 与总体宏平均；
- 所有调参使用留一验证；
- 无真值参与实时 estimator 输入或异常剔除；
- 仿真默认 Gaussian 行为保持不变；
- 结果可由 manifest、固定种子和输入哈希复现；
- 报告明确声明本研究是 range-level 验证，不是 GCC/SRP 波形级验证。
