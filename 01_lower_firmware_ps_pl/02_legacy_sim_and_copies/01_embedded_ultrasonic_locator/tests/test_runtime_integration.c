/*
 * test_runtime_integration.c - 固件接入层端到端回归
 *
 * 覆盖启动前输入、完整配置预检、未配置 Tag 高度、重复地址、非法声速、
 * 340 m/s 回退提示、未知地址、非法 TOF，以及配置→四站聚合→height-aware
 * 定位→真实 z/最新时间上报的完整调用链。测试使用合成无噪声斜距，只验证
 * 接口和单位一致性，不代表现场定位精度。
 */

#include "../inc/lora_send.h"
#include "../inc/sound_speed.h"
#include "../inc/us_locator_runtime.h"

#include <math.h>
#include <stdio.h>

#define INTEGRATION_SPEED_MPS 343.0f
#define INTEGRATION_TAG_X_M (-5.410f)
#define INTEGRATION_TAG_Y_M 3.360f
#define INTEGRATION_TAG_Z_M 0.500f

static const UsLocatorAnchorRuntimeConfig INTEGRATION_ANCHORS[
    US_ANCHOR_NUM] = {
    {0x1001u, 0.00f, 0.00f, 1.21f, INTEGRATION_SPEED_MPS, 1u},
    {0x1002u, -9.92f, 0.00f, 1.23f, INTEGRATION_SPEED_MPS, 1u},
    {0x1003u, -9.92f, 6.72f, 1.27f, INTEGRATION_SPEED_MPS, 1u},
    {0x1004u, 0.00f, 6.72f, 1.18f, 0.0f, 0u},
};

static float integration_tof_ms(uint8_t index)
{
    float dx =
        INTEGRATION_TAG_X_M - INTEGRATION_ANCHORS[index].x_m;
    float dy =
        INTEGRATION_TAG_Y_M - INTEGRATION_ANCHORS[index].y_m;
    float dz =
        INTEGRATION_TAG_Z_M - INTEGRATION_ANCHORS[index].z_m;
    float range_m = sqrtf(dx * dx + dy * dy + dz * dz);

    /*
     * 第四站运行时会回退到 340 m/s，因此生成其 TOF 时也必须使用同一个
     * 量测定义；否则该测试会混入人为声速偏差，无法只验证集成链路。
     */
    float speed_mps =
        INTEGRATION_ANCHORS[index].sound_speed_configured
            ? INTEGRATION_ANCHORS[index].sound_speed_mps
            : SOUND_SPEED_DEFAULT_MPS;
    return range_m / speed_mps * 1000.0f;
}

static void fill_valid_config(
    UsLocatorRuntimeConfig *config)
{
    us_locator_runtime_config_defaults(config);
    config->node_address = 0x2001u;
    config->tag_z_configured = 1u;
    config->tag_z_m = INTEGRATION_TAG_Z_M;
    config->max_time_span_s = 2.0f;
    config->stale_timeout_s = 2.0f;
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        config->anchors[i] = INTEGRATION_ANCHORS[i];
    }
}

/**
 * @brief 校验单个错误配置是否返回预期启动状态。
 *
 * 该辅助函数只调用只读 validate，不改变定位器状态，便于覆盖每个配置字段
 * 的失败原因而不把多个错误混在同一结构体中。
 */
static int expect_validation_status(
    const UsLocatorRuntimeConfig *config,
    UsLocatorStartStatus expected_status,
    const char *case_name)
{
    UsLocatorStartReport report;
    if (us_locator_runtime_validate(config, &report) ||
        report.status != expected_status)
    {
        fprintf(
            stderr,
            "配置预检状态错误: %s expected=%s actual=%s\n",
            case_name,
            us_locator_start_status_string(expected_status),
            us_locator_start_status_string(report.status));
        return 0;
    }
    return 1;
}

int main(void)
{
    if (us_locator_runtime_on_tof(
            0x1001u,
            10.0f,
            0.0f) != US_LOCATOR_INPUT_NOT_STARTED)
    {
        fprintf(stderr, "启动前 TOF 未被接入层拒绝\n");
        return 2;
    }

    UsLocatorRuntimeConfig config;
    UsLocatorStartReport report;
    us_locator_runtime_config_defaults(&config);
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_TAG_Z_NOT_CONFIGURED,
            "tag_z_not_configured"))
    {
        return 3;
    }

    fill_valid_config(&config);
    config.version++;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_VERSION_MISMATCH,
            "version"))
    {
        return 4;
    }

    fill_valid_config(&config);
    config.anchor_count = 3u;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_ANCHOR_COUNT_INVALID,
            "anchor_count"))
    {
        return 5;
    }

    fill_valid_config(&config);
    config.tag_z_m = NAN;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_TAG_Z_INVALID,
            "tag_z"))
    {
        return 6;
    }

    fill_valid_config(&config);
    config.max_time_span_s = 0.0f;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_TIMING_INVALID,
            "timing"))
    {
        return 7;
    }

    fill_valid_config(&config);
    config.anchors[0].x_m = NAN;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_ANCHOR_COORD_INVALID,
            "anchor_coord"))
    {
        return 8;
    }

    fill_valid_config(&config);
    config.anchors[1].addr = config.anchors[0].addr;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_DUPLICATE_ADDRESS,
            "duplicate_address"))
    {
        return 9;
    }

    fill_valid_config(&config);
    config.anchors[0].sound_speed_mps = NAN;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_SOUND_SPEED_INVALID,
            "sound_speed"))
    {
        return 10;
    }

    fill_valid_config(&config);
    config.enable_huber = 1u;
    config.huber_delta_m = 0.0f;
    if (!expect_validation_status(
            &config,
            US_LOCATOR_START_ROBUST_OPTIONS_INVALID,
            "robust_options"))
    {
        return 11;
    }

    fill_valid_config(&config);
    if (!us_locator_runtime_start(&config, &report) ||
        report.status != US_LOCATOR_START_OK ||
        report.configured_anchor_count != US_ANCHOR_NUM ||
        report.sound_speed_fallback_mask != (1u << 3) ||
        !us_locator_runtime_is_started())
    {
        fprintf(stderr, "有效配置启动失败\n");
        return 12;
    }
    UsLocatorStartReport successful_report = report;

    /*
     * 运行中收到错误重配置时必须保留旧实例。start() 的预检在任何全局写入
     * 前完成，因此失败不能使后续合法 TOF 变成 NOT_STARTED。
     */
    UsLocatorRuntimeConfig invalid_reconfiguration = config;
    invalid_reconfiguration.tag_z_configured = 0u;
    if (us_locator_runtime_start(
            &invalid_reconfiguration,
            &report) ||
        report.status !=
            US_LOCATOR_START_TAG_Z_NOT_CONFIGURED ||
        !us_locator_runtime_is_started())
    {
        fprintf(stderr, "无效在线重配置破坏了旧运行实例\n");
        return 13;
    }

    if (us_locator_runtime_on_tof(
            0x7FFFu,
            integration_tof_ms(0),
            0.0f) != US_LOCATOR_INPUT_UNKNOWN_ADDRESS ||
        us_locator_runtime_on_tof(
            INTEGRATION_ANCHORS[0].addr,
            NAN,
            0.0f) != US_LOCATOR_INPUT_INVALID_MEASUREMENT)
    {
        fprintf(stderr, "接入层输入状态分类失败\n");
        return 14;
    }

    const float timestamps_s[US_ANCHOR_NUM] = {
        0.0f, 0.3f, 0.6f, 0.9f
    };
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (us_locator_runtime_on_tof(
                INTEGRATION_ANCHORS[i].addr,
                integration_tof_ms(i),
                timestamps_s[i]) !=
            US_LOCATOR_INPUT_ACCEPTED)
        {
            fprintf(stderr, "有效 TOF 未被接入层接受\n");
            return 15;
        }
    }

    const Position2D *position = us_locator_get_pos();
    const UsLsDiagnostics *diagnostics =
        us_locator_get_diagnostics();
    const UsLsStat *statistics = us_locator_get_stat();
    const LoraCoordRecord *coord = lora_send_get_last_coord();
    float error_m = hypotf(
        position->x - INTEGRATION_TAG_X_M,
        position->y - INTEGRATION_TAG_Y_M);

    if (!position->valid ||
        !coord->valid ||
        error_m > 1.0e-3f ||
        fabsf(position->time_s - 0.9f) > 1.0e-6f ||
        fabsf(coord->z - INTEGRATION_TAG_Z_M) > 1.0e-6f ||
        diagnostics->status != US_LS_STATUS_OK ||
        diagnostics->sound_speed_fallback_mask != (1u << 3) ||
        statistics->cnt_unknown_anchor != 1u ||
        statistics->cnt_invalid_measurement != 1u)
    {
        fprintf(stderr, "固件接入层端到端结果不一致\n");
        return 16;
    }

    printf(
        "[runtime-integration] status=%s input=%s "
        "error=%.9f m fallback_mask=0x%02X time=%.3f s\n",
        us_locator_start_status_string(successful_report.status),
        us_locator_input_status_string(
            US_LOCATOR_INPUT_ACCEPTED),
        (double)error_m,
        (unsigned)diagnostics->sound_speed_fallback_mask,
        (double)position->time_s);
    return 0;
}
