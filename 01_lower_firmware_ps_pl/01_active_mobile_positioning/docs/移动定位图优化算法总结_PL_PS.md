# 移动定位项目图优化算法总结：PL 与 PS

整理日期：2026-10-10。依据当前工作区 `system_mobile_positioning` 的 RTL、节点端 C 源码、Vivado Block Design 和仿真源码整理。

## 1. 总体结论

当前移动定位采用「PS 预处理传感器数据 + PL 求解滑动窗口图优化」的分工。优化变量是连续时刻的二维位置，观测包括 IMU 积分速度、超声水平距离和 UWB 水平距离。

PS 管理最多 30 帧的数据窗口、基站坐标、有效标志和测距时间，将数据经 AXI-Lite 写入 PL；PL 构建近似 Hessian 和梯度，采用块三对角 Thomas 方法求解位置增量，迭代后返回窗口最后一个位置。

源码称算法为 Levenberg–Marquardt（LM）。从状态机看，当前使用固定对角阻尼，没有目标函数下降检测、试探步回退或自适应调整阻尼。因此，更准确的描述是：**带固定 LM 阻尼和步长限制的滑动窗口非线性最小二乘优化**。

平台为 Zynq-7000 `xc7z010clg400-1`，PS 使用 Cortex-A9 standalone BSP。Block Design 记录 Vivado 2023.2.2，应用模板路径指向 Vitis 2023.2；没有据此确认当前安装工具版本。图优化连接外部 `sys_clk`，XDC 约束周期为 20 ns，即设计约束为 50 MHz。

## 2. 数据流与软硬件分工

```mermaid
flowchart TD
    A[IMU / UWB 串口 CSV] --> B[PS：前向加速度零偏校准、航向变换、速度积分]
    A --> C[PS：UWB 基站匹配与斜距投影]
    D[PL：超声采样与 BRAM] --> E[PS：ToF 提取、声速换算与斜距投影]
    F[服务组基站坐标与入网后时间同步] --> G[PS：定位使能与参数配置]
    B --> H[PS：30 帧环形窗口]
    C --> H
    E --> H
    G --> H
    H --> I[AXI-Lite：观测、有效位、超声相对时间]
    I --> J[PL：Hessian / 梯度构建]
    J --> K[PL：块三对角前向消元与回代]
    K --> L[PL：步长限制、位置更新与终止判断]
    L -->|继续迭代| J
    L --> M[PS：读取窗口末位置、LoRa 上报]
```

| 工作 | PS 实现 | PL 实现 |
| --- | --- | --- |
| IMU 处理 | CSV 解析、零偏估计、航向变换、梯形积分得到 vx/vy | 使用速度构建相邻位置约束 |
| 超声处理 | BRAM 波形处理得到 ToF，按基站声速转距离，投影为水平距离 | 根据相对测量时间插值位置，构建距离约束 |
| UWB 处理 | CSV 距离列映射到服务组基站，斜距转水平距离 | 构建当前节点距离约束，执行残差门限筛选 |
| 窗口管理 | 30 帧环形观测缓存，按时间顺序提交 | 工作窗口、64 槽历史位置缓存与热启动 |
| 优化计算 | 配置参数并启动硬件 | 构建 H/g、块求解、增量更新、终止 |
| 结果输出 | 轮询完成，定点转浮点，LoRa 上报 | 返回最后一个节点的 x/y 与迭代次数 |

PS 当前没有执行完整的多帧图优化，也没有把原始加速度、角速度和姿态作为 PL 优化变量。

## 3. 图模型与目标函数

### 3.1 节点与窗口

第 i 个节点为：

\[
\mathbf p_i=[x_i,y_i]^T
\]

窗口长度 W 最大为 30，待优化位置变量最多为 60 个标量。PS 每次收到有效的 IMU CSV 行就新建一帧，设计采样周期为 0.02 s、约 50 Hz，满窗口覆盖约 0.6 s；首末节点的间隔为 29×0.02=0.58 s。

基站位置为已知量，不参加优化。超声和 UWB 各支持 4 个基站槽位。节点高度用于 PS 的距离投影，PL 求解二维位置。

### 3.2 IMU 速度因子

PS 先计算世界坐标系速度 \(\mathbf v_i\)，PL 使用：

\[
\mathbf r_i^v=\frac{\mathbf p_i-\mathbf p_{i-1}}{\Delta t}-\mathbf v_i
\]

对两个节点的 Jacobian 分别为 \(I/\Delta t\)、\(-I/\Delta t\)。这使速度约束同时贡献到两个对角块、相邻非对角块及两侧梯度。

窗口首节点的前一位置在 PL 中作为固定值：最初使用配置初值，后续尝试从历史位置缓存读取。它提供窗口边界上的运动约束。源码未实现对移出窗口的全部观测进行 Schur 边缘化，也未保留完整边缘化先验。

### 3.3 超声距离因子：异步观测插值

PS 保存超声测距对应的本地时间戳。提交时，计算它相对前一个 IMU 节点的时间差并截断到区间内。PL 使用固定 `inv_dt` 计算：

\[
\alpha_{i,a}=\operatorname{clip}(t_{rel,i,a}/\Delta t,0,1)
\]

\[
\mathbf p_{us}=(1-\alpha)\mathbf p_{i-1}+\alpha\mathbf p_i
\]

\[
r_{i,a}^{us}=\|\mathbf p_{us}-\mathbf b_a^{us}\|-d_{i,a}^{us}
\]

令 \(\mathbf u=(\mathbf p_{us}-\mathbf b)/\|\mathbf p_{us}-\mathbf b\|\)，则两侧 Jacobian 为 \(\alpha\mathbf u^T\) 与 \((1-\alpha)\mathbf u^T\)。超声因子通常也连接相邻两个节点。

这是当前实现处理异步测距的主要机制。实际 PS 将超声写入「最新帧」，没有在历史窗口中搜索其所属时间区间；测距处理较晚或时间不落在最新区间时，截断可能使插值退化到端点。BRAM 测距路径记录的是 PS 处理时的 `timestamp_now_us()`，没有在此路径中读取独立的硬件采样事件时间戳。

窗口首节点在 PL 中直接使用 `dt_default` 作为相对时间，意图使观测落到首节点。由于定点量化，`dt_default × inv_dt` 不保证恰好等于 1。

### 3.4 UWB 距离因子

\[
r_{i,a}^{uwb}=\|\mathbf p_i-\mathbf b_a^{uwb}\|-d_{i,a}^{uwb}
\]

UWB 只约束当前节点，没有单独的测距时间插值。PL 在计算 Jacobian 前筛选观测：

- 预测距离与观测距离之差绝对值超过约 0.65 m，跳过该因子。
- 与同基站上一已接纳节点的残差差值超过约 0.45 m，跳过该因子。

残差历史在构建窗口首节点时清零，因此这项筛选主要沿一次窗口构建过程比较；它比较的是残差变化，不是原始测距变化。超声路径没有同样的残差门限，当前也未见 Huber/Cauchy 等连续鲁棒核。

### 3.5 加权目标及权重语义

模型可概括为：

\[
F(P)=\sum_i\|w_v\mathbf r_i^v\|^2+
\sum_{i,a\in valid}\left(w_{us}r_{i,a}^{us}\right)^2+
\sum_{i,a\in valid,accepted}\left(w_{uwb}r_{i,a}^{uwb}\right)^2
\]

RTL 直接把配置值乘到残差和 Jacobian 上。虽然寄存器、端口名包含 `sigma`、`inv_var`，实际输入语义是**残差缩放系数**，大于零的值越大，对应观测影响越强；在忽略量化时，相应信息权重与该值的平方成正比。

如果按标准加权最小二乘解释，残差缩放系数通常对应标准差的倒数。当前项目并未展示这些参数来自噪声统计标定的证据，不能直接将它们描述为测得的标准差。

## 4. PL：优化计算与硬件组织

### 4.1 模块

| 模块 | 职责 |
| --- | --- |
| `img_opt_top.v` | AXI-Lite 地址解码、参数与观测存储、BRAM 加载打包、启动、结果和状态回写、中断输出 |
| `img_opt_core.v` | 位置初始化、历史热启动、逐节点组装 H/g、Thomas 求解调度、步长限制、更新、迭代控制 |
| `hessian_builder.v` | 对单节点依次处理速度、4 路超声和4 路 UWB；输出当前/前节点 Hessian、相邻块和梯度 |
| `mat2x2_ops.v` / `solve2x2_vec` | 解 2×2 线性方程；用行列式与 Newton–Raphson 倒数迭代替代直接除法；小行列式时追加对角项 |
| `sqrt_newton.v` | 实际采用二进制逐位平方根算法，默认18步；模块名保留了 Newton 字样 |
| `q16_mul_pipe.v` | 24×24→48 位乘法流水，主要数据通路右移12位并舍入 |
| `ram_sync_dp.v` | 同步存储位置、矩阵块、梯度、消元中间量、增量及历史结果 |

硬件主要按「节点→因子→算术步骤」顺序处理，复用乘法器和求解器，插入同步 RAM 读取等待与乘法流水等待。状态机组织计算顺序，不应将其描述为所有节点、所有观测同时并行计算。

### 4.2 块三对角结构与 Thomas 求解

每个因子最多关联当前及前一个位置节点，因此近似 Hessian 具有2×2块三对角结构：

\[
H=\begin{bmatrix}
D_0&U_0&0&\cdots\\
U_0^T&D_1&U_1&\cdots\\
0&U_1^T&D_2&\cdots\\
\vdots&\vdots&\vdots&\ddots
\end{bmatrix}
\]

在每个节点对角块上追加固定阻尼后，求解 \(H\Delta P=-g\)。概念上的前向消元为：

\[
A_0=D_0,\quad b_0=-g_0
\]

\[
A_i=D_i-U_{i-1}^TC_{i-1},\quad b_i=-g_i-U_{i-1}^Td_{i-1}
\]

\[
C_i=A_i^{-1}U_i,\quad d_i=A_i^{-1}b_i
\]

回代为：

\[
\Delta p_{W-1}=d_{W-1},\quad \Delta p_i=d_i-C_i\Delta p_{i+1}
\]

RTL 没有显式构建整张稠密矩阵。每个节点通过一个2×2求解器分别解梯度右端和上三角块的两列，将 `Cp`、`Dp` 存入 RAM，再反向回代。对固定状态维度和固定基站数，单次迭代的运算与存储规模随 W 近似线性增长。

### 4.3 初始化、更新与停止

流程为：`初始化/历史热启动 → 构建H/g → 前向消元 → 回代 → 限制增量并更新 → 停止判断 → 保存历史/输出`。

- 已有节点尝试复用历史优化位置，新节点通过前节点位置加速度观测 `v×dt` 外推。
- 单轴增量先限制在 `±max_step`，再对二维增量长度执行缩放限制。
- 每轮记录窗口最大步长平方，与 `stop_step2` 比较；或达到 `max_iter` 时结束。
- 完成后保存窗口位置到64槽历史 RAM，对 PS 仅输出窗口最后一个节点位置。

主求解器有 `ok` 输出，但 `img_opt_core` 只连接该信号，没有据此控制失败退出或向 PS 上报求解失败。

### 4.4 数值格式：要按数据通路分别理解

当前源码的 Q16.16 注释没有全面更新。已核对的实际行为是：

| 数据或步骤 | 实际实现 |
| --- | --- |
| PS 写位置、速度、距离、时间、参数 | 乘4096并舍入，写32位寄存器 |
| PL 主要观测/位置通路 | 保留有符号24位、12位小数；一般乘法右移12位 |
| Hessian/梯度累加 | 使用加权 Jacobian/残差乘积的 `[47:24]`，即取高24位；不能直接套用所有数据统一Q12的假设 |
| 2×2求解器内部 | 使用32位、16位小数的倒数运算；输出额外右移4位，转换为12位小数增量 |
| PS 读结果 | PL 将24位结果符号扩展到32位，PS除4096 |

位置/距离通路的量化步长为1/4096≈0.000244，若单位为米则约0.244 mm；有符号24位、12位小数的数值范围约为−2048至2048。这是表示能力，不能据此声称定位精度达到0.244 mm。

H/g 累加与对角阻尼还涉及尺度：加权乘积右移24位得到近似整数形式的 H/g，而 `lm_lambda` 由 PS 按4096编码后直接相加。因此「配置值0.05」不能脱离 H/g 的尺度直接解释成标准浮点正规方程中的阻尼0.05。当前配置编码为205，直接加在整数形式对角块上；忽略截断时，相对于未经整体缩放的加权 H，等效追加约205的对角项。

## 5. PS：传感器处理与任务调度

### 5.1 当前实际使用的 IMU 路径

`uartlite_pl_intr.c` 的 UART RX 中断在收齐一行后调用 `imu_csv_process_line()`。当前主流程的速度来自 `imu_csv.c`：

1. 解析18列CSV；时间为 `f[0]`，前向加速度为 `f[6]`，横向加速度为 `f[5]`，yaw 为 `f[16]`。
2. 定位使能后的前100帧估计前向加速度零偏，约2 s；校准期间速度置零，但仍提交零速度和 UWB 观测帧。
3. 首帧 yaw 作为参考，叠加初始世界航向90°，构建世界系航向。
4. 前向加速度减去固定零偏，用 `cos(yaw)`、`sin(yaw)` 投影到世界系。
5. 使用CSV时间差进行梯形积分；时间差非正或超过0.1 s时回退到0.02 s。
6. 用PS本地 `timestamp_now_us()` 为图节点标时，先创建速度帧，再加入同一行UWB测距。

该路径采用平面车辆前向加速度模型，横向加速度被保存但未用于速度积分，未执行完整三维姿态重力补偿。项目另有 `imu.c`、`attitude.c` 的四元数姿态与二维速度积分实现，但在当前串口入口和主循环中未找到调用其速度接口的路径。

### 5.2 超声输入

`main.c → bram_read_process() → us_locator_on_tof()`：

- 从BRAM处理流程取得 ToF 与发送基站地址。
- 按服务组匹配基站索引，同步基站坐标。
- 从声速表取得对应基站声速，将 `ToF(ms)` 换算成斜距：`d3=c×ToF/1000`。
- 按 `dxy=sqrt(d3²−(Z_TAG−z_bs)²)` 转水平距离。
- 距离大于零时写入最新图帧，保存PS本地时间戳。

当前超声节点高度 `Z_TAG=0.0 m`；UWB 路径节点高度 `UWB_TAG_Z=0.22 m`。这两个高度分别参与各自距离投影，实际部署需要与传感器安装位置对应。

`us_locator.c` 文件头仍描述「4基站凑齐后最小二乘解算」，但现有函数体直接调用 `img_opt_set_us()`，没有执行该文件头所述的独立定位流程。

### 5.3 UWB 输入

`imu_csv.c` 从 `f[1]..f[4]` 读取斜距，依次对应地址 `0x0004、0x0003、0x0002、0x0001`；再按服务组地址查找实际槽位，不能直接把CSV列号当成槽位号。

输入先要求斜距在 `(0.1,100) m` 范围内，按基站高度投影为水平距离，水平距离大于0.1 m时写入当前图帧。当前应用主动使能UWB。US/UWB各有独立坐标寄存器，但PS现有同步函数将相同的服务组x/y同时写入两套表，没有配置各传感器基站间的独立水平安装偏移。

### 5.4 窗口与提交条件

`img_opt.c` 每帧缓存时间、vx/vy及有效位、4路超声距离与时间/有效位、4路UWB距离/有效位。新速度帧清空对应环形槽位；超声、UWB追加到最近一帧。

`img_opt_submit()` 仅在定位使能、窗口非空、数据版本有更新、当前窗口至少存在一个有效超声或UWB观测时启动。这里的条件只是「存在测距」，没有验证基站几何或观测数量足以保证二维可观测性。

提交时按最旧到最新顺序写出实际 `ws=min(帧数,30)` 的观测，更新窗口长度，置启动位，轮询完成，读取位置。轮询超时为3000000次循环计数，不能直接换算成确定的毫秒数。

`main.c` 在100 ms周期的前50 ms区间内，满足IMU时间距上次坐标提交至少0.1 s时调用优化并上报坐标。因此**节点观测约50 Hz，优化/坐标上报目标约10 Hz**；实际频率还受主循环、硬件计算和串口发送耗时影响。

### 5.5 启动条件

初始化时图优化关闭。服务组生效后立即同步基站坐标；节点入网后的首次时间同步触发 `img_opt_enable()`，清空PS观测窗口并开放传感器输入。这个复位函数仅清空PS缓存，没有同时复位PL历史位置。

## 6. PS 与 PL 的寄存器接口

基地址为 `0x40020000`，地址空间为4 KB；PS头文件、BSP生成头文件与Block Design一致。均为32位字访问，观测数值在PL保留低24位，有效位保留bit0。

| 偏移 | 内容 | 说明 |
| --- | --- | --- |
| 0x000 | CTRL | bit0启动，bit1完成，bit2核心busy；PS轮询bit1 |
| 0x004 | STATUS | 低8位返回迭代次数 |
| 0x00C / 0x044 | dt / inv_dt | 默认采样周期与其倒数，由PS分别写入 |
| 0x010 / 0x014 | initial_x / initial_y | 初始位置 |
| 0x018 | use_uwb | UWB使能 |
| 0x01C | 窗口/迭代 | bit[4:0]为窗口长度，bit[8:5]为最大迭代次数 |
| 0x024 / 0x028 / 0x02C | 速度/US/UWB系数 | 直接缩放残差与Jacobian |
| 0x030 / 0x038 | 阻尼 / 最大步长 | 对角追加项及位置增量限制 |
| 0x03C / 0x040 | pivot / stop_step2 | 求解器小行列式保护阈值及步长平方停止阈值 |
| 0x050..0x06C | 超声基站x/y | 4组，共8个字 |
| 0x070..0x08C | UWB基站x/y | 4组，共8个字 |
| 0x090 / 0x094 | est_x / est_y | 窗口末位置，读出并除4096 |
| 0x100 / 0x200 | 速度数据 / 有效位 | 每帧2个字，最多60个字/区 |
| 0x300 / 0x500 / 0x700 | 超声距离 / 有效位 / 相对时间 | 每帧4个字，最多120个字/区 |
| 0x900 / 0xB00 | UWB距离 / 有效位 | 每帧4个字，最多120个字/区 |

满窗口一次写入60个速度值、60个速度有效位、360个超声相关字、240个UWB相关字，合计720个观测字，另加窗口配置和启动写入。当前通过MMIO逐字传输，未采用DMA。

顶层启动后从内部RAM读取并打包固定容量的数据/有效位，再给核心启动脉冲。核心完成后产生约15个时钟周期的中断输出，BD已连接图优化中断；当前PS图优化驱动采用轮询，未找到其专用完成中断处理路径。

## 7. 当前应用配置

| 参数 | 当前PS配置 | 含义或限制 |
| --- | --- | --- |
| 窗口上限 | 30 | 启动阶段提交实际长度 |
| dt / inv_dt | 0.02 s / 50 s⁻¹ | PL使用固定周期；PS积分使用实际CSV时间差 |
| 最大迭代 | 10 | 固定上限 |
| 初始位置 | (−6.6,0.5) m | 当前写死值，没有自动测距初值求解 |
| 速度系数 | 5 | 残差/Jacobian缩放系数 |
| 超声系数 | 100 | 同上 |
| UWB系数 | 20 | 同上，主流程使能UWB |
| 阻尼配置值 | 0.05 | 编码205，与H/g累加尺度共同决定效果 |
| 最大步长 | 0.35 m | 单节点单次迭代限制，含二维长度缩放 |
| pivot | 原始整数1 | 求解器小行列式保护，内部还涉及Q16尺度 |
| 停止阈值 | 1e−8 | 按4096编码后为0；严格 `<0` 判断使正常非负步长下不能提前停止 |

按PS舍入方法，0.02编码为82、50编码为204800；两者乘积再右移12得到4100，约1.00098。时间与倒数的分别量化需要在解释插值系数和运动模型时计入。

## 8. PS 保留的单帧超声最小二乘算法

`us_ls_core.c` 保留 `us_process_one_group()` 与二维位置求解器：

- 固定节点高度，以3D斜距构建单帧测距残差，优化变量为x/y。
- 构建2×2 `JᵀJ` 与 `Jᵀr`，添加固定1e−3对角阻尼。
- 直接用浮点行列式求逆计算增量，最多15轮，步长收敛阈值1e−6 m。
- 包含有效距离、有效基站数量、有限值和奇异行列式检查。

当前节点源代码中只找到其定义，未找到对 `us_process_one_group()` 的实际调用；主流程使用该文件的基站配置与 `us_tof_to_hdist_m()` 距离投影功能。它可以作为保留的单帧定位实现说明，不能写成当前PS多帧图优化求解器，也不能声称当前会自动回退到它。

## 9. 当前实现与验证边界

以下是从源码确认的实现限制，未在本次整理中修改代码：

1. **PS/PL历史步进不一致。** PS约每0.1 s提交一次，期间可能产生约5个IMU节点；PL每完成一次只执行 `frame_idx++`，假定窗口每次前进一个节点。接口没有传递最新节点编号或本次窗口前移量，因此历史位置热启动与边界位置可能匹配到错误的观测帧。同一帧内仅测距更新后再次提交也会使PL索引前进。
2. **停止阈值量化为0。** 当前 `stop_step2=1e−8` 的写入值为0，正常情况下依赖10轮上限结束，不能据此宣传已实现有效的提前收敛停止。
3. **观测窗口没有完整提交快照保护。** UART中断可以新建帧和写UWB，主循环逐字读取同一环形窗口。保存 `s_rev` 仅用于之后判断是否再提交，不会冻结数据；提交期间窗口可能改变。中断中的UWB处理还会重复写硬件UWB使能寄存器。
4. **完成位存在跨任务读取旧状态的风险。** 顶层在 `start_pulse` 才清完成位，而PS写启动后马上轮询。启动命令到内部数据加载完成之间存在延迟，若上次完成位仍为1，PS可能提前读取上次位置。需要在任务开始时清完成状态或使用可确认的新任务握手。
5. **时间模型有两套周期。** PS速度积分使用CSV实际时间差，超声相对时间按PS本地节点时间计算，但PL速度因子和插值仍用固定0.02 s/50。实际采样抖动、掉帧以及处理时间戳误差不会由当前模型完整补偿。
6. **模型只优化位置。** 当前没有优化IMU偏置、航向、速度或时钟偏差，也没有从图优化位置结果反馈校正PS的积分速度。长期积分漂移主要依靠距离约束抑制其对位置的影响。
7. **初值和筛选有关联。** UWB的0.65 m残差门限在非线性迭代前段也生效；初值离真实位置较远时，可能拒绝本应参与初始化的测距。当前PS初值为固定坐标，未自动运行单帧测距求初值。
8. **求解失败和可观测性未完整上报。** `solver_ok` 未参与核心控制；窗口中存在一个有效测距不保证二维定位充分约束。PS返回true表示收到完成位，不能直接等同于估计可信。

现有 `test_img_opt_top.v` 定义5652帧CSV回放、30帧窗口、RMS位置误差检查（阈值1 m）及50 MHz下周期统计；另有核心、Hessian、2×2求解和平方根测试源码。但顶层测试仍按65536编码/解码，参数设置与PS不同，没有写新增的 `inv_dt` 寄存器，且引用 `D:/app/.../cleaned_go_uwb_us_imu_raw.csv` 外部路径。

本次查看的 `simulate.log` 只包含脚本生成信息，未找到与当前源码匹配的通过结果、RMS实测值或平均计算时间。因此可以确认算法与驱动源码存在，不能据此确认当前版本的定位精度、实时性能、时序收敛或板上运行已验证。

本次仅做源码与接口整理，未重新运行Vivado仿真、综合、实现或板上测试。

## 10. 关键源码索引

以下链接使用当前工作区的绝对路径，可直接打开。

- [PS 图优化驱动与窗口管理](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/img_opt.c:84)
- [PS 图优化基地址与接口声明](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/inc/img_opt.h:7)
- [PS 当前IMU/UWB预处理](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/imu_csv.c:64)
- [PS 串口实际输入入口](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/uartlite_pl_intr.c:95)
- [PS 超声输入与基站同步](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/us_locator.c:97)
- [PS 保留的单帧超声最小二乘](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/us_ls_core.c:96)
- [PS 主循环优化与坐标上报](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/main.c:250)
- [PS 入网后同步与定位使能](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vitis/Node/src/join_fsm.c:179)
- [PL AXI-Lite顶层与启动加载](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/img_opt_top.v:325)
- [PL 图优化核心](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/img_opt_core.v:739)
- [PL 因子与Hessian构建](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/hessian_builder.v:496)
- [PL 2×2求解器](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/mat2x2_ops.v:40)
- [PL 平方根](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/sqrt_newton.v:31)
- [PL 24位乘法流水](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/app/vivado/img_opt/img_opt.srcs/sources_1/new/q16_mul_pipe.v:3)
- [AXI地址映射](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sources_1/bd/system/system.bd:2818)
- [设计时钟约束](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/constrs_1/new/io.xdc:2)
- [现有顶层CSV回放测试](C:/Users/yuwenjie/Desktop/system_project/system_mobile_positioning/vivado/vivado.srcs/sim_1/new/test_img_opt_top.v:143)
