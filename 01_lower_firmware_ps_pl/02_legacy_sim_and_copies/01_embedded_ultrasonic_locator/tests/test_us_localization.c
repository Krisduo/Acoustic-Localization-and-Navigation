/*
 * test_us_localization.c - 运行时高度与四站无噪声完整链路回归
 *
 * 使用交接文档中的基站和 P5 坐标生成三维斜距，验证 locator→LS→残差→LoRa
 * 上报的一致性。0.500 m 只是假设的合成 Tag 声学中心高度。
 */

#include "../inc/bs_group.h"
#include "../inc/lora_control.h"
#include "../inc/lora_send.h"
#include "../inc/sound_speed.h"
#include "../inc/us_locator.h"

#include <math.h>
#include <stdio.h>

#define TEST_SOUND_SPEED_MPS 343.0f
#define TEST_TAG_X_M (-5.410f)
#define TEST_TAG_Y_M 3.360f
#define TEST_TAG_Z_M 0.500f
#define TEST_ERROR_LIMIT_M 1.0e-3f

static const BsEntry TEST_ANCHORS[US_ANCHOR_NUM] = {
    {0x1001u, 0.00f, 0.00f, 1.21f, 1u},
    {0x1002u, -9.92f, 0.00f, 1.23f, 1u},
    {0x1003u, -9.92f, 6.72f, 1.27f, 1u},
    {0x1004u, 0.00f, 6.72f, 1.18f, 1u},
};

static float make_tof_ms(const BsEntry *anchor)
{
    float dx = TEST_TAG_X_M - anchor->x;
    float dy = TEST_TAG_Y_M - anchor->y;
    float dz = TEST_TAG_Z_M - anchor->z;
    float slant_range_m = sqrtf(dx * dx + dy * dy + dz * dz);
    return slant_range_m / TEST_SOUND_SPEED_MPS * 1000.0f;
}

int main(void)
{
    bs_group_init();
    sound_speed_init(TEST_SOUND_SPEED_MPS);
    lora_control_init(0x2001u);
    lora_send_reset_records();

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        const BsEntry *anchor = &TEST_ANCHORS[i];
        if (!bs_group_set(
                i,
                anchor->addr,
                anchor->x,
                anchor->y,
                anchor->z) ||
            !sound_speed_set(anchor->addr, TEST_SOUND_SPEED_MPS))
        {
            fprintf(stderr, "基站 %u 配置失败\n", (unsigned)i);
            return 2;
        }
    }

    us_locator_init();
    if (!us_locator_set_timing_limits(2.0f, 2.0f))
    {
        fprintf(stderr, "时间门限配置失败\n");
        return 3;
    }

    /*
     * 先故意不配置 Tag 高度，验证完整四站也不能静默使用 0 m 默认值。随后
     * 运行时写入真实测试高度，再更新一站触发正常四站解算。
     */
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        us_locator_on_tof(
            TEST_ANCHORS[i].addr,
            make_tof_ms(&TEST_ANCHORS[i]),
            (float)i * 0.5f);
    }
    if (us_locator_get_diagnostics()->status !=
            US_LS_STATUS_TAG_Z_NOT_CONFIGURED ||
        us_locator_get_pos()->valid)
    {
        fprintf(stderr, "缺少 Tag 高度时定位器未拒绝解算\n");
        return 4;
    }
    if (!us_locator_set_tag_z(TEST_TAG_Z_M))
    {
        fprintf(stderr, "运行时 Tag 高度配置失败\n");
        return 5;
    }
    us_locator_on_tof(
        TEST_ANCHORS[0].addr,
        make_tof_ms(&TEST_ANCHORS[0]),
        2.0f);

    const Position2D *position = us_locator_get_pos();
    const UsLsStat *statistics = us_locator_get_stat();
    const UsLsDiagnostics *diagnostics =
        us_locator_get_diagnostics();
    const LoraCoordRecord *coord_report =
        lora_send_get_last_coord();

    if (!position->valid || !coord_report->valid ||
        statistics->cnt_solve_ok != 1u ||
        diagnostics->status != US_LS_STATUS_OK ||
        diagnostics->used_num != 4u)
    {
        fprintf(stderr, "定位链路未产生完整四站诊断\n");
        return 6;
    }

    float error_x_m = position->x - TEST_TAG_X_M;
    float error_y_m = position->y - TEST_TAG_Y_M;
    float planar_error_m =
        sqrtf(error_x_m * error_x_m + error_y_m * error_y_m);

    if (!isfinite(planar_error_m) ||
        planar_error_m > TEST_ERROR_LIMIT_M ||
        fabsf(position->time_s - 2.0f) > 1.0e-6f ||
        fabsf(coord_report->z - TEST_TAG_Z_M) > 1.0e-6f ||
        diagnostics->iteration_count == 0u ||
        !isfinite(diagnostics->final_cost) ||
        diagnostics->max_abs_residual_m > TEST_ERROR_LIMIT_M)
    {
        fprintf(stderr, "位置、最新时间、上报高度或求解诊断不一致\n");
        return 7;
    }

    printf(
        "[test] estimate=(%.6f, %.6f), error=%.9f m, "
        "time=%.3f s, rms_res=%.9f m\n",
        (double)position->x,
        (double)position->y,
        (double)planar_error_m,
        (double)position->time_s,
        (double)diagnostics->residual_rms_m);

    return 0;
}
