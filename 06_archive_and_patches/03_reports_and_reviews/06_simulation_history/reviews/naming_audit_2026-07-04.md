# 命名审查报告

本文档只做一件事：告诉人工读代码的人，哪些名字容易误导，哪些名字必须保留，哪些名字可以作为更清晰的 canonical alias 新增。

## 1. 命名风险总表

| 当前变量/字段 | 风险 | 推荐解释 | 建议处理 |
|---|---|---|---|
| `tof_doa_error_m` | 名字最容易误导 | tracking5 里它是历史兼容字段，当前值等于主结果误差 | 保留，但在代码和文档中注明不是固定 TOF+DOA 主结果 |
| `error_tof_doa_m` | 与 `tof_doa_error_m` 重复，且像是融合专用误差 | 旧 CSV 里的兼容别名 | 保留，不要直接删除 |
| `fusion_error_m` | 看上去像“真正融合误差” | 旧脚本兼容字段 | 保留，只作为历史字段 |
| `raw_error_m` | 容易让人误以为是未处理噪声 | 当前主方法的实际输出误差 | 保留，但应和 `main_error_m` 一起看 |
| `raw_method` | 名字过短，不知道是“原始数据”还是“主方法” | 实际落地分支 | 保留，并在注释中强调是 chosen branch |
| `main_method` | 容易被误读成“最终输出值” | 请求的主策略 | 保留，但应和 `raw_method` 区分 |
| `x_est_raw` / `y_est_raw` | 名字可能被误认为原始观测而不是定位结果 | 当前主方法的 2D 输出 | 保留，并把 `main_method` 写在同一行附近 |
| `x_est_tof_doa` / `y_est_tof_doa` | 过度暗示它一定是 TOF+DOA | 旧名字的主结果位置别名 | 保留，只作为兼容字段 |
| `accepted_update` | 不知道是谁接受更新 | EKF 是否接受当前帧更新 | 保留，最好和 `ekf_rejected_reason` 一起看 |
| `ekf_rejected_reason` | 容易被误读成 anchor 拒绝原因 | EKF 自身拒绝更新的原因 | 保留，语义清晰 |
| `valid_anchor_count` | 不知道是 TOF、DOA 还是综合有效 | TOF 和 DOA 同时通过门控的 anchor 数 | 保留，不要拿它替代 `valid_range_anchor_count` |
| `valid_range_anchor_count` | 名字较清晰，但容易被忽略 | range 门控通过的 anchor 数 | 保留，作为 tracking5 主指标之一 |
| `valid_doa_anchor_count` | 名字较清晰，但容易被忽略 | DOA 门控通过的 anchor 数 | 保留 |
| `range_error_mean_m` | 很多人会把它当定位误差 | 模组级测距误差均值 | 保留，但在文档里明确它不是位置误差 |
| `range_abs_error_mean_m` | 可能和 `range_error_mean_m` 混淆 | 测距绝对误差均值 | 保留 |
| `range_rmse_m` | 容易与定位 RMSE 混淆 | 测距 RMSE | 保留 |
| `timestamp` | 在 replay / 动态仿真中语义不同 | 输出帧时刻 | 保留，但在 replay 里要和 `frame_output_timestamp_s` 一起读 |

必须重点记住的是：`tof_doa_error_m` 在当前 tracking5 中不是一个足够可靠的语义名字，尤其在 `main_method=range_only` 时，它不能被解释为 TOF+DOA 融合主结果。

## 2. 建议保留的 legacy fields

下面这些字段建议长期保留，不要为了“统一命名”直接删掉：

- `tof_doa_error_m`
- `error_tof_doa_m`
- `fusion_error_m`
- `raw_error_m`
- `x_est_tof_doa` / `y_est_tof_doa`
- `timestamp`（replay / dynamic_cart 历史 CSV 中已大量使用）

保留原因：

- 这些字段已经进入历史 results.csv、summary.csv、分析脚本和日报。
- 直接改名会破坏旧目录的可追溯性，也会让批量分析脚本出现空列。
- 兼容字段的存在，允许我们在不改变数值结果的前提下逐步引入更清晰的 canonical alias。

## 3. 建议新增的 canonical fields

如果安全，建议保留并推广这些更清晰的字段：

- `selected_method_name`
- `selected_method_error_m`
- `main_estimator_name`
- `main_error_m`

推荐关系如下：

- `main_method`：请求策略。
- `raw_method`：实际落地分支。
- `selected_method_name`：最终被选中的分支名，通常等于 `raw_method`。
- `main_estimator_name`：当前主结果的策略标签，可与 `main_method` 对齐。
- `main_error_m`：当前主结果误差，建议作为未来主读写字段。
- `selected_method_error_m`：与 `main_error_m` 等价的别名，方便分析脚本迁移。

如果不新增 canonical 字段，后续读代码的人会继续被 `tof_doa_error_m` 误导，因此本仓库当前更适合保留 legacy 字段，同时新增 canonical alias。

## 4. 不建议直接改名的字段

以下字段不建议直接改名：

- `tof_doa_error_m`
- `error_tof_doa_m`
- `fusion_error_m`
- `timestamp`
- `raw_error_m`
- `x_est_raw` / `y_est_raw`
- `accepted_update`
- `ekf_rejected_reason`
- `valid_anchor_count`

原因很简单：

1. 它们已经写入大量 CSV。
2. 相关分析脚本、日报、README 里已经引用。
3. 直接改名会让旧实验目录难以复现。

正确做法是：保留旧字段，加上清楚的注释和新的 canonical alias，再慢慢把人工读代码的默认入口迁移过去。
