/*
 * us_ls_core.c - 超声 height-aware 最小二乘定位核心
 *
 * 输入 TOF 先按各基站等效声速转换为三维传播斜距，再使用包含
 * (tag_z-anchor_z)² 的残差模型估计二维 x/y。Tag 高度、基站坐标、实际量测
 * 数量和逐基站残差均通过显式接口管理，便于 C/Python 同帧核对。
 */

#include "../inc/us_ls_core.h"
#include "../inc/sound_speed.h"

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct
{
    float x;
    float y;
    float z;
    uint8_t configured;
} Anchor3D;

static Anchor3D g_anchor[US_ANCHOR_NUM];
static uint16_t g_anchor_addr[US_ANCHOR_NUM];
static uint8_t g_anchor_addr_configured[US_ANCHOR_NUM];
static float g_tag_z_m = 0.0f;
static uint8_t g_tag_z_configured = 0;
static uint8_t g_huber_enabled = 0;
static float g_huber_delta_m = 0.0f;
static float g_residual_gate_m = 0.0f;

static void reset_diagnostics(UsLsDiagnostics *diagnostics)
{
    if (diagnostics == NULL)
    {
        return;
    }

    memset(diagnostics, 0, sizeof(*diagnostics));
    diagnostics->status = US_LS_STATUS_NONE;
}

static int fail_with_status(
    UsLsDiagnostics *diagnostics,
    UsLsStatus status)
{
    if (diagnostics != NULL)
    {
        diagnostics->status = status;
    }
    return 0;
}

void us_ls_core_init(void)
{
    memset(g_anchor, 0, sizeof(g_anchor));
    memset(g_anchor_addr, 0, sizeof(g_anchor_addr));
    memset(
        g_anchor_addr_configured,
        0,
        sizeof(g_anchor_addr_configured));
    g_tag_z_m = 0.0f;
    g_tag_z_configured = 0;
    g_huber_enabled = 0;
    g_huber_delta_m = 0.0f;
    g_residual_gate_m = 0.0f;
}

int us_ls_set_tag_z(float tag_z_m)
{
    if (!isfinite(tag_z_m))
    {
        return 0;
    }

    g_tag_z_m = tag_z_m;
    g_tag_z_configured = 1;
    return 1;
}

int us_ls_get_tag_z(float *tag_z_m)
{
    if (tag_z_m == NULL || !g_tag_z_configured)
    {
        return 0;
    }

    *tag_z_m = g_tag_z_m;
    return 1;
}

int us_ls_set_robust_options(
    uint8_t enable_huber,
    float huber_delta_m,
    float residual_gate_m)
{
    if ((enable_huber != 0u &&
         (!isfinite(huber_delta_m) || huber_delta_m <= 0.0f)) ||
        !isfinite(residual_gate_m) ||
        residual_gate_m < 0.0f)
    {
        return 0;
    }

    g_huber_enabled = (enable_huber != 0u) ? 1u : 0u;
    g_huber_delta_m =
        g_huber_enabled ? huber_delta_m : 0.0f;
    g_residual_gate_m = residual_gate_m;
    return 1;
}

int us_ls_set_anchor(uint8_t id, float x, float y, float z)
{
    if (id >= US_ANCHOR_NUM ||
        !isfinite(x) || !isfinite(y) || !isfinite(z))
    {
        return 0;
    }

    g_anchor[id].x = x;
    g_anchor[id].y = y;
    g_anchor[id].z = z;
    g_anchor[id].configured = 1;
    return 1;
}

int us_ls_set_anchor_full(
    uint8_t id,
    float x,
    float y,
    float z,
    uint16_t addr)
{
    if (id >= US_ANCHOR_NUM)
    {
        return 0;
    }

    /*
     * 一个通信地址只能对应一个几何基站。否则 locator 虽然能按地址找到某个
     * 槽位，核心却可能查询另一槽位的声速，形成难以察觉的地址错配。
     */
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (i != id && g_anchor_addr_configured[i] &&
            g_anchor_addr[i] == addr)
        {
            return 0;
        }
    }

    if (!us_ls_set_anchor(id, x, y, z))
    {
        return 0;
    }
    g_anchor_addr[id] = addr;
    g_anchor_addr_configured[id] = 1;
    return 1;
}

/**
 * @brief 将 ms TOF 转为三维传播斜距。
 *
 * 这里只进行单位和声速换算，不进行“水平距离补偿”。高度差由后续几何残差
 * 统一处理，避免先转水平距离后又在模型中重复补偿。
 */
static float tof_ms_to_slant_range_m(
    uint8_t anchor_index,
    float tof_ms,
    float *sound_speed_mps_out,
    uint8_t *used_default_fallback_out)
{
    if (anchor_index >= US_ANCHOR_NUM ||
        !isfinite(tof_ms) || tof_ms <= 0.0f)
    {
        return 0.0f;
    }

    float sound_speed_mps = 0.0f;
    uint8_t used_default_fallback = 0;
    if (!sound_speed_get_with_status(
            g_anchor_addr[anchor_index],
            &sound_speed_mps,
            &used_default_fallback))
    {
        return 0.0f;
    }

    if (!isfinite(sound_speed_mps) || sound_speed_mps <= 0.0f)
    {
        return 0.0f;
    }

    *sound_speed_mps_out = sound_speed_mps;
    *used_default_fallback_out = used_default_fallback;
    return sound_speed_mps * tof_ms / 1000.0f;
}

/**
 * @brief 在已验证输入上执行带阻尼高斯-牛顿迭代。
 *
 * 返回状态码而不是布尔值，使上层能够区分几何奇异和非有限数值。达到最大
 * 迭代次数但仍保持有限解时允许输出，同时通过 converged=0 暴露未收敛状态。
 */
static UsLsStatus solve_xy(
    const uint8_t *anchor_index,
    const float *slant_range_m,
    uint8_t count,
    float *x_io,
    float *y_io,
    UsLsDiagnostics *diagnostics)
{
    float x = *x_io;
    float y = *y_io;

    if (!isfinite(x) || !isfinite(y))
    {
        return US_LS_STATUS_NONFINITE_RESULT;
    }

    diagnostics->converged = 0;
    diagnostics->iteration_count = 0;

    for (uint8_t iteration = 0;
         iteration < US_LS_MAX_ITER;
         iteration++)
    {
        float h00 = US_LS_DAMPING;
        float h01 = 0.0f;
        float h11 = US_LS_DAMPING;
        float geometry_h00 = 0.0f;
        float geometry_h01 = 0.0f;
        float geometry_h11 = 0.0f;
        float g0 = 0.0f;
        float g1 = 0.0f;

        for (uint8_t i = 0; i < count; i++)
        {
            uint8_t id = anchor_index[i];
            float dx = x - g_anchor[id].x;
            float dy = y - g_anchor[id].y;
            float dz = g_tag_z_m - g_anchor[id].z;

            /*
             * 量测是三维斜距，因此预测量必须保留高度差。这里只估计 x/y，
             * Jacobian 相应只包含预测斜距对 x 和 y 的偏导。
             */
            float predicted_m =
                sqrtf(dx * dx + dy * dy + dz * dz);

            if (!isfinite(predicted_m) || predicted_m < 1.0e-6f)
            {
                return US_LS_STATUS_NONFINITE_RESULT;
            }

            float residual_m = predicted_m - slant_range_m[i];
            float jx = dx / predicted_m;
            float jy = dy / predicted_m;
            float weight = 1.0f;

            /*
             * Huber 仅在调用方显式启用时参与 IRLS。小残差保持普通 LS 权重，
             * 大残差权重按 delta/|r| 衰减，不使用当前五点自动选择 delta。
             */
            if (g_huber_enabled &&
                fabsf(residual_m) > g_huber_delta_m)
            {
                weight =
                    g_huber_delta_m / fabsf(residual_m);
            }

            h00 += weight * jx * jx;
            h01 += weight * jx * jy;
            h11 += weight * jy * jy;
            geometry_h00 += weight * jx * jx;
            geometry_h01 += weight * jx * jy;
            geometry_h11 += weight * jy * jy;
            g0 += weight * jx * residual_m;
            g1 += weight * jy * residual_m;
        }

        /*
         * 几何退化必须在加入 LM 阻尼前判断。若直接检查加阻尼后的矩阵，
         * lambda I 会让完全秩亏的基站布局看起来仍可逆，从而掩盖不可观方向。
         */
        float geometry_det =
            geometry_h00 * geometry_h11 -
            geometry_h01 * geometry_h01;
        float geometry_trace =
            geometry_h00 + geometry_h11;
        if (!isfinite(geometry_det) ||
            !isfinite(geometry_trace) ||
            geometry_trace <= 0.0f ||
            geometry_det <=
                US_LS_GEOMETRY_REL_DET_MIN *
                geometry_trace * geometry_trace)
        {
            return US_LS_STATUS_SINGULAR_GEOMETRY;
        }

        float determinant = h00 * h11 - h01 * h01;
        if (!isfinite(determinant) || fabsf(determinant) < 1.0e-9f)
        {
            return US_LS_STATUS_SINGULAR_GEOMETRY;
        }

        float inverse_00 = h11 / determinant;
        float inverse_01 = -h01 / determinant;
        float inverse_11 = h00 / determinant;
        float delta_x = -(inverse_00 * g0 + inverse_01 * g1);
        float delta_y = -(inverse_01 * g0 + inverse_11 * g1);

        if (!isfinite(delta_x) || !isfinite(delta_y))
        {
            return US_LS_STATUS_NONFINITE_RESULT;
        }

        x += delta_x;
        y += delta_y;
        diagnostics->iteration_count = iteration + 1u;

        if ((delta_x * delta_x + delta_y * delta_y) <
            US_LS_EPS * US_LS_EPS)
        {
            diagnostics->converged = 1;
            break;
        }
    }

    if (!isfinite(x) || !isfinite(y))
    {
        return US_LS_STATUS_NONFINITE_RESULT;
    }

    *x_io = x;
    *y_io = y;
    return US_LS_STATUS_OK;
}

/**
 * @brief 在最终解上计算逐基站预测斜距和残差。
 *
 * 诊断在求解结束后重新计算，不能复用最后一次迭代更新前的残差，否则 C 与
 * Python 对照会出现一个迭代步的口径差异。
 */
static UsLsStatus fill_residual_diagnostics(
    const uint8_t *anchor_index,
    const float *slant_range_m,
    const float *sound_speed_mps,
    const uint8_t *used_default_fallback,
    uint8_t count,
    float x,
    float y,
    UsLsDiagnostics *diagnostics)
{
    float sum_squared_m2 = 0.0f;
    float max_abs_m = 0.0f;
    float final_cost = 0.0f;

    for (uint8_t i = 0; i < count; i++)
    {
        uint8_t id = anchor_index[i];
        float dx = x - g_anchor[id].x;
        float dy = y - g_anchor[id].y;
        float dz = g_tag_z_m - g_anchor[id].z;
        float predicted_m =
            sqrtf(dx * dx + dy * dy + dz * dz);
        float residual_m = predicted_m - slant_range_m[i];

        if (!isfinite(predicted_m) || !isfinite(residual_m))
        {
            return US_LS_STATUS_NONFINITE_RESULT;
        }

        diagnostics->anchor_id[i] = id + 1u;
        diagnostics->sound_speed_mps[i] = sound_speed_mps[i];
        diagnostics->measured_slant_m[i] = slant_range_m[i];
        diagnostics->predicted_slant_m[i] = predicted_m;
        diagnostics->residual_m[i] = residual_m;

        sum_squared_m2 += residual_m * residual_m;
        float absolute_residual_m = fabsf(residual_m);
        float robust_weight = 1.0f;
        if (g_huber_enabled &&
            absolute_residual_m > g_huber_delta_m)
        {
            robust_weight =
                g_huber_delta_m / absolute_residual_m;
            final_cost += g_huber_delta_m *
                (absolute_residual_m -
                 0.5f * g_huber_delta_m);
        }
        else
        {
            final_cost +=
                0.5f * residual_m * residual_m;
        }
        diagnostics->robust_weight[i] = robust_weight;

        if (used_default_fallback[i])
        {
            diagnostics->sound_speed_fallback_count++;
            diagnostics->sound_speed_fallback_mask |=
                (uint8_t)(1u << id);
        }

        if (absolute_residual_m > max_abs_m)
        {
            max_abs_m = absolute_residual_m;
        }
    }

    diagnostics->sum_squared_residual_m2 = sum_squared_m2;
    diagnostics->residual_rms_m =
        sqrtf(sum_squared_m2 / (float)count);
    diagnostics->max_abs_residual_m = max_abs_m;
    diagnostics->final_cost = final_cost;
    diagnostics->huber_enabled = g_huber_enabled;
    diagnostics->huber_delta_m = g_huber_delta_m;
    diagnostics->residual_gate_m = g_residual_gate_m;
    return US_LS_STATUS_OK;
}

int us_process_measurements(
    const UltrasonicSample *samples,
    uint8_t sample_count,
    float *x_last,
    float *y_last,
    Position2D *out_pos,
    UsLsDiagnostics *out_diagnostics)
{
    UsLsDiagnostics local_diagnostics;
    UsLsDiagnostics *diagnostics =
        (out_diagnostics != NULL) ? out_diagnostics : &local_diagnostics;
    uint8_t anchor_index[US_ANCHOR_NUM];
    float slant_range_m[US_ANCHOR_NUM];
    float sound_speed_mps[US_ANCHOR_NUM];
    uint8_t used_default_fallback[US_ANCHOR_NUM];
    float measurement_time_s[US_ANCHOR_NUM];
    uint8_t seen_anchor_mask = 0;
    float oldest_time_s = 0.0f;
    float newest_time_s = 0.0f;

    reset_diagnostics(diagnostics);

    if (out_pos != NULL)
    {
        memset(out_pos, 0, sizeof(*out_pos));
    }

    if (samples == NULL || x_last == NULL || y_last == NULL ||
        out_pos == NULL || sample_count < US_MIN_VALID_NUM ||
        sample_count > US_ANCHOR_NUM)
    {
        return fail_with_status(
            diagnostics,
            (sample_count < US_MIN_VALID_NUM)
                ? US_LS_STATUS_NOT_ENOUGH_MEASUREMENTS
                : US_LS_STATUS_INVALID_ARGUMENT);
    }

    if (!g_tag_z_configured)
    {
        return fail_with_status(
            diagnostics,
            US_LS_STATUS_TAG_Z_NOT_CONFIGURED);
    }

    for (uint8_t i = 0; i < sample_count; i++)
    {
        uint8_t anchor_id = samples[i].anchor_id;

        if (anchor_id < 1u || anchor_id > US_ANCHOR_NUM ||
            !isfinite(samples[i].tof_ms) ||
            samples[i].tof_ms <= 0.0f ||
            !isfinite(samples[i].time_s))
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_INVALID_MEASUREMENT);
        }

        uint8_t id = anchor_id - 1u;
        uint8_t anchor_bit = (uint8_t)(1u << id);

        if ((seen_anchor_mask & anchor_bit) != 0u)
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_DUPLICATE_ANCHOR);
        }
        if (!g_anchor[id].configured)
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_ANCHOR_NOT_CONFIGURED);
        }
        if (!g_anchor_addr_configured[id])
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_ANCHOR_ADDRESS_NOT_CONFIGURED);
        }

        float distance_m =
            tof_ms_to_slant_range_m(
                id,
                samples[i].tof_ms,
                &sound_speed_mps[i],
                &used_default_fallback[i]);
        if (!isfinite(distance_m) || distance_m <= 0.0f)
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_INVALID_MEASUREMENT);
        }

        seen_anchor_mask |= anchor_bit;
        anchor_index[i] = id;
        slant_range_m[i] = distance_m;
        measurement_time_s[i] = samples[i].time_s;

        if (i == 0u || samples[i].time_s < oldest_time_s)
        {
            oldest_time_s = samples[i].time_s;
        }
        if (i == 0u || samples[i].time_s > newest_time_s)
        {
            newest_time_s = samples[i].time_s;
        }
    }

    diagnostics->used_num = sample_count;
    diagnostics->tag_z_m = g_tag_z_m;
    diagnostics->newest_time_s = newest_time_s;
    diagnostics->measurement_time_span_s =
        newest_time_s - oldest_time_s;

    float x = *x_last;
    float y = *y_last;
    UsLsStatus status = solve_xy(
        anchor_index,
        slant_range_m,
        sample_count,
        &x,
        &y,
        diagnostics);

    if (status != US_LS_STATUS_OK)
    {
        return fail_with_status(diagnostics, status);
    }

    status = fill_residual_diagnostics(
        anchor_index,
        slant_range_m,
        sound_speed_mps,
        used_default_fallback,
        sample_count,
        x,
        y,
        diagnostics);
    if (status != US_LS_STATUS_OK)
    {
        return fail_with_status(diagnostics, status);
    }

    /*
     * 残差门限默认关闭。启用后只允许四站删除一次最大残差基站，避免反复剔除
     * 直到产生看似完美但缺乏约束的解。三站仍超限则整帧拒绝。
     */
    if (g_residual_gate_m > 0.0f &&
        diagnostics->max_abs_residual_m > g_residual_gate_m)
    {
        float pre_gate_max_abs_residual_m =
            diagnostics->max_abs_residual_m;
        uint8_t drop_index = 0;
        for (uint8_t i = 1; i < sample_count; i++)
        {
            if (fabsf(diagnostics->residual_m[i]) >
                fabsf(diagnostics->residual_m[drop_index]))
            {
                drop_index = i;
            }
        }
        uint8_t rejected_anchor_id =
            diagnostics->anchor_id[drop_index];

        if (sample_count <= US_MIN_VALID_NUM)
        {
            diagnostics->residual_gate_applied = 1;
            diagnostics->rejected_anchor_id =
                rejected_anchor_id;
            diagnostics->pre_gate_max_abs_residual_m =
                pre_gate_max_abs_residual_m;
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_RESIDUAL_GATE_REJECTED);
        }

        for (uint8_t i = drop_index;
             i + 1u < sample_count;
             i++)
        {
            anchor_index[i] = anchor_index[i + 1u];
            slant_range_m[i] = slant_range_m[i + 1u];
            sound_speed_mps[i] = sound_speed_mps[i + 1u];
            used_default_fallback[i] =
                used_default_fallback[i + 1u];
            measurement_time_s[i] =
                measurement_time_s[i + 1u];
        }
        sample_count--;

        reset_diagnostics(diagnostics);
        diagnostics->used_num = sample_count;
        diagnostics->tag_z_m = g_tag_z_m;
        diagnostics->residual_gate_applied = 1;
        diagnostics->rejected_anchor_id =
            rejected_anchor_id;
        diagnostics->pre_gate_max_abs_residual_m =
            pre_gate_max_abs_residual_m;

        oldest_time_s = measurement_time_s[0];
        newest_time_s = measurement_time_s[0];
        for (uint8_t i = 1; i < sample_count; i++)
        {
            if (measurement_time_s[i] < oldest_time_s)
            {
                oldest_time_s = measurement_time_s[i];
            }
            if (measurement_time_s[i] > newest_time_s)
            {
                newest_time_s = measurement_time_s[i];
            }
        }
        diagnostics->newest_time_s = newest_time_s;
        diagnostics->measurement_time_span_s =
            newest_time_s - oldest_time_s;

        status = solve_xy(
            anchor_index,
            slant_range_m,
            sample_count,
            &x,
            &y,
            diagnostics);
        if (status != US_LS_STATUS_OK)
        {
            return fail_with_status(diagnostics, status);
        }
        status = fill_residual_diagnostics(
            anchor_index,
            slant_range_m,
            sound_speed_mps,
            used_default_fallback,
            sample_count,
            x,
            y,
            diagnostics);
        diagnostics->residual_gate_applied = 1;
        diagnostics->rejected_anchor_id =
            rejected_anchor_id;
        diagnostics->pre_gate_max_abs_residual_m =
            pre_gate_max_abs_residual_m;

        if (status != US_LS_STATUS_OK)
        {
            return fail_with_status(diagnostics, status);
        }
        if (diagnostics->max_abs_residual_m >
            g_residual_gate_m)
        {
            return fail_with_status(
                diagnostics,
                US_LS_STATUS_RESIDUAL_GATE_REJECTED);
        }
    }

    diagnostics->status = US_LS_STATUS_OK;
    out_pos->x = x;
    out_pos->y = y;
    out_pos->time_s = newest_time_s;
    out_pos->valid = 1;
    out_pos->used_num = sample_count;
    return 1;
}

int us_process_one_group(
    const UltrasonicSample group_samples[US_GROUP_SIZE],
    float *x_last,
    float *y_last,
    Position2D *out_pos)
{
    return us_process_measurements(
        group_samples,
        US_GROUP_SIZE,
        x_last,
        y_last,
        out_pos,
        NULL);
}

const char *us_ls_status_string(UsLsStatus status)
{
    switch (status)
    {
        case US_LS_STATUS_NONE:
            return "none";
        case US_LS_STATUS_OK:
            return "ok";
        case US_LS_STATUS_INVALID_ARGUMENT:
            return "invalid_argument";
        case US_LS_STATUS_TAG_Z_NOT_CONFIGURED:
            return "tag_z_not_configured";
        case US_LS_STATUS_NOT_ENOUGH_MEASUREMENTS:
            return "not_enough_measurements";
        case US_LS_STATUS_DUPLICATE_ANCHOR:
            return "duplicate_anchor";
        case US_LS_STATUS_ANCHOR_NOT_CONFIGURED:
            return "anchor_not_configured";
        case US_LS_STATUS_INVALID_MEASUREMENT:
            return "invalid_measurement";
        case US_LS_STATUS_SINGULAR_GEOMETRY:
            return "singular_geometry";
        case US_LS_STATUS_NONFINITE_RESULT:
            return "nonfinite_result";
        case US_LS_STATUS_RESIDUAL_GATE_REJECTED:
            return "residual_gate_rejected";
        case US_LS_STATUS_ANCHOR_ADDRESS_NOT_CONFIGURED:
            return "anchor_address_not_configured";
        default:
            return "unknown";
    }
}
