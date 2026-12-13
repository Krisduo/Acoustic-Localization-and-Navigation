/*
 * test_locator_reliability.c - 时间门限、三站降级和运行时配置回归
 *
 * 测试先用四站启动，再让一个槽位超时，验证定位器使用剩余三站继续解算；
 * 随后制造时间回退，验证旧槽位被清空且必须重新完成四站冷启动。
 */

#include "../inc/bs_group.h"
#include "../inc/lora_control.h"
#include "../inc/sound_speed.h"
#include "../inc/us_locator.h"

#include <math.h>
#include <stdio.h>

#define REL_SPEED_MPS 343.0f
#define REL_TAG_X_M (-5.410f)
#define REL_TAG_Y_M 3.360f
#define REL_TAG_Z_M 0.500f

static const BsEntry REL_ANCHORS[US_ANCHOR_NUM] = {
    {0x1001u, 0.00f, 0.00f, 1.21f, 1u},
    {0x1002u, -9.92f, 0.00f, 1.23f, 1u},
    {0x1003u, -9.92f, 6.72f, 1.27f, 1u},
    {0x1004u, 0.00f, 6.72f, 1.18f, 1u},
};

static float tof_ms(uint8_t index)
{
    float dx = REL_TAG_X_M - REL_ANCHORS[index].x;
    float dy = REL_TAG_Y_M - REL_ANCHORS[index].y;
    float dz = REL_TAG_Z_M - REL_ANCHORS[index].z;
    return sqrtf(dx * dx + dy * dy + dz * dz) /
        REL_SPEED_MPS * 1000.0f;
}

int main(void)
{
    bs_group_init();
    sound_speed_init(REL_SPEED_MPS);
    lora_control_init(0x2001u);

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (!bs_group_set(
                i,
                REL_ANCHORS[i].addr,
                REL_ANCHORS[i].x,
                REL_ANCHORS[i].y,
                REL_ANCHORS[i].z) ||
            !sound_speed_set(
                REL_ANCHORS[i].addr,
                REL_SPEED_MPS))
        {
            return 2;
        }
    }

    us_locator_init();
    if (!us_locator_set_tag_z(REL_TAG_Z_M) ||
        !us_locator_set_timing_limits(1.0f, 1.0f))
    {
        return 3;
    }

    const float startup_times[US_ANCHOR_NUM] = {
        0.0f, 0.3f, 0.6f, 0.9f
    };
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        us_locator_on_tof(
            REL_ANCHORS[i].addr,
            tof_ms(i),
            startup_times[i]);
    }

    if (us_locator_get_stat()->cnt_solve_4valid != 1u)
    {
        fprintf(stderr, "四站冷启动失败\n");
        return 4;
    }

    /*
     * t=1.4 时 BS2 的年龄为 1.1 s，超过 1.0 s 超时门限；BS1 刚更新，
     * BS3/BS4 仍新鲜，因此应以 BS1/BS3/BS4 三站降级解算。
     */
    us_locator_on_tof(
        REL_ANCHORS[0].addr,
        tof_ms(0),
        1.4f);

    const UsLsStat *statistics = us_locator_get_stat();
    const UsLsDiagnostics *diagnostics =
        us_locator_get_diagnostics();
    if (statistics->cnt_solve_3valid != 1u ||
        statistics->cnt_stale_removed < 1u ||
        diagnostics->used_num != 3u ||
        diagnostics->measurement_time_span_s > 1.0f)
    {
        fprintf(stderr, "三站超时降级策略未生效\n");
        return 5;
    }

    uint32_t solved_before_reset = statistics->cnt_solve_ok;
    us_locator_on_tof(
        REL_ANCHORS[0].addr,
        tof_ms(0),
        0.1f);

    statistics = us_locator_get_stat();
    if (statistics->cnt_timestamp_reset != 1u ||
        statistics->cnt_solve_ok != solved_before_reset)
    {
        fprintf(stderr, "时间回退后未重新进入四站冷启动\n");
        return 6;
    }

    printf(
        "[reliability-timeout] four=%u three=%u stale_removed=%u "
        "timestamp_reset=%u\n",
        (unsigned)statistics->cnt_solve_4valid,
        (unsigned)statistics->cnt_solve_3valid,
        (unsigned)statistics->cnt_stale_removed,
        (unsigned)statistics->cnt_timestamp_reset);

    /*
     * 第二阶段使用很长的超时门限，确保量测不会因 stale 被删除；更新 BS4
     * 后四站跨度为 1.2 s，超过 1.0 s 门限。删除最旧 BS1 后，剩余三站跨度
     * 为 0.9 s，应触发由“时间跨度”导致的三站降级。
     */
    us_locator_init();
    if (!us_locator_set_tag_z(REL_TAG_Z_M) ||
        !us_locator_set_timing_limits(1.0f, 10.0f))
    {
        return 7;
    }
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        us_locator_on_tof(
            REL_ANCHORS[i].addr,
            tof_ms(i),
            startup_times[i]);
    }
    us_locator_on_tof(
        REL_ANCHORS[3].addr,
        tof_ms(3),
        1.2f);

    statistics = us_locator_get_stat();
    diagnostics = us_locator_get_diagnostics();
    if (statistics->cnt_solve_4valid != 1u ||
        statistics->cnt_solve_3valid != 1u ||
        statistics->cnt_span_anchor_removed != 1u ||
        statistics->cnt_stale_removed != 0u ||
        diagnostics->used_num != 3u ||
        diagnostics->measurement_time_span_s > 1.0f)
    {
        fprintf(stderr, "时间跨度三站降级策略未生效\n");
        return 8;
    }

    printf(
        "[reliability-span] four=%u three=%u span_removed=%u "
        "span=%.3f s\n",
        (unsigned)statistics->cnt_solve_4valid,
        (unsigned)statistics->cnt_solve_3valid,
        (unsigned)statistics->cnt_span_anchor_removed,
        (double)diagnostics->measurement_time_span_s);
    return 0;
}
