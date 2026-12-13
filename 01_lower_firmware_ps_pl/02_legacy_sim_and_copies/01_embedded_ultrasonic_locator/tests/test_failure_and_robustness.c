/*
 * test_failure_and_robustness.c - 配置错误、声速回退和稳健估计回归
 *
 * 覆盖重复地址/基站、坐标或地址未配置、退化几何、丢测、异常 TOF、默认声速
 * 回退、错误声速、Huber 和残差门限。所有稳健门限均为合成回归值，不作为
 * 当前五点真实数据的生产参数。
 */

#include "../inc/bs_group.h"
#include "../inc/lora_control.h"
#include "../inc/sound_speed.h"
#include "../inc/us_locator.h"
#include "../inc/us_ls_core.h"

#include <math.h>
#include <stdio.h>

#define ROBUST_SPEED_MPS 343.0f
#define ROBUST_TAG_X_M (-5.410f)
#define ROBUST_TAG_Y_M 3.360f
#define ROBUST_TAG_Z_M 0.500f

static const BsEntry ROBUST_ANCHORS[US_ANCHOR_NUM] = {
    {0x1001u, 0.00f, 0.00f, 1.21f, 1u},
    {0x1002u, -9.92f, 0.00f, 1.23f, 1u},
    {0x1003u, -9.92f, 6.72f, 1.27f, 1u},
    {0x1004u, 0.00f, 6.72f, 1.18f, 1u},
};

static float true_tof_ms(uint8_t index)
{
    float dx = ROBUST_TAG_X_M - ROBUST_ANCHORS[index].x;
    float dy = ROBUST_TAG_Y_M - ROBUST_ANCHORS[index].y;
    float dz = ROBUST_TAG_Z_M - ROBUST_ANCHORS[index].z;
    float range_m = sqrtf(dx * dx + dy * dy + dz * dz);
    return range_m / ROBUST_SPEED_MPS * 1000.0f;
}

static void fill_samples(UltrasonicSample *samples)
{
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        samples[i].anchor_id = i + 1u;
        samples[i].tof_ms = true_tof_ms(i);
        samples[i].time_s = (float)i * 0.3f;
    }
}

static int configure_core(uint8_t configured_speed_count)
{
    us_ls_core_init();
    sound_speed_init(340.0f);
    if (!us_ls_set_tag_z(ROBUST_TAG_Z_M))
    {
        return 0;
    }

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (!us_ls_set_anchor_full(
                i,
                ROBUST_ANCHORS[i].x,
                ROBUST_ANCHORS[i].y,
                ROBUST_ANCHORS[i].z,
                ROBUST_ANCHORS[i].addr))
        {
            return 0;
        }
        if (i < configured_speed_count &&
            !sound_speed_set(
                ROBUST_ANCHORS[i].addr,
                ROBUST_SPEED_MPS))
        {
            return 0;
        }
    }
    return 1;
}

static int solve_samples(
    UltrasonicSample *samples,
    uint8_t count,
    Position2D *position,
    UsLsDiagnostics *diagnostics)
{
    float x = -4.96f;
    float y = 3.36f;
    return us_process_measurements(
        samples,
        count,
        &x,
        &y,
        position,
        diagnostics);
}

int main(void)
{
    UltrasonicSample samples[US_ANCHOR_NUM];
    Position2D position;
    UsLsDiagnostics diagnostics;
    fill_samples(samples);

    /* bs_group 和核心都必须拒绝同一地址映射到不同槽位。 */
    bs_group_init();
    if (!bs_group_set(0, 0x1001u, 0.0f, 0.0f, 1.0f) ||
        bs_group_set(1, 0x1001u, -1.0f, 0.0f, 1.0f))
    {
        fprintf(stderr, "bs_group 重复地址检查失败\n");
        return 2;
    }
    us_ls_core_init();
    if (!us_ls_set_anchor_full(0, 0.0f, 0.0f, 1.0f, 0x1001u) ||
        us_ls_set_anchor_full(1, -1.0f, 0.0f, 1.0f, 0x1001u))
    {
        fprintf(stderr, "核心重复地址检查失败\n");
        return 3;
    }

    if (!configure_core(US_ANCHOR_NUM))
    {
        return 4;
    }
    samples[3].anchor_id = 3u;
    if (solve_samples(
            samples,
            US_ANCHOR_NUM,
            &position,
            &diagnostics) ||
        diagnostics.status != US_LS_STATUS_DUPLICATE_ANCHOR)
    {
        fprintf(stderr, "重复 anchor_id 未被拒绝\n");
        return 5;
    }
    fill_samples(samples);

    /* 少于三站和非法 TOF 必须有不同的失败原因。 */
    if (solve_samples(samples, 2u, &position, &diagnostics) ||
        diagnostics.status !=
            US_LS_STATUS_NOT_ENOUGH_MEASUREMENTS)
    {
        fprintf(stderr, "丢测不足三站未被拒绝\n");
        return 6;
    }
    samples[0].tof_ms = NAN;
    if (solve_samples(samples, 4u, &position, &diagnostics) ||
        diagnostics.status != US_LS_STATUS_INVALID_MEASUREMENT)
    {
        fprintf(stderr, "异常 TOF 未被拒绝\n");
        return 7;
    }
    fill_samples(samples);

    /* 坐标和地址分别缺失时必须明确区分。 */
    us_ls_core_init();
    sound_speed_init(ROBUST_SPEED_MPS);
    us_ls_set_tag_z(ROBUST_TAG_Z_M);
    if (solve_samples(samples, 3u, &position, &diagnostics) ||
        diagnostics.status != US_LS_STATUS_ANCHOR_NOT_CONFIGURED)
    {
        fprintf(stderr, "未配置基站坐标未被拒绝\n");
        return 8;
    }
    for (uint8_t i = 0; i < 3u; i++)
    {
        us_ls_set_anchor(
            i,
            ROBUST_ANCHORS[i].x,
            ROBUST_ANCHORS[i].y,
            ROBUST_ANCHORS[i].z);
    }
    if (solve_samples(samples, 3u, &position, &diagnostics) ||
        diagnostics.status !=
            US_LS_STATUS_ANCHOR_ADDRESS_NOT_CONFIGURED)
    {
        fprintf(stderr, "未配置基站地址未被拒绝\n");
        return 9;
    }

    /* 完全相同的水平基站坐标不具备二维可观性，阻尼不能掩盖该问题。 */
    us_ls_core_init();
    sound_speed_init(ROBUST_SPEED_MPS);
    us_ls_set_tag_z(ROBUST_TAG_Z_M);
    for (uint8_t i = 0; i < 3u; i++)
    {
        us_ls_set_anchor_full(
            i,
            0.0f,
            0.0f,
            1.2f,
            (uint16_t)(0x1100u + i));
        sound_speed_set(
            (uint16_t)(0x1100u + i),
            ROBUST_SPEED_MPS);
    }
    if (solve_samples(samples, 3u, &position, &diagnostics) ||
        diagnostics.status != US_LS_STATUS_SINGULAR_GEOMETRY)
    {
        fprintf(stderr, "退化基站几何未被拒绝\n");
        return 10;
    }

    /*
     * 只配置前三站声速，第四站应使用 340 m/s 回退，并通过 mask/计数暴露。
     */
    if (!configure_core(3u) ||
        !solve_samples(samples, 4u, &position, &diagnostics) ||
        diagnostics.sound_speed_fallback_count != 1u ||
        diagnostics.sound_speed_fallback_mask != (1u << 3))
    {
        fprintf(stderr, "默认声速回退状态未正确输出\n");
        return 11;
    }

    /*
     * 错误声速不会被算法自动“校正”，但诊断必须记录实际使用值，且回归应
     * 能观察到相对正确声速解的坐标变化。
     */
    if (!configure_core(US_ANCHOR_NUM))
    {
        return 12;
    }
    sound_speed_set(ROBUST_ANCHORS[0].addr, 300.0f);
    if (!solve_samples(samples, 4u, &position, &diagnostics) ||
        fabsf(diagnostics.sound_speed_mps[0] - 300.0f) > 1.0e-6f ||
        diagnostics.sound_speed_fallback_count != 0u)
    {
        fprintf(stderr, "错误声速诊断未记录实际使用值\n");
        return 13;
    }
    float wrong_speed_error_m = hypotf(
        position.x - ROBUST_TAG_X_M,
        position.y - ROBUST_TAG_Y_M);
    if (wrong_speed_error_m < 0.01f)
    {
        fprintf(stderr, "错误声速回归未产生可检测偏差\n");
        return 14;
    }

    /*
     * 合成一个 +0.8 m 单站异常。Huber 和 0.15 m 残差门限由测试显式开启；
     * 四站初解超限后应删除最大残差站，以三站恢复。
     */
    if (!configure_core(US_ANCHOR_NUM) ||
        !us_ls_set_robust_options(1u, 0.05f, 0.15f))
    {
        return 15;
    }
    samples[0].tof_ms +=
        0.8f / ROBUST_SPEED_MPS * 1000.0f;
    if (!solve_samples(samples, 4u, &position, &diagnostics) ||
        diagnostics.status != US_LS_STATUS_OK ||
        !diagnostics.huber_enabled ||
        !diagnostics.residual_gate_applied ||
        diagnostics.rejected_anchor_id != 1u ||
        diagnostics.used_num != 3u ||
        diagnostics.final_cost < 0.0f)
    {
        fprintf(stderr, "Huber/残差门限四站降三站失败\n");
        return 16;
    }

    float robust_error_m = hypotf(
        position.x - ROBUST_TAG_X_M,
        position.y - ROBUST_TAG_Y_M);
    if (robust_error_m > 0.01f)
    {
        fprintf(stderr, "剔除单站异常后位置未恢复\n");
        return 17;
    }

    /*
     * 三站不允许继续删除；同一异常在三站输入上应返回 residual_gate_rejected。
     */
    if (!configure_core(US_ANCHOR_NUM) ||
        !us_ls_set_robust_options(1u, 0.05f, 0.05f))
    {
        return 18;
    }
    fill_samples(samples);
    samples[0].tof_ms +=
        1.5f / ROBUST_SPEED_MPS * 1000.0f;
    if (solve_samples(samples, 3u, &position, &diagnostics) ||
        diagnostics.status !=
            US_LS_STATUS_RESIDUAL_GATE_REJECTED)
    {
        fprintf(stderr, "三站残差超限未拒绝\n");
        return 19;
    }

    /*
     * locator 还需把声速回退提升为帧统计和运行告警，而不仅是核心诊断位。
     */
    bs_group_init();
    sound_speed_init(340.0f);
    lora_control_init(0x2001u);
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        bs_group_set(
            i,
            ROBUST_ANCHORS[i].addr,
            ROBUST_ANCHORS[i].x,
            ROBUST_ANCHORS[i].y,
            ROBUST_ANCHORS[i].z);
        if (i < 3u)
        {
            sound_speed_set(
                ROBUST_ANCHORS[i].addr,
                ROBUST_SPEED_MPS);
        }
    }
    us_locator_init();
    us_locator_set_tag_z(ROBUST_TAG_Z_M);
    us_locator_set_timing_limits(2.0f, 2.0f);

    /*
     * 未知地址不能被强行映射到某个槽位。该报文只进入原始 TOF 上报和
     * unknown_anchor 统计，不应污染随后四站冷启动使用的量测集合。
     */
    us_locator_on_tof(
        0x7FFFu,
        true_tof_ms(0),
        0.0f);
    if (us_locator_get_stat()->cnt_unknown_anchor != 1u)
    {
        fprintf(stderr, "未知/错配基站地址未被拒绝\n");
        return 20;
    }

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        us_locator_on_tof(
            ROBUST_ANCHORS[i].addr,
            true_tof_ms(i),
            (float)i * 0.3f);
    }
    if (us_locator_get_stat()->
            cnt_sound_speed_fallback_frames != 1u ||
        us_locator_get_stat()->
            cnt_sound_speed_fallback_measurements != 1u)
    {
        fprintf(stderr, "locator 未统计声速回退帧\n");
        return 21;
    }

    printf(
        "[failure-robustness] wrong_speed_error=%.4f m, "
        "robust_error=%.6f m, fallback_mask=0x%02X\n",
        (double)wrong_speed_error_m,
        (double)robust_error_m,
        (unsigned)us_locator_get_diagnostics()->
            sound_speed_fallback_mask);
    return 0;
}
