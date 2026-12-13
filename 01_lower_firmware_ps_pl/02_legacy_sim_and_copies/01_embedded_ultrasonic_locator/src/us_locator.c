/*
 * us_locator.c - 超声定位滑动槽位、时间一致性和三基站降级调度
 *
 * 首次使用时间一致的四站量测完成冷启动；启动后每条新 TOF 都会触发新鲜度
 * 检查。过期槽位被清除，时间跨度过大的集合优先删除最旧基站，保留三站时
 * 允许降级解算，少于三站则明确丢弃。
 */

#include "../inc/us_locator.h"
#include "../inc/bs_group.h"
#include "../inc/lora_control.h"
#include "../inc/lora_send.h"
#include "../inc/us_ls_core.h"

#include "xil_printf.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static UltrasonicSample s_slots[US_GROUP_SIZE];
static uint8_t s_valid_mask = 0;
static uint8_t s_tracking_started = 0;
static float s_last_event_time_s = 0.0f;
static uint8_t s_has_last_event_time = 0;

static float s_x_last = -4.96f;
static float s_y_last = 3.36f;
static float s_max_time_span_s =
    US_LOCATOR_DEFAULT_MAX_TIME_SPAN_S;
static float s_stale_timeout_s =
    US_LOCATOR_DEFAULT_STALE_TIMEOUT_S;

static Position2D s_last_pos;
static UsLsDiagnostics s_last_diagnostics;
static UsLsStat s_stat;

extern LoraConfig lora_config;

/**
 * @brief 输出最近一次求解的机器可读诊断摘要和逐基站残差。
 *
 * 状态、迭代次数和最终代价在成功与失败路径上都输出；逐基站数组仅打印
 * diagnostics.used_num 个有效元素。这样现场日志可以区分几何失败、门限拒绝
 * 和正常收敛，也能把某个异常残差追溯到具体基站。这里输出的是三维斜距残差，
 * 单位为米，不应误解为 x/y 平面坐标误差。
 */
static void print_ls_diagnostics(
    const UsLsDiagnostics *diagnostics)
{
    printf(
        "[loc][diag] status=%s converged=%u iterations=%u "
        "final_cost=%.6f used_bs=%u\r\n",
        us_ls_status_string(diagnostics->status),
        (unsigned)diagnostics->converged,
        (unsigned)diagnostics->iteration_count,
        (double)diagnostics->final_cost,
        (unsigned)diagnostics->used_num);

    for (uint8_t i = 0;
         i < diagnostics->used_num && i < US_ANCHOR_NUM;
         i++)
    {
        printf(
            "[loc][diag][BS%u] speed=%.3f measured=%.6f "
            "predicted=%.6f residual=%.6f weight=%.4f\r\n",
            (unsigned)diagnostics->anchor_id[i],
            (double)diagnostics->sound_speed_mps[i],
            (double)diagnostics->measured_slant_m[i],
            (double)diagnostics->predicted_slant_m[i],
            (double)diagnostics->residual_m[i],
            (double)diagnostics->robust_weight[i]);
    }
}

static uint8_t count_valid_slots(uint8_t mask)
{
    uint8_t count = 0;
    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        if ((mask & (uint8_t)(1u << i)) != 0u)
        {
            count++;
        }
    }
    return count;
}

/**
 * @brief 计算当前有效槽位的时间跨度并找出最旧槽位。
 *
 * @return 有有效槽位时返回 1；mask 为空时返回 0。
 */
static int get_time_span(
    uint8_t mask,
    float *span_s,
    uint8_t *oldest_index)
{
    uint8_t found = 0;
    float oldest_time_s = 0.0f;
    float newest_time_s = 0.0f;
    uint8_t oldest = 0;

    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        if ((mask & (uint8_t)(1u << i)) == 0u)
        {
            continue;
        }

        float time_s = s_slots[i].time_s;
        if (!found || time_s < oldest_time_s)
        {
            oldest_time_s = time_s;
            oldest = i;
        }
        if (!found || time_s > newest_time_s)
        {
            newest_time_s = time_s;
        }
        found = 1;
    }

    if (!found)
    {
        return 0;
    }

    *span_s = newest_time_s - oldest_time_s;
    *oldest_index = oldest;
    return 1;
}

/**
 * @brief 清除相对当前事件已经超时的量测。
 *
 * 当前事件时间必须来自同一单调秒时钟。发生时间回退时上层会先清空全部槽位，
 * 因而这里不尝试猜测计时器回绕周期。
 */
static void remove_stale_slots(float current_time_s)
{
    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        uint8_t bit = (uint8_t)(1u << i);
        if ((s_valid_mask & bit) == 0u)
        {
            continue;
        }

        float age_s = current_time_s - s_slots[i].time_s;
        if (age_s > s_stale_timeout_s)
        {
            s_valid_mask &= (uint8_t)~bit;
            s_stat.cnt_stale_removed++;
        }
    }
}

/**
 * @brief 删除最旧槽位直到满足时间跨度，或不足三站。
 *
 * 四站超限时先降为三站，而不是整帧丢弃；若三站本身仍超限，只能继续删除
 * 最旧量测并拒绝本帧，防止为了维持数量而混用明显不同时间的位置。
 */
static uint8_t enforce_time_span(uint8_t *removed_any)
{
    uint8_t count = count_valid_slots(s_valid_mask);
    float span_s = 0.0f;
    uint8_t oldest_index = 0;

    *removed_any = 0;
    while (count >= US_MIN_VALID_NUM &&
           get_time_span(
               s_valid_mask,
               &span_s,
               &oldest_index) &&
           span_s > s_max_time_span_s)
    {
        s_valid_mask &=
            (uint8_t)~(uint8_t)(1u << oldest_index);
        s_stat.cnt_span_anchor_removed++;
        *removed_any = 1;
        count--;
    }

    return count;
}

static int sync_anchors_from_bs_group(void)
{
    uint8_t count = bs_group_get_count();
    if (count < US_MIN_VALID_NUM)
    {
        return 0;
    }

    for (uint8_t i = 0; i < count && i < US_ANCHOR_NUM; i++)
    {
        const BsEntry *base_station = bs_group_get(i);
        if (base_station == NULL ||
            !us_ls_set_anchor_full(
                i,
                base_station->x,
                base_station->y,
                base_station->z,
                base_station->addr))
        {
            return 0;
        }
    }

    return 1;
}

void us_locator_init(void)
{
    memset(s_slots, 0, sizeof(s_slots));
    memset(&s_last_pos, 0, sizeof(s_last_pos));
    memset(&s_last_diagnostics, 0, sizeof(s_last_diagnostics));
    memset(&s_stat, 0, sizeof(s_stat));

    s_valid_mask = 0;
    s_tracking_started = 0;
    s_last_event_time_s = 0.0f;
    s_has_last_event_time = 0;
    s_x_last = -4.96f;
    s_y_last = 3.36f;
    s_max_time_span_s =
        US_LOCATOR_DEFAULT_MAX_TIME_SPAN_S;
    s_stale_timeout_s =
        US_LOCATOR_DEFAULT_STALE_TIMEOUT_S;

    /*
     * 核心配置属于定位器生命周期的一部分。初始化会清除旧 Tag 高度和基站
     * 配置，调用方必须在此之后重新设置高度；基站坐标会在每次解算前同步。
     */
    us_ls_core_init();
    xil_printf("[us_locator] init done, tag_z requires runtime config\r\n");
}

int us_locator_set_tag_z(float tag_z_m)
{
    return us_ls_set_tag_z(tag_z_m);
}

int us_locator_set_timing_limits(
    float max_time_span_s,
    float stale_timeout_s)
{
    if (!isfinite(max_time_span_s) || max_time_span_s <= 0.0f ||
        !isfinite(stale_timeout_s) || stale_timeout_s <= 0.0f)
    {
        return 0;
    }

    s_max_time_span_s = max_time_span_s;
    s_stale_timeout_s = stale_timeout_s;
    return 1;
}

int us_locator_set_robust_options(
    uint8_t enable_huber,
    float huber_delta_m,
    float residual_gate_m)
{
    return us_ls_set_robust_options(
        enable_huber,
        huber_delta_m,
        residual_gate_m);
}

void us_locator_on_tof(
    uint16_t bs_addr,
    float tof_ms,
    float timestamp_s)
{
    uint8_t count = bs_group_get_count();
    uint8_t found_index = 0xFF;

    for (uint8_t i = 0; i < count; i++)
    {
        const BsEntry *base_station = bs_group_get(i);
        if (base_station != NULL && base_station->addr == bs_addr)
        {
            found_index = i;
            break;
        }
    }

    if (found_index == 0xFF || found_index >= US_GROUP_SIZE)
    {
        s_stat.cnt_unknown_anchor++;
        lora_send_raw_tof(
            lora_config.address,
            bs_addr,
            tof_ms,
            0xFF,
            s_valid_mask);
        return;
    }

    if (!isfinite(tof_ms) || tof_ms <= 0.0f ||
        !isfinite(timestamp_s))
    {
        s_stat.cnt_invalid_measurement++;
        return;
    }

    /*
     * 时间回退通常表示设备重启、计时器回绕或混入另一时钟。无法安全推断旧
     * 槽位年龄，因此清空聚合状态并重新执行四站冷启动，而不是继续混帧。
     */
    if (s_has_last_event_time &&
        timestamp_s < s_last_event_time_s)
    {
        memset(s_slots, 0, sizeof(s_slots));
        s_valid_mask = 0;
        s_tracking_started = 0;
        s_stat.cnt_timestamp_reset++;
    }
    s_last_event_time_s = timestamp_s;
    s_has_last_event_time = 1;

    s_slots[found_index].anchor_id = found_index + 1u;
    s_slots[found_index].tof_ms = tof_ms;
    s_slots[found_index].time_s = timestamp_s;
    s_valid_mask |= (uint8_t)(1u << found_index);

    lora_send_raw_tof(
        lora_config.address,
        bs_addr,
        tof_ms,
        found_index,
        s_valid_mask);

    remove_stale_slots(timestamp_s);
    uint8_t span_removed = 0;
    uint8_t fresh_count = enforce_time_span(&span_removed);

    if (!s_tracking_started)
    {
        /*
         * 冷启动仍要求时间一致的四站，避免首次位置由较弱的三站几何决定。
         * 启动后才允许在单站过期或跨度超限时降级。
         */
        if (fresh_count != US_ANCHOR_NUM)
        {
            return;
        }
        s_tracking_started = 1;
        xil_printf(
            "[us_locator] coherent four-anchor set ready, start tracking\r\n");
    }

    if (fresh_count < US_MIN_VALID_NUM)
    {
        s_stat.cnt_not_enough_fresh++;
        if (span_removed)
        {
            s_stat.cnt_time_span_drop++;
        }
        s_stat.cnt_drop++;
        return;
    }

    UltrasonicSample measurements[US_ANCHOR_NUM];
    uint8_t measurement_count = 0;

    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        if ((s_valid_mask & (uint8_t)(1u << i)) != 0u)
        {
            measurements[measurement_count] = s_slots[i];
            measurement_count++;
        }
    }

    if (measurement_count < US_MIN_VALID_NUM)
    {
        s_stat.cnt_not_enough_fresh++;
        s_stat.cnt_drop++;
        return;
    }
    if (!sync_anchors_from_bs_group())
    {
        s_stat.cnt_config_error++;
        s_stat.cnt_drop++;
        return;
    }

    s_stat.cnt_group_total++;
    Position2D position;
    UsLsDiagnostics diagnostics;
    int solved = us_process_measurements(
        measurements,
        measurement_count,
        &s_x_last,
        &s_y_last,
        &position,
        &diagnostics);
    s_last_diagnostics = diagnostics;
    print_ls_diagnostics(&diagnostics);

    if (diagnostics.sound_speed_fallback_count > 0u)
    {
        s_stat.cnt_sound_speed_fallback_frames++;
        s_stat.cnt_sound_speed_fallback_measurements +=
            diagnostics.sound_speed_fallback_count;
        printf(
            "[loc][WARN] default sound speed fallback: "
            "count=%u anchor_mask=0x%02X\r\n",
            (unsigned)diagnostics.sound_speed_fallback_count,
            (unsigned)diagnostics.sound_speed_fallback_mask);
    }

    if (!solved || !position.valid)
    {
        if (diagnostics.status ==
            US_LS_STATUS_RESIDUAL_GATE_REJECTED)
        {
            s_stat.cnt_residual_gate_rejected++;
        }
        s_stat.cnt_ls_failure++;
        s_stat.cnt_drop++;
        xil_printf(
            "[loc][WARN] LS failed: %s\r\n",
            us_ls_status_string(diagnostics.status));
        return;
    }

    if (position.x < FIELD_X_MIN || position.x > FIELD_X_MAX ||
        position.y < FIELD_Y_MIN || position.y > FIELD_Y_MAX)
    {
        s_stat.cnt_boundary_drop++;
        s_stat.cnt_drop++;
        printf(
            "[loc][WARN] out of field x=%.3f y=%.3f, drop\r\n",
            (double)position.x,
            (double)position.y);
        return;
    }

    s_x_last = position.x;
    s_y_last = position.y;
    s_last_pos = position;
    s_stat.cnt_solve_ok++;

    if (position.used_num == US_ANCHOR_NUM)
    {
        s_stat.cnt_solve_4valid++;
    }
    else
    {
        s_stat.cnt_solve_3valid++;
    }

    float tag_z_m = 0.0f;
    if (!us_ls_get_tag_z(&tag_z_m))
    {
        /* 正常路径不会发生；保留检查防止未来接口改动导致上报错误 z。 */
        s_stat.cnt_ls_failure++;
        s_stat.cnt_drop++;
        return;
    }

    lora_send_coord_report(
        lora_config.address,
        position.x,
        position.y,
        tag_z_m,
        0x01);

    printf(
        "[loc] x=%.3f y=%.3f z=%.3f used_bs=%u "
        "span=%.3f rms_res=%.4f max_res=%.4f\r\n",
        (double)position.x,
        (double)position.y,
        (double)tag_z_m,
        (unsigned)position.used_num,
        (double)diagnostics.measurement_time_span_s,
        (double)diagnostics.residual_rms_m,
        (double)diagnostics.max_abs_residual_m);
}

const Position2D *us_locator_get_pos(void)
{
    return &s_last_pos;
}

const UsLsStat *us_locator_get_stat(void)
{
    return &s_stat;
}

const UsLsDiagnostics *us_locator_get_diagnostics(void)
{
    return &s_last_diagnostics;
}
