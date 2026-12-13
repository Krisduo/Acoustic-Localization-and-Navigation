# 节点固件集成说明

## 接入结论

真实固件应以 `us_locator_runtime.h` 作为首选入口。该层在接收 TOF 前完整检查
Tag 高度、四个基站、地址、坐标、逐站声速、时间门限和稳健选项，成功后再
一次性初始化定位器。无效的在线重配置不会破坏已经运行的旧实例。

当前仓库没有实际节点 `main`、LoRa 协议解包器或 Xilinx BSP 工程，因此这里
不假设中断函数名和报文结构。需要在真实工程中连接的只有两个位置：

1. 系统配置加载完成后调用 `us_locator_runtime_start()`；
2. 每次解析出节点到基站 TOF 后调用 `us_locator_runtime_on_tof()`。

## 需要加入固件工程的文件

算法与接入层：

```text
inc/us_ls_core.h
inc/us_locator.h
inc/us_locator_runtime.h
inc/bs_group.h
inc/sound_speed.h
inc/lora_control.h
inc/lora_send.h
src/us_ls_core.c
src/us_locator.c
src/us_locator_runtime.c
src/bs_group.c
src/sound_speed.c
```

真实固件应提供兼容的 `lora_config.address`、`lora_send_raw_tof()`、
`lora_send_coord_report()` 和日志函数。不要同时链接本目录的主机记录器
`src/lora_send.c` 与真实 LoRa 发送实现，否则会产生重复符号或误以为数据已
实际发射。

## 启动配置示例

以下坐标和等效声速来自当前四基站交接数据。地址宏必须由真实协议配置提供；
`measured_tag_z_m` 必须由现场实测 Tag 声学中心高度传入，不能写成未经确认
的常量。

```c
#include "us_locator_runtime.h"
#include "lora_control.h"
#include "xil_printf.h"

int acoustic_locator_start(float measured_tag_z_m)
{
    UsLocatorRuntimeConfig config;
    UsLocatorStartReport report;
    us_locator_runtime_config_defaults(&config);

    config.node_address = lora_config.address;
    config.tag_z_configured = 1u;
    config.tag_z_m = measured_tag_z_m;
    config.max_time_span_s = 3.0f;
    config.stale_timeout_s = 3.0f;

    config.anchors[0] = (UsLocatorAnchorRuntimeConfig){
        BS1_PROTOCOL_ADDR, 0.00f, 0.00f, 1.21f, 347.906f, 1u};
    config.anchors[1] = (UsLocatorAnchorRuntimeConfig){
        BS2_PROTOCOL_ADDR, -9.92f, 0.00f, 1.23f, 347.946f, 1u};
    config.anchors[2] = (UsLocatorAnchorRuntimeConfig){
        BS3_PROTOCOL_ADDR, -9.92f, 6.72f, 1.27f, 346.004f, 1u};
    config.anchors[3] = (UsLocatorAnchorRuntimeConfig){
        BS4_PROTOCOL_ADDR, 0.00f, 6.72f, 1.18f, 345.970f, 1u};

    /*
     * 生产门限尚未由独立数据确定，因此保留默认：
     * enable_huber=0、residual_gate_m=0。
     */
    if (!us_locator_runtime_start(&config, &report))
    {
        xil_printf(
            "[app][ERROR] locator start failed: %s\r\n",
            us_locator_start_status_string(report.status));
        return 0;
    }
    return 1;
}
```

`BS1_PROTOCOL_ADDR` 等宏必须替换为真实协议地址。若某站声速尚未标定，应将
其 `sound_speed_configured` 设为 `0`；系统会明确回退到 `340 m/s`，并在
启动报告、运行告警和逐帧诊断中保留对应 bit。

## TOF 报文回调

```c
void on_acoustic_tof_packet(
    uint16_t bs_addr,
    float packet_tof_ms,
    float monotonic_time_s)
{
    UsLocatorInputStatus status =
        us_locator_runtime_on_tof(
            bs_addr,
            packet_tof_ms,
            monotonic_time_s);

    if (status != US_LOCATOR_INPUT_ACCEPTED)
    {
        xil_printf(
            "[app][WARN] reject TOF: %s\r\n",
            us_locator_input_status_string(status));
    }
}
```

`ACCEPTED` 只表示量测已进入滑动槽位，不表示每条报文都会立即产生一个坐标。
首次必须凑齐时间一致的四站；之后才允许超时或跨度检查触发三站降级。

## 时间和单位边界

- 节点到基站 TOF 输入单位固定为 `ms`；
- 等效声速单位固定为 `m/s`；
- 核心使用 `tof_ms / 1000 × sound_speed_mps` 得到三维传播斜距；
- Tag 和基站坐标单位固定为 `m`，并处于同一坐标系；
- 时间戳单位固定为 `s`，同一运行阶段必须来自同一个单调时钟；
- 若硬件只有 tick，应在协议/平台层依据明确的 `tick_hz` 转换，并先处理计数器
  回绕；不能把毫秒 tick、UTC 秒和启动后秒数混入同一定位器实例。

## 上线前检查

- 检查启动返回值和 `UsLocatorStartReport.status`；
- 对非零 `sound_speed_fallback_mask` 产生设备状态告警；
- 确认坐标上报 z 等于现场 `tag_z_m`；
- 保存 `UsLsDiagnostics` 中状态、迭代、最终代价和逐站 residual；
- 监控 `UsLsStat` 中未知地址、非法量测、时间回退、陈旧量测、三站降级和
  声速回退计数；
- 在获得更多空间点和独立重复数据前，不启用生产 Huber/残差门限。

主机侧端到端接入回归位于 `tests/test_runtime_integration.c`，通过以下命令运行：

```bash
make -C code/embedded_ultrasonic_locator test
```
