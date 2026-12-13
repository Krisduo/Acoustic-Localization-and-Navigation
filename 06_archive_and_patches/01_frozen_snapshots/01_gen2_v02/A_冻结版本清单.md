# v0.2工程归档冻结版本清单

归档状态：`ARCHIVED_DEVELOPMENT_CANDIDATE`

该状态只表示本目录保存了可校验、可重放的Site A开发候选版本，不表示算法已通过独立验证，也不等于`VALIDATED`。

## 归档边界

- 原始数据、项目根目录、`v0_1/`、`v0_2/`及固件均保持只读；本轮新增内容仅位于`V02_Archive_Freeze/`。
- `快照/`保留运行M0–M5所需的Python源码、配置、派生帧、上游结果和测试。
- `结果快照/`保存六方法逐帧、逐点、风险覆盖率、M5逐站诊断和P8 LOO候选追踪。
- `数据索引/`保存原始数据哈希表、组帧质量和假设证据登记；原始CSV不复制、不改写。
- `A_参数冻结表.csv`固定本次实际运行值，包含Q90/Q99.5、`lambda=9`、状态机、LOO、几何、组帧和声速规则。
- `A_数据与代码哈希.csv`登记快照代码、配置、派生输入、评估结果及三个正式原始文件的SHA256。
- `文件SHA256清单.csv`和`SHA256校验清单.txt`覆盖归档内全部其他新文件；两份清单为避免自引用，不登记自身哈希。

## 代码快照

核心执行链为：

1. `快照/frame_builder.py`：从旧场地主机日志重建候选周期；
2. `快照/run_ablation.py`：M0–M3、公用标定和评价；
3. `快照/v0_1/run_v0_1.py`：M4；
4. `快照/v0_2/run_v0_2.py`：M5及六方法汇总；
5. `快照/replay_core.py`：六方法共用的二维加权求解器与几何判据。

v0.2在线判决的实际入口为`replay_m5`；LOO归因在`assess_attribution`；Health预计算与状态提交分别在`range_health_v0_2.py`和`health_state_machine_v0_2.py`。快照没有增加或修改任何判决分支。

## 数据与划分

- 正式数据源：`Indoor_Localization_Organized_20261027/Indoor_Localization_Organized/E01_Static_9Point/`。
- 原始TOF 5,191行；主机顺序重建1,505个候选周期，其中1,014个严格完整，1,190个可用于开发回放。
- 六方法共同评价分母为1,161个候选机会。
- P1–P4（493个机会）用于开发标定；P5–P9（668个机会）标为`DEVELOPMENT_HOLDOUT_NOT_BLIND`。由于同一历史session已被反复查看，二者都属于Site A开发结果，不是独立盲测。
- 旧数据没有设备`boot_id`、设备`measurement_id`或设备采样时间戳；`RCxxxxxx`只是主机日志顺序重建ID。

## 六方法结果和指标定义

归档结果为：M0 Raw、M1 Fixed Gate、M2 Health Soft、M3 Health Full v0、M4 v0.1、M5 v0.2。全部方法使用相同候选机会、坐标、标定与基础WLS。

- `measurement_outputs`：产生当帧新测量位置的机会数；M5没有把预测或旧位置计为输出。
- 输出率：`measurement_outputs / opportunities`。
- RMSE、Median、P95、P99、Max：只在该方法实际有效输出上计算。
- 风险率：误差超过固定分档阈值的输出数除以全部1,161个机会；无解帧不从分母删除。
- 共同有效误差：只用于配对比较，不能替代全机会覆盖率和错误输出风险。

M5归档结果为869/1,161（74.85%），RMSE 0.0544 m，Max 0.1453 m；这是Site A开发集结果。

## 声速、坐标和组帧证据等级

| 项目 | 实际处理 | 证据等级 |
|---|---|---|
| Anchor坐标 | BS1 `(-9.92,6.72,1.098)`；BS2 `(0,6.72,1.087)`；BS3 `(0,0,1.126)`；BS4 `(-9.92,0,1.112)` m | 已由回放源码证明；高度未独立复测 |
| Tag高度 | `tag_z_m=0`，采用三维斜距预测二维位置 | 已由配置/源码证明；物理声学中心高度缺少独立证据 |
| 声速 | 每个TOF使用其主机时间之前最近一次该Anchor声速报告；首份报告前340 m/s | 已由组帧源码证明；不是设备采样时刻声速 |
| 周期身份 | 仅将满足时序门的主机顺序`0→1→2→3`称为严格完整 | 已由源码和数据验证；不是设备原子周期 |
| 时序门 | 相邻Anchor不超过0.75 s，完整周期不超过1.80 s | P1–P4开发值，不是硬件协议真值 |

## Git状态

`/home/xyhi/jrj/system`和`PaperB_RH0_Development`均不是Git仓库，`git rev-parse`返回`fatal: not a git repository`。因此本归档没有Git commit，未虚构commit；版本身份由本目录哈希清单定义。
