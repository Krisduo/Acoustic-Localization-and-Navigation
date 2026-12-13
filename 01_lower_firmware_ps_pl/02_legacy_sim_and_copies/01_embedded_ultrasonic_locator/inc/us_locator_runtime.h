/*
 * us_locator_runtime.h - 节点固件接入层与完整运行配置接口
 *
 * 本接口位于协议/BSP 与定位器之间，负责在接收第一条 TOF 前一次性校验并
 * 安装基站、声速、Tag 高度、时间门限和稳健估计配置。时间输入统一为同一
 * 单调时钟下的秒，TOF 统一为 ms；本层不猜测硬件 tick 频率，也不转换 UTC。
 *
 * 主要输出是启动报告和单条 TOF 的接收状态。真正的坐标、残差和累计统计仍
 * 通过 us_locator.h 的只读接口获取，避免维护两份定位状态。
 */

#ifndef US_LOCATOR_RUNTIME_H
#define US_LOCATOR_RUNTIME_H

#include <stdint.h>

#include "us_locator.h"

#ifdef __cplusplus
extern "C" {
#endif

#define US_LOCATOR_RUNTIME_CONFIG_VERSION 1u

typedef enum
{
    US_LOCATOR_START_NONE = 0,
    US_LOCATOR_START_OK = 1,
    US_LOCATOR_START_INVALID_ARGUMENT = 2,
    US_LOCATOR_START_VERSION_MISMATCH = 3,
    US_LOCATOR_START_ANCHOR_COUNT_INVALID = 4,
    US_LOCATOR_START_TAG_Z_NOT_CONFIGURED = 5,
    US_LOCATOR_START_TAG_Z_INVALID = 6,
    US_LOCATOR_START_TIMING_INVALID = 7,
    US_LOCATOR_START_ANCHOR_COORD_INVALID = 8,
    US_LOCATOR_START_DUPLICATE_ADDRESS = 9,
    US_LOCATOR_START_SOUND_SPEED_INVALID = 10,
    US_LOCATOR_START_ROBUST_OPTIONS_INVALID = 11,
    US_LOCATOR_START_INTERNAL_ERROR = 12
} UsLocatorStartStatus;

typedef enum
{
    US_LOCATOR_INPUT_ACCEPTED = 0,
    US_LOCATOR_INPUT_NOT_STARTED = 1,
    US_LOCATOR_INPUT_INVALID_MEASUREMENT = 2,
    US_LOCATOR_INPUT_UNKNOWN_ADDRESS = 3
} UsLocatorInputStatus;

/**
 * @brief 单个基站的固件运行配置。
 *
 * 坐标单位为 m，必须指向声学中心。sound_speed_configured=0 时忽略
 * sound_speed_mps，并明确使用 340 m/s 回退；该回退会同时出现在启动报告和
 * 每帧诊断中，不能视为已完成通道标定。
 */
typedef struct
{
    uint16_t addr;
    float x_m;
    float y_m;
    float z_m;
    float sound_speed_mps;
    uint8_t sound_speed_configured;
} UsLocatorAnchorRuntimeConfig;

/**
 * @brief 定位节点完整运行配置。
 *
 * tag_z_configured 是显式配置位，用于区分“真实高度恰好为 0 m”和“结构体
 * 清零后忘记配置”。当前定位器冷启动要求四站，因此 anchor_count 必须为 4；
 * 成功启动后才允许因丢测或时间跨度降级到三站。
 */
typedef struct
{
    uint32_t version;
    uint16_t node_address;
    uint8_t anchor_count;
    uint8_t tag_z_configured;
    float tag_z_m;
    float max_time_span_s;
    float stale_timeout_s;
    uint8_t enable_huber;
    float huber_delta_m;
    float residual_gate_m;
    UsLocatorAnchorRuntimeConfig anchors[US_ANCHOR_NUM];
} UsLocatorRuntimeConfig;

typedef struct
{
    UsLocatorStartStatus status;
    uint8_t configured_anchor_count;
    uint8_t sound_speed_fallback_mask;
} UsLocatorStartReport;

/**
 * @brief 填充安全默认项，但不伪造现场高度、基站坐标或声速标定。
 *
 * 返回后调用方仍必须设置 tag_z_configured/tag_z_m、四个基站条目和节点地址。
 * Huber 与残差门限默认关闭，避免将当前五点或合成测试门限带入生产。
 */
void us_locator_runtime_config_defaults(
    UsLocatorRuntimeConfig *config);

/**
 * @brief 只读校验完整配置，不修改任何运行状态。
 */
int us_locator_runtime_validate(
    const UsLocatorRuntimeConfig *config,
    UsLocatorStartReport *report);

/**
 * @brief 校验并以固定顺序初始化基站表、声速表、LoRa 标识和定位器。
 *
 * 先完整校验再修改全局状态，因此配置错误不会留下“初始化一半”的定位器。
 * @return 成功启动返回 1，否则返回 0 并在 report 中给出原因。
 */
int us_locator_runtime_start(
    const UsLocatorRuntimeConfig *config,
    UsLocatorStartReport *report);

int us_locator_runtime_is_started(void);

/**
 * @brief 从协议解析回调提交一条节点到基站的 TOF。
 *
 * tof_ms 必须为 ms；timestamp_s 必须为同一单调秒时钟。返回 ACCEPTED 只表示
 * 量测已交给滑动聚合器，不保证该条输入立即形成定位结果。
 */
UsLocatorInputStatus us_locator_runtime_on_tof(
    uint16_t bs_addr,
    float tof_ms,
    float timestamp_s);

const char *us_locator_start_status_string(
    UsLocatorStartStatus status);
const char *us_locator_input_status_string(
    UsLocatorInputStatus status);

#ifdef __cplusplus
}
#endif

#endif
