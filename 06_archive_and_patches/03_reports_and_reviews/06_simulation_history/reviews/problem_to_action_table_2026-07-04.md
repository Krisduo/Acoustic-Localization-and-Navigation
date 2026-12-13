# 实验问题到解决动作映射表

| 现象 | 可能原因 | 需要检查的数据 | 推荐动作 | 是否需要重采 |
|---|---|---|---|---|
| range error 整体固定偏大 | TOF offset 未标定；声速错误；tag/anchor 声学中心偏移 | `range_error_by_anchor.csv`、`tof_offset_samples`、温湿度、anchor/tag 外参 | 用已知距离标定 offset；记录温湿度并修正声速 | 通常不必，若缺温湿度/外参则需要 |
| 某一个 anchor 长期偏大 | anchor 坐标错；anchor_id 映射错；该 anchor 硬件异常；NLOS | anchor_config、acoustic_log 中 anchor_id、单 anchor bias | 单独测该 anchor；核对 id；重新测 anchor 声学中心 | 可能需要 |
| 所有点越远误差越大 | 声速错误；采样率配置错；peak selection 随距离退化 | error vs distance、raw_tof_samples、sample_rate、temperature | 做距离 sweep；反算声速；检查采样率单位 | 可能需要 |
| 静态误差小、动态误差大 | timestamp 未同步；measurement delay；polling 时间跨度大 | `max_anchor_time_span_s`、`anchor_i_measurement_timestamp_s`、truth rate | 降低速度；提高 truth rate；记录每条 range timestamp；估计 delay | 通常需要补动态数据 |
| LS 好但 EKF 差 | EKF 初始化/速度/门控错误；R/Q 不合适；fallback 行为异常 | `ekf_vs_ls_debug.csv`、`replay_diagnostics.csv`、accepted/rejected | 先固定 LS；检查 EKF init；降低对 EKF 结论依赖 | 不一定 |
| EKF 好但 p95 没改善 | EKF 降低 mean 但长尾仍在；NLOS gate 不够稳 | summary p95/max、rejected ids、range residual | 重点优化 gating；报告里同时写 mean/p95/max | 不一定 |
| replay 报 truth 采样率低 | 全站仪采样太低；只记录停点 | input check report、truth timestamp 间隔 | 静态/停走式可接受；连续动态需提高到 5-10 Hz | 连续动态需要 |
| `max_anchor_time_span_s` 大 | 窗口聚合太宽；anchor 轮询慢；不同 anchor 异步 | replay results、anchor measurement timestamps | 缩小 group window；记录真实测量时刻；低速先测 | 可能需要 |
| `valid_anchor_count < 3` | dropout；range_valid 过低；窗口太小；某些 anchor 无日志 | acoustic_log、valid ratio、anchor_quality.csv | 检查硬件输出；增大窗口但观察 time span；修复掉线 anchor | 可能需要 |
| NLOS 时 error 爆炸 | 假峰被接受；gating 未拒绝；遮挡未标注 | pslr、peak_ratio、selected_peak_type、rejected ids | 标注 NLOS 场景；用 pslr/peak ratio 做门控；分 LOS/NLOS 汇报 | 建议重采有标注数据 |
| trajectory 图好看但 `range_error_by_anchor` 很差 | EKF/LS 平滑掩盖测距偏差；图尺度误导 | `range_error_by_anchor.csv`、summary、trajectory plot | 先修测距，不要先调滤波 | 通常需要补测距标定 |
| tracking5 结果很好但真实实验很差 | tracking5 是仿真 smoke；真实硬件/时间/外参未建模 | real replay、input check、真实 metadata | 不用 tracking5 解释真实精度；回到静态测距 | 需要真实数据 |
| `tof_doa_error_m` 和 `main_error_m` 名字混淆 | legacy compatibility 字段；主方法已切到 range_only | field dictionary、results columns、`main_method`、`raw_method` | tracking5 range_only 主线统一用 `main_error_m` / `selected_method_error_m` / `range_only_error_m` / `raw_error_m` | 不需要 |
| replay example 误差很小 | 示例数据过于理想；只验证接口可运行 | example replay summary、真实实验目录是否存在 | 不把 example 误差写成真实精度；等待真实全站仪闭环数据 | 需要真实数据 |
| dynamic_cart 误差很小 | 轻量误差注入仿真，不含完整声场/真实硬件误差 | run_config、summary、error source config | 只作为实验设计和 sanity 支撑，不写成硬件精度 | 需要真实数据验证 |
| 所有 anchor valid 但定位仍差 | anchor 几何差；坐标系错；单位错；外参错 | anchor layout、unit、truth coordinates | 画 anchor/target layout；复测坐标；检查单位 | 可能需要 |
| acoustic input check FAIL | 必要字段缺失、id 对不上、时间不重叠 | input_check_report.md | 先修 CSV/配置，不跑 replay | 不需要重采，除非原始日志缺失 |
| 温度变化后 bias 变化 | 声速随温度变化 | temperature/humidity、range bias 时间序列 | 加入声速标定；记录温湿度 | 建议补采标定数据 |
| 低速停走式好，连续动态差 | 真值频率/同步不足；动态延迟；转弯外参未补偿 | truth rate、yaw、delay、point_id | 增加 truth rate；记录 yaw；先做低速直线 | 可能需要 |
