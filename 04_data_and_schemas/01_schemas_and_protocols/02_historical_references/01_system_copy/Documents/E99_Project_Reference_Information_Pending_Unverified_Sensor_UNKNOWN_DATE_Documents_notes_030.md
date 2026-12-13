# Range level Health v0 执行冻结规范

版本 RH0 2026-10-12；计划截止 2026-11-15。冻结的是实现规则和评估协议，不是实验结论。尚未读取原始日志、运行算法或确认提升。依据：Notion任务“超声 + UWB定位融合算法文章撰写”，2026-10-11更新，https://app.notion.com/p/3df878767c0d8184a55be6262f456708。

## 1 范围与证据边界

已有数据类型：TOF、ranging、position。完整匹配滤波波形未导出；PSLR、峰宽、峰间距、首峰与主峰幅比、波形SNR全部【待补】，不进入RH0输入、训练、消融结果或创新实测证据。

RH0定义为每个物理Anchor每条测距链路的因果可靠性分数，不等于校准后的LoS概率，也不能独立证明NLoS。超声与UWB分别标定，不共享噪声尺度。没有UWB逐链路原始测距时，只验证超声range层；已有position不能冒充UWB range。TOF与由它换算的range是同一证据，禁止作为两条独立观测重复融合。

先完成range健康度到固定EKF的验证。具备同步IMU与外参后，另开固定ESKF实验块；不能把不同滤波器的差异归因于Health。所有方法共用同一块的状态模型、Q、初始化、Anchor几何、时间同步、传感器输入和评估窗口。

## 2 输入接口与预处理

必需字段：session_id、packet_id、sensor_type、physical_anchor_id、t_measure、t_arrival、range_m。TOF有则保留tof_s与换算参数；硬件valid、timeout、sequence字段有则直接使用，没有则记录“字段缺失”，不得编造。Anchor坐标、坐标系、车载传感器杆臂和ID映射属于固定配置。

ID核验以物理设备序列号或受控单Anchor遮挡为依据；BS1/BS3换位后不能沿用未验证的逻辑编号。P3四阶段边界不能依据算法输出反推；优先视频/操作记录/独立时间日志，无法恢复则排除该片段的监督分类与延迟评价，仅保留无标签探索分析。

range取硬件已输出的米制测距作为主输入；若只有TOF，必须先确认单程/往返协议、时间零点、声速与固定延迟再换算。相同offset校正在所有方法中应用，offset仅用训练集已知几何标定，盲测不得重新对齐。position只作已有系统参考或有来源可追溯的评估量，不进入Health，也不作为外部真值。

基本无效条件：非有限值、非正测距、越过设备说明/场景几何预先确定的物理范围、已标记timeout/invalid、重复包、时间倒序。乱序包丢弃并计数；v0不做回溯更新。时间戳按预先冻结的同步偏移转换到统一时钟。

## 3 标定与可计算特征

对每个sensor与Anchor，用训练集独立确认的无遮挡静态数据标定offset b_i与基础方差R0_i。e_i = range_i - true_geometric_range_i；b_i = median(e_i)；sigma0_i = max(1.4826 MAD(e_i-b_i), sigma_floor)。sigma_floor取设备分辨率对应标准差或重复实验已证实的测量下限，并写入配置；R0_i = sigma0_i²。没有真值/可靠LoS标定则不启用该Anchor的冻结模型；不能从混合遮挡数据自动选“最平稳段”当LoS。

训练集标定正常采样周期T_i = median(有效相邻t_measure差)，新鲜度限值为3T_i；对非周期链路必须提供协议期望周期，不从盲测估计。处理时刻t_k采用已同步的统一时钟。超过新鲜度限值不融合，不用旧range补当前测量。

RH0主模型仅用一个不重复计数的range异常特征：

u_i,k = abs((z_i,k-b_i) - (z_i,prev-b_i)) / [v_bound Δt + 3 sqrt(2) sigma0_i]。

prev为最后一条新鲜有效测距，不是最后一条被滤波器接受的测距。v_bound是由机器人运动上限/实验协议事先给出的传感器最大平移速度（含转动杆臂速度界），禁止从盲测真值估计。Δt>3T_i或首次到达时u未定义，走恢复规则。u=1代表超过运动界加3倍差分噪声界；这是工程阈值，不是统计显著性证明。

TOF离散双状态、持续偏差、状态切换频次可由已有数据进一步建模，但RH0不把“稳定”等同“准确”。稳定偏置可能u≈0而被漏检；这是必须报告的局限。硬件TOF状态字段必须经格式核验；没有状态字段则HMM从连续range证据推断，不假设日志自带状态。

可选innovation特征独立做消融：nu=z-b-h(x_minus)，S0=J P_minus Jᵀ+R0，q=nu²/S0，u_innov=sqrt(q)/3。所有同历元range都相对于同一个更新前状态计算；不得先更新某个Anchor再算另一个。分母永远用R0而非当前放大的R_eff，避免自我放宽。预测初始化失败时禁用innovation评分并记录原因。仅输出预测一致性证据，不称独立链路证据。

## 4 健康度与时间记忆

单帧分数g = exp[-0.5 max(0,u-1)²]。u≤1时g=1；异常增大时连续下降。首次/长缺测后g暂置0.5进入恢复，不能伪称健康。RH0主模型不加入innovation；RH0+I消融以u=max(u_range,u_innov)计算同一个g，避免重复相乘放大相关证据。

时间记忆：H_k = g_k + (H_prev-g_k) exp(-Δt/tau)，下降用tau_down=2T_i，上升用tau_up=10T_i。初始H=0.5。所有常数为冻结工程默认值，未经实验优化或概率校准。缺测时不计算g，H保持最后值但available=false；不得把无观测写成NLoS证据。长缺测>3T_i后H重新置0.5。

RH0的H只是有界可靠性指标。HMM另行实现两状态GOOD/DEGRADED，状态语义为测距可靠/退化，不能在没有链路真值时命名为LoS/NLoS。输入与RH0一致，采用y=log(1+u)的一维高斯发射；训练集确定发射参数与转移率，方差下限0.01。GOOD固定为较低发射均值的状态，禁止按盲测定位误差交换标签。

HMM按真实时间间隔传播：A(Δt)=exp(Q_HMM Δt)，Q_HMM由训练数据拟合，率范围[1/(1000T_i),1/T_i]；多条独立训练序列分开初始化，不跨session连接。在线只forward filtering，不用Viterbi全序列路径或后向平滑。H_HMM=P(GOOD|截至当前的观测)，仍非经验证的LoS概率。缺测只传播先验，available=false；长缺测执行同一恢复协议。发射、转移拟合失败或状态不可分离须报失败，不能用测试结果手工补模型。

## 5 测量方差与隔离规则

标量range观测模型h_i(x)=传感器位置到Anchor的欧氏距离；固定b_i在观测侧扣除。各链路R_eff,i = R0_i min[25, 1/max(H_i,0.2)²]，单位m²。默认range之间对角R是工程近似；同步误差/声速误差可能导致相关性，后续应检验，不能宣称得到真实完整协方差。

H≤0.2且有异常新鲜观测持续至少2T_i、至少两包：进入ISOLATED，删除该观测行与对应R行列；不以无限方差、零测距或旧数据替代。连续条件被H>0.2打断时清空异常计时。硬件无效直接不融合，独立记录INVALID/MISSING，不自动标注NLoS。

恢复须有H≥0.6且连续g≥0.8的新鲜有效观测持续5T_i、至少三包；任一条件中断则恢复计时归零。ISOLATED期间持续读入原始range并更新Health，不能因停止融合而停止检测。达到恢复条件后先进入RECOVERING并以25R0融合5T_i，期间g<0.8则返回ISOLATED；通过后ACTIVE并使用动态R。首次启动/长缺测返回也走RECOVERING，H=0.5，满足连续g≥0.8持续5T_i且至少三包后才ACTIVE；启动期间新鲜量以25R0融合。首次u未定义的包不计入良好连续计数。

硬件无效/短缺测时保留隔离锁存与Health，恢复连续计时归零；长缺测返回恢复流程，原隔离锁存必须先满足H≥0.6的恢复条件才能进入RECOVERING。所有方法使用相同硬件有效性、新鲜度与可用性规则。

## 6 缺测与几何退化

valid_mask表示本历元新鲜硬件有效；use_mask表示方法实际融合；两个mask分开保存。所有range缺失时只预测，P按同一个Q增长，不做伪更新。部分range可在已有动态滤波器中更新可观测方向；不能因不足三条就一概认为EKF无法更新。

若需range-only初始位置：固定已知高度的2D问题，至少3个非共线Anchor；自由3D至少4个几何不退化Anchor。对所有方法采用同一初始化时段和算法，记录启动延迟；不使用测试真值初始化。观测Jacobian数值秩容限与几何条件数阈值在训练/开发期冻结。长期失去观测或P_pos最大特征值超过(1 m)²时输出DEGRADED，同时保留预测数值、P和失效时长；1 m是任务默认验收限，可在盲测前一次修改并留版本。不得删除这些时段制造好看的误差。

输出日志：时间、session、sensor、physical_anchor、z、b、u、g、H、R0、R_eff、state、valid_mask、use_mask、reason、nu、S0、预测/后验位置与P、真值可用标志。拒绝原因至少区分missing、timeout、stale、invalid、duplicate、out_of_order、health_isolation、innovation_rejection、geometry_degraded。

## 7 数据边界与冻结清单

训练：按完整session/采集轮次分组，完成offset、R0、采样周期和HMM拟合；几何真值仅用于离线标定/评价。开发：选择并核验v_bound、所有门限、Q、Huber参数和恢复时间；不跨切分计算滑动特征。盲测：完整未接触session，包含独立无遮挡、受控遮挡、掉线恢复和换位场景。Session C只有此前未用于看曲线、调参、挑模型时才算盲测，否则另采Session D。

随机按帧划分禁止。序列边界清空Health/HMM/历史range；允许开发阶段规定固定warm-up，但最终评价窗口不得因方法表现改变。P3边界不明片段不能充当监督标签；弱/部分遮挡标成独立类或UNKNOWN，不能硬映射LoS/NLoS。特征缺失不填0冒充测量；缺测率单独报告。

冻结物：数据文件哈希、split_manifest、Anchor映射/坐标、协议/声速配置、训练标定、全部方法参数、代码commit、评估时间窗、真值来源与精度、标签来源、随机种子、失败/重置规则。盲测看过后修改任何项目，结果降为开发结果并新增盲测。

## 8 同数据对照与消融矩阵

所有行使用同一原始数据、相同必需硬件筛选、同一求解器与评估网格。位置误差对所有方法在同一有外部真值的窗口计算；缺输出计失败并单列，禁止方法各取接受的“好帧”。每一新增方法保持上游标定相同。

| ID | 方法 | range证据 | 时间记忆 | innovation用于决策 | 方差策略 | Health隔离 |
|---|---|---|---|---|---|---|
| B0 | 固定门控 | u≤1接受 | 无 | 无 | R0 | 无 |
| B1 | innovation gating | 无 | 无 | q≤9接受 | R0 | 无 |
| B2 | Huber | 无 | 无 | a=abs(nu)/sqrt(S0), w=min(1,1.345/max(a,1e-12)) | R0/w | 无 |
| A0 | Range单帧 | g | 无 H=g | 无 | 动态R | 无 |
| A1 | RH0软权重 | g | 非对称EMA | 无 | 动态R | 无 |
| A2 | RH0冻结主模型 | g | 非对称EMA | 无 | 动态R | 有 |
| A3 | RH0仅隔离 | g | 非对称EMA | 无 | 接受量R0 | 有 |
| A4 | RH0加innovation | max(u,u_innov) | 非对称EMA | 有 | 动态R | 有 |
| H0 | HMM TOF软权重 | 同一u | HMM forward | 无 | 动态R | 无 |
| H1 | HMM TOF完整 | 同一u | HMM forward | 无 | 动态R | 有 |
| W0 | 波形增强 | PSLR等【待补】 | 待冻结 | 待冻结 | 待冻结 | 待冻结 |

B0的门控是即时的，不采用RH0隔离锁存；B1的9为一维平方标准化innovation门限，是默认工程选值而非验证过的最优值；B2在同一预测上计算一次权重，禁止额外迭代求解器。其R0/w为此项目定义的鲁棒EKF近似，不声称精确求解Huber MAP。B0/B1/B2均保留共同缺测与启动规则，但不应用Health状态机。

A0→A1检验时间记忆；A1→A2检验隔离；A2→A3检验软协方差；A2→A4检验innovation辅助；A1→H0和A2→H1检验HMM相对普通记忆的增量。W0整行未执行，不给数值或显著性。定位器固定EKF为首块；ESKF扩展时整块重复，不能只给新方法换ESKF。

## 9 结果表格模板

所有空值填“待运行”；无法评价填“N/A并写原因”，不用0。单位位置/测距m，延迟s，率%。

| split/session | 场景 | 方法 | 总评估帧 | 有输出率 | Mean | Median | RMSE | P95 | Max | 失败时长 | 隔离率 | 错隔离率 | 恢复延迟 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 盲测 待确认 | 待标注 | B0至H1逐行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 |

定位误差用同步外部真值与共同坐标系。若仅静态已知点位，只报静态定位结果；动态GT【待补】。隔离率分母为新鲜有效range条数；错隔离率分母为独立标注的可靠range条数；恢复延迟由独立恢复事件到重新ACTIVE，未恢复记右删失并报告数量。可用率和接受率分别报告，不能混为一项。

| session/物理Anchor | 标签来源 | 正负样本数 | Precision | Recall | F1 | ROC AUC | PR AUC | 检测延迟 | 可靠range误拒率 | 异常range漏收率 |
|---|---|---|---|---|---|---|---|---|---|---|
| 待核验 | 视频/操作记录/独立证据 | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 | 待补 |

正类必须写明“受控声路遮挡”或“独立定义的测距异常”；二者不可互换。异常range离线标签可由abs(range-b-几何真值)>预注册容差构成，但不直接代表NLoS。NLoS分类若无独立标签，上表全部N/A。评估连续分数用1-H，阈值分类用冻结阈值；一类场景不报AUC。按session和Anchor分层，报告macro与样本加权值。

| 对照 | 共同数据窗口 | ΔRMSE | ΔP95 | Δ可用率 | Δ错隔离率 | 95%区间 | 独立session数 | 解释 |
|---|---|---|---|---|---|---|---|---|
| A1对A0 时间记忆 | 待冻结 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待补 | 待运行 |
| A2对A1 隔离 | 待冻结 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待补 | 待运行 |
| H1对A2 HMM增量 | 待冻结 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待运行 | 待补 | 待运行 |

差值统一为新方法减参照，误差负值表示改善。以独立session为统计单位做配对区间/重采样；session不足时只做描述，不把大量相关帧当独立样本证明显著性。定位误差与覆盖率必须联合比较，必要时开发集预先固定匹配接受率对照。

## 10 论文允许表述与禁止越界

当前可写：本研究定义了基于现有TOF派生测距序列的因果链路可靠性指标，通过时间记忆调节测量权重与隔离逻辑。其在线性能与各模块贡献将通过相同数据及相同滤波配置的对照和消融检验。

英文方法表述：We define a causal range-level reliability score from TOF-derived ranging sequences and use it to regulate measurement weighting and link isolation. The score represents operational measurement reliability rather than a calibrated probability of line-of-sight propagation.

有结果后填写：Under the same solver and evaluation window, [method] changed RMSE from [x] to [y] m and P95 from [a] to [b] m, with output availability of [c]% and a false-isolation rate of [d]%. These results apply to [specified sessions and conditions].

禁止：已提取/实测PSLR等波形特征；波形证据驱动已得到验证；H等于LoS概率；HMM状态已证明为真实传播路径；无外部动态GT却声称动态厘米精度；仅提高R即可消除NLoS偏差；训练/开发集提升称跨场景泛化；用接受帧子集降低误差却声称整体性能改善；无同步UWB/IMU数据却声称完成超声UWBIMU融合；未运行对照就写优于Huber或innovation gating。

稳定NLoS偏置不一定触发RH0，增大R也不估计偏置。预测误差、运动上限失配、同步误差、声速变化和几何退化都可能引起健康度下降；需分层对照排查，不能全部解释为多径。当前论文主线宜称“TOF序列可靠性与时间记忆辅助鲁棒定位”；波形增强待导出和验证后再升级措辞。

## 11 执行顺序与完成判据

10月12至18日：核验ID、单位/协议、时钟、P3边界、划分清单和标定；未通过的片段从监督评价排除。10月19至25日：实现RH0及B0/B1/B2，保存逐帧原因与共同窗口结果。10月26至11月1日：完成A0至H1消融与开发集冻结；波形若仍未导出继续标待补。11月2至8日：真正未接触session盲测、失败分析和结果表。11月9至15日：写作并逐句绑定证据；动态真值或波形不足则收缩结论，不填假结果。

完成条件：可重放原始range、全部参数可追溯、缺测/恢复状态可查、对照同窗、盲测未泄漏、错误和可用率同时报告。此文档未修改Notion任务状态，也未证明算法已运行。

技术核验参考：robot_localization官方文档说明Mahalanobis rejection门限及测量方差设置，https://github.com/cra-ros-pkg/robot_localization/blob/rolling-devel/doc/state_estimation_nodes.rst 。本文件的Health公式、默认门限与状态机为项目提出的待验证设计，并非该文档结论。
