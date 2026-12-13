/*
 * us_locator_runtime.c - 节点固件到超声定位模块的可靠接入层
 *
 * 本文件把分散的初始化调用收敛为一次事务式启动：先只读校验全部配置，再按
 * 基站表→声速表→节点地址→定位器→运行参数的顺序安装。它不依赖具体串口、
 * LoRa 协议或 Xilinx BSP，因而真实固件只需在协议解包后传入 ms TOF 和单调
 * 秒时间戳。
 */

#include "../inc/us_locator_runtime.h"

#include "../inc/bs_group.h"
#include "../inc/lora_control.h"
#include "../inc/lora_send.h"
#include "../inc/sound_speed.h"

#include "xil_printf.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

static uint8_t s_runtime_started = 0;

static void reset_start_report(UsLocatorStartReport *report)
{
    if (report != NULL)
    {
        memset(report, 0, sizeof(*report));
    }
}

static int fail_start(
    UsLocatorStartReport *report,
    UsLocatorStartStatus status)
{
    if (report != NULL)
    {
        report->status = status;
    }
    return 0;
}

void us_locator_runtime_config_defaults(
    UsLocatorRuntimeConfig *config)
{
    if (config == NULL)
    {
        return;
    }

    memset(config, 0, sizeof(*config));
    config->version = US_LOCATOR_RUNTIME_CONFIG_VERSION;
    config->anchor_count = US_ANCHOR_NUM;
    config->max_time_span_s =
        US_LOCATOR_DEFAULT_MAX_TIME_SPAN_S;
    config->stale_timeout_s =
        US_LOCATOR_DEFAULT_STALE_TIMEOUT_S;

    /*
     * 稳健估计有意保持关闭。默认函数不能根据当前五个静态点或合成异常测试
     * 猜测生产门限，调用方需要在获得独立标定数据后显式启用。
     */
    config->enable_huber = 0;
    config->huber_delta_m = 0.0f;
    config->residual_gate_m = 0.0f;
}

int us_locator_runtime_validate(
    const UsLocatorRuntimeConfig *config,
    UsLocatorStartReport *report)
{
    reset_start_report(report);

    if (config == NULL)
    {
        return fail_start(
            report,
            US_LOCATOR_START_INVALID_ARGUMENT);
    }
    if (config->version !=
        US_LOCATOR_RUNTIME_CONFIG_VERSION)
    {
        return fail_start(
            report,
            US_LOCATOR_START_VERSION_MISMATCH);
    }
    if (config->anchor_count != US_ANCHOR_NUM)
    {
        return fail_start(
            report,
            US_LOCATOR_START_ANCHOR_COUNT_INVALID);
    }
    if (!config->tag_z_configured)
    {
        return fail_start(
            report,
            US_LOCATOR_START_TAG_Z_NOT_CONFIGURED);
    }
    if (!isfinite(config->tag_z_m))
    {
        return fail_start(
            report,
            US_LOCATOR_START_TAG_Z_INVALID);
    }
    if (!isfinite(config->max_time_span_s) ||
        config->max_time_span_s <= 0.0f ||
        !isfinite(config->stale_timeout_s) ||
        config->stale_timeout_s <= 0.0f)
    {
        return fail_start(
            report,
            US_LOCATOR_START_TIMING_INVALID);
    }
    if ((config->enable_huber != 0u &&
         (!isfinite(config->huber_delta_m) ||
          config->huber_delta_m <= 0.0f)) ||
        !isfinite(config->residual_gate_m) ||
        config->residual_gate_m < 0.0f)
    {
        return fail_start(
            report,
            US_LOCATOR_START_ROBUST_OPTIONS_INVALID);
    }

    uint8_t fallback_mask = 0;
    for (uint8_t i = 0; i < config->anchor_count; i++)
    {
        const UsLocatorAnchorRuntimeConfig *anchor =
            &config->anchors[i];

        if (!isfinite(anchor->x_m) ||
            !isfinite(anchor->y_m) ||
            !isfinite(anchor->z_m))
        {
            return fail_start(
                report,
                US_LOCATOR_START_ANCHOR_COORD_INVALID);
        }

        for (uint8_t j = 0; j < i; j++)
        {
            if (config->anchors[j].addr == anchor->addr)
            {
                return fail_start(
                    report,
                    US_LOCATOR_START_DUPLICATE_ADDRESS);
            }
        }

        if (anchor->sound_speed_configured)
        {
            if (!isfinite(anchor->sound_speed_mps) ||
                anchor->sound_speed_mps <= 0.0f)
            {
                return fail_start(
                    report,
                    US_LOCATOR_START_SOUND_SPEED_INVALID);
            }
        }
        else
        {
            fallback_mask |= (uint8_t)(1u << i);
        }
    }

    if (report != NULL)
    {
        report->status = US_LOCATOR_START_OK;
        report->configured_anchor_count =
            config->anchor_count;
        report->sound_speed_fallback_mask =
            fallback_mask;
    }
    return 1;
}

int us_locator_runtime_start(
    const UsLocatorRuntimeConfig *config,
    UsLocatorStartReport *report)
{
    UsLocatorStartReport validation_report;
    if (!us_locator_runtime_validate(
            config,
            &validation_report))
    {
        /*
         * 预检失败发生在任何全局写入之前。若设备已经使用旧配置运行，应保留
         * 旧实例，不能因为一次无效的在线重配置请求而中断定位。
         */
        if (report != NULL)
        {
            *report = validation_report;
        }
        return 0;
    }

    /*
     * 只有完整校验通过后才清空旧状态。默认声速固定为 340 m/s；每个未配置
     * 通道会在核心诊断中继续携带 fallback 位，而不是在这里伪造标定条目。
     */
    bs_group_init();
    sound_speed_init(SOUND_SPEED_DEFAULT_MPS);
    lora_control_init(config->node_address);
    lora_send_reset_records();

    for (uint8_t i = 0; i < config->anchor_count; i++)
    {
        const UsLocatorAnchorRuntimeConfig *anchor =
            &config->anchors[i];
        if (!bs_group_set(
                i,
                anchor->addr,
                anchor->x_m,
                anchor->y_m,
                anchor->z_m))
        {
            s_runtime_started = 0;
            return fail_start(
                report,
                US_LOCATOR_START_INTERNAL_ERROR);
        }
        if (anchor->sound_speed_configured &&
            !sound_speed_set(
                anchor->addr,
                anchor->sound_speed_mps))
        {
            s_runtime_started = 0;
            return fail_start(
                report,
                US_LOCATOR_START_INTERNAL_ERROR);
        }
    }

    us_locator_init();
    if (!us_locator_set_tag_z(config->tag_z_m) ||
        !us_locator_set_timing_limits(
            config->max_time_span_s,
            config->stale_timeout_s) ||
        !us_locator_set_robust_options(
            config->enable_huber,
            config->huber_delta_m,
            config->residual_gate_m))
    {
        s_runtime_started = 0;
        return fail_start(
            report,
            US_LOCATOR_START_INTERNAL_ERROR);
    }

    s_runtime_started = 1;
    xil_printf(
        "[us_locator_runtime] start ok, anchors=%u\r\n",
        (unsigned)config->anchor_count);
    if (validation_report.sound_speed_fallback_mask != 0u)
    {
        xil_printf(
            "[us_locator_runtime][WARN] uncalibrated sound speed, "
            "fallback=340m/s mask=0x%02X\r\n",
            (unsigned)validation_report.sound_speed_fallback_mask);
    }
    if (report != NULL)
    {
        *report = validation_report;
    }
    return 1;
}

int us_locator_runtime_is_started(void)
{
    return s_runtime_started != 0u;
}

UsLocatorInputStatus us_locator_runtime_on_tof(
    uint16_t bs_addr,
    float tof_ms,
    float timestamp_s)
{
    if (!s_runtime_started)
    {
        return US_LOCATOR_INPUT_NOT_STARTED;
    }

    uint8_t address_known = 0;
    uint8_t count = bs_group_get_count();
    for (uint8_t i = 0; i < count; i++)
    {
        const BsEntry *anchor = bs_group_get(i);
        if (anchor != NULL && anchor->addr == bs_addr)
        {
            address_known = 1;
            break;
        }
    }

    /*
     * 即使输入将被拒绝，也交给原定位器一次，使 unknown/invalid 统计和原始
     * TOF 上报口径保持唯一；本层只把拒绝原因同步返回给协议调用方。
     */
    us_locator_on_tof(bs_addr, tof_ms, timestamp_s);
    if (!address_known)
    {
        return US_LOCATOR_INPUT_UNKNOWN_ADDRESS;
    }
    if (!isfinite(tof_ms) || tof_ms <= 0.0f ||
        !isfinite(timestamp_s))
    {
        return US_LOCATOR_INPUT_INVALID_MEASUREMENT;
    }
    return US_LOCATOR_INPUT_ACCEPTED;
}

const char *us_locator_start_status_string(
    UsLocatorStartStatus status)
{
    switch (status)
    {
        case US_LOCATOR_START_NONE:
            return "none";
        case US_LOCATOR_START_OK:
            return "ok";
        case US_LOCATOR_START_INVALID_ARGUMENT:
            return "invalid_argument";
        case US_LOCATOR_START_VERSION_MISMATCH:
            return "version_mismatch";
        case US_LOCATOR_START_ANCHOR_COUNT_INVALID:
            return "anchor_count_invalid";
        case US_LOCATOR_START_TAG_Z_NOT_CONFIGURED:
            return "tag_z_not_configured";
        case US_LOCATOR_START_TAG_Z_INVALID:
            return "tag_z_invalid";
        case US_LOCATOR_START_TIMING_INVALID:
            return "timing_invalid";
        case US_LOCATOR_START_ANCHOR_COORD_INVALID:
            return "anchor_coord_invalid";
        case US_LOCATOR_START_DUPLICATE_ADDRESS:
            return "duplicate_address";
        case US_LOCATOR_START_SOUND_SPEED_INVALID:
            return "sound_speed_invalid";
        case US_LOCATOR_START_ROBUST_OPTIONS_INVALID:
            return "robust_options_invalid";
        case US_LOCATOR_START_INTERNAL_ERROR:
            return "internal_error";
        default:
            return "unknown";
    }
}

const char *us_locator_input_status_string(
    UsLocatorInputStatus status)
{
    switch (status)
    {
        case US_LOCATOR_INPUT_ACCEPTED:
            return "accepted";
        case US_LOCATOR_INPUT_NOT_STARTED:
            return "not_started";
        case US_LOCATOR_INPUT_INVALID_MEASUREMENT:
            return "invalid_measurement";
        case US_LOCATOR_INPUT_UNKNOWN_ADDRESS:
            return "unknown_address";
        default:
            return "unknown";
    }
}
