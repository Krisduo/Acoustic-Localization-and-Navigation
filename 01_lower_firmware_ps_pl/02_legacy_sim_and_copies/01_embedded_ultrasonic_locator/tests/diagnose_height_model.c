/*
 * diagnose_height_model.c - 运行时高度模型一致性诊断
 *
 * 固定使用真实高度 0.500 m 生成斜距，先以正确高度求解，再把运行时高度改为
 * 0 m 求解同一帧。该对照只验证模型一致性，不代表真实系统固定改善量。
 */

#include "../inc/sound_speed.h"
#include "../inc/us_ls_core.h"

#include <math.h>
#include <stdio.h>

#define DIAG_SOUND_SPEED_MPS 343.0f
#define DIAG_TAG_X_M (-5.410f)
#define DIAG_TAG_Y_M 3.360f
#define DIAG_TRUE_TAG_Z_M 0.500f

typedef struct
{
    uint16_t addr;
    float x;
    float y;
    float z;
} DiagnosticAnchor;

static const DiagnosticAnchor DIAG_ANCHORS[US_ANCHOR_NUM] = {
    {0x1001u, 0.00f, 0.00f, 1.21f},
    {0x1002u, -9.92f, 0.00f, 1.23f},
    {0x1003u, -9.92f, 6.72f, 1.27f},
    {0x1004u, 0.00f, 6.72f, 1.18f},
};

static int solve_with_height(
    const UltrasonicSample *samples,
    float solver_tag_z_m,
    float *error_m)
{
    float x = -4.96f;
    float y = 3.36f;
    Position2D position;
    UsLsDiagnostics diagnostics;

    if (!us_ls_set_tag_z(solver_tag_z_m) ||
        !us_process_measurements(
            samples,
            US_GROUP_SIZE,
            &x,
            &y,
            &position,
            &diagnostics))
    {
        return 0;
    }

    float error_x_m = position.x - DIAG_TAG_X_M;
    float error_y_m = position.y - DIAG_TAG_Y_M;
    *error_m = sqrtf(
        error_x_m * error_x_m +
        error_y_m * error_y_m);

    printf(
        "[height-model] solver_tag_z=%.3f m, "
        "estimate=(%.6f, %.6f), planar_error=%.6f m\n",
        (double)solver_tag_z_m,
        (double)position.x,
        (double)position.y,
        (double)*error_m);
    return 1;
}

int main(void)
{
    UltrasonicSample samples[US_GROUP_SIZE] = {0};
    sound_speed_init(DIAG_SOUND_SPEED_MPS);
    us_ls_core_init();

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        const DiagnosticAnchor *anchor = &DIAG_ANCHORS[i];
        float dx = DIAG_TAG_X_M - anchor->x;
        float dy = DIAG_TAG_Y_M - anchor->y;
        float dz = DIAG_TRUE_TAG_Z_M - anchor->z;
        float slant_range_m =
            sqrtf(dx * dx + dy * dy + dz * dz);

        sound_speed_set(anchor->addr, DIAG_SOUND_SPEED_MPS);
        us_ls_set_anchor_full(
            i,
            anchor->x,
            anchor->y,
            anchor->z,
            anchor->addr);

        samples[i].anchor_id = i + 1u;
        samples[i].tof_ms =
            slant_range_m / DIAG_SOUND_SPEED_MPS * 1000.0f;
        samples[i].time_s = (float)i * 0.5f;
    }

    float correct_error_m = 0.0f;
    float wrong_error_m = 0.0f;
    if (!solve_with_height(
            samples,
            DIAG_TRUE_TAG_Z_M,
            &correct_error_m) ||
        !solve_with_height(samples, 0.0f, &wrong_error_m))
    {
        fprintf(stderr, "高度模型诊断求解失败\n");
        return 1;
    }

    if (correct_error_m > 1.0e-3f ||
        wrong_error_m <= correct_error_m)
    {
        fprintf(stderr, "高度模型诊断未体现预期的一致性差异\n");
        return 2;
    }

    return 0;
}
