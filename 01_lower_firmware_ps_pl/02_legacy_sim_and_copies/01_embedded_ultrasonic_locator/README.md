# 四基站超声定位 C 模块

本目录集中保存节点侧四基站超声定位源码、公共接口、主机兼容依赖和回归测试，
避免与仓库根目录的 Python 仿真及 replay 文件混放。

## 目录结构

```text
embedded_ultrasonic_locator/
├── inc/        # 定位、基站表、声速表、LoRa 和日志接口
├── src/        # LS 核心、定位调度及主机侧依赖实现
├── tests/      # 完整链路、时间可靠性、高度及 C/Python 一致性测试
├── build/      # 本地主机测试生成的可执行文件
├── FIRMWARE_INTEGRATION.md  # 真实节点工程接入步骤和边界
└── Makefile    # 独立构建入口
```

## 模块边界

- `src/us_locator.c`：接收各基站 TOF、维护最新量测槽位、触发 LS 并上报坐标。
- `src/us_locator_runtime.c`：完整配置预检、事务式启动和协议 TOF 回调接入层。
- `src/us_ls_core.c`：完成 `TOF × 等效声速` 距离换算和 height-aware 二维 LS。
- `src/bs_group.c`、`src/sound_speed.c`：提供基站坐标及按地址查询的等效声速。
- `src/lora_*.c`、`src/xil_printf.c`：只用于主机编译和数据流验证；部署到 Xilinx
  节点时应替换为真实 BSP 和 LoRa 驱动实现。

求解器使用：

```text
sqrt((x-anchor_x)² + (y-anchor_y)² + (tag_z-anchor_z)²)
```

与 TOF 形成的三维传播斜距计算残差，因此已经在几何模型中考虑基站与 Tag 的
高度差。Tag 高度不再是编译宏，必须在 `us_locator_init()` 之后调用
`us_locator_set_tag_z()`，传入同一坐标系下实测的 Tag 声学中心高度。未配置
高度时，核心返回 `US_LS_STATUS_TAG_Z_NOT_CONFIGURED`，不会静默假设为 0 m。

## 时间一致性与三站降级

- 时间戳字段统一为单调秒 `time_s`；
- `us_locator_set_timing_limits()` 分别配置帧内最大时间跨度和槽位超时；
- 首次定位要求时间一致的四站量测；
- 启动后会清除超时槽位；
- 四站时间跨度超限时优先删除最旧站，剩余三站满足门限即可降级定位；
- 三站仍超限或新鲜量测不足三站时拒绝本帧；
- 时间回退会清空槽位并重新执行四站冷启动。

## 残差诊断

`UsLsDiagnostics` 输出：

- 参与解算的基站编号和数量；
- 求解状态、迭代次数、收敛标志和最终代价；
- 实测斜距、预测斜距和逐基站残差；
- 每站实际使用的声速、Huber 权重和默认声速回退标志；
- 残差 RMS、最大绝对残差和残差平方和；
- 最新量测时间及帧内量测时间跨度；
- 可机器读取的失败状态。

通过 `us_locator_get_diagnostics()` 可以读取最近一次 LS 尝试的诊断信息。
定位器同时以 `[loc][diag]` 输出求解摘要，以 `[loc][diag][BSn]` 输出逐站斜距
残差；残差单位为米，定义为“模型预测斜距 - TOF 实测斜距”。

## 声速回退和稳健估计

- 某个基站地址没有单独配置等效声速时，仍兼容回退到
  `SOUND_SPEED_DEFAULT_MPS`（当前为 `340 m/s`），但不再静默处理；
- `UsLsDiagnostics.sound_speed_fallback_mask/count` 标识本帧回退，
  `UsLsStat` 累计回退帧数和量测数，运行日志输出 `[loc][WARN]`；
- Huber 和残差门限默认关闭，必须通过
  `us_locator_set_robust_options()` 显式启用；
- 四站初解超过残差门限时最多删除一个最大残差站并重算三站；三站仍超限时
  拒绝本帧，不继续删站制造欠约束结果；
- 当前测试中的 Huber `delta` 和残差门限只用于合成异常回归，不是根据 P1–P5
  调出的生产参数。最终门限应由更多空间点、独立重复和异常标注数据确定。

## 节点初始化顺序

新固件优先通过 `us_locator_runtime_start()` 一次性安装完整配置，避免遗漏某个
setter 或初始化顺序错误。完整示例和移植边界见
[固件集成说明](FIRMWARE_INTEGRATION.md)。

底层接口仍支持以下手动初始化顺序：

```c
bs_group_init();
sound_speed_init(340.0f);

/* 先写入四个基站坐标、地址和对应等效声速。 */
/* bs_group_set(...); */
/* sound_speed_set(...); */

us_locator_init();
us_locator_set_tag_z(measured_tag_acoustic_center_z_m);
us_locator_set_timing_limits(max_frame_span_s, stale_timeout_s);

/* 可选：门限未经新数据验证前建议保持默认关闭。 */
/* us_locator_set_robust_options(1u, huber_delta_m, residual_gate_m); */
```

之后每条量测调用：

```c
us_locator_on_tof(bs_addr, tof_ms, monotonic_timestamp_s);
```

注意：

- `us_locator_init()` 会清除旧高度，运行时高度必须在它之后配置；
- 原 `UltrasonicSample.time` 已改为单位明确的 `time_s`；
- `us_ls_set_anchor*()` 现在返回成功标志，调用方应检查配置错误；
- 重复基站编号、重复地址、未知上报地址、未配置坐标/地址和退化几何均会返回
  明确状态或进入对应统计，不会继续生成有效坐标；
- 默认时间门限均为 `3.0 s`，只适用于当前约 `2 s` 的四站轮询口径，其他
  轮询频率必须重新配置；
- 主机侧 LoRa 和 `xil_printf` 仍是测试适配，固件需使用真实驱动。

## 本地验证

从仓库根目录执行：

```bash
make -C code/embedded_ultrasonic_locator c-test
make -C code/embedded_ultrasonic_locator c-height-diagnostic
make -C code/embedded_ultrasonic_locator c-parity-test
```

也可以一次执行全部检查：

```bash
make -C code/embedded_ultrasonic_locator test
```

测试中的 `tag_z=0.500 m` 是合成数据真值，仅用于回归测试，不是现场设备
高度。C/Python 一致性夹具来自 P1 的同一个真实四基站 replay 帧；该测试验证
实现口径，不把单帧误差当作系统精度。

异常回归覆盖丢测、陈旧量测、帧内时间跨度、时间回退、非法 TOF、错误高度、
错误声速、默认声速回退、重复基站/地址、未知地址、未配置坐标/地址、退化
几何、四站异常降级、三站残差超限拒绝，以及完整运行配置到坐标上报的固件
接入链路。

清理本目录生成的测试程序：

```bash
make -C code/embedded_ultrasonic_locator c-clean
```
