/*
 * us_ls_core.c - 超声最小二乘定位核心算法（节点）
 *
 */

#include "../inc/us_ls_core.h"
#include "../inc/sound_speed.h"
#include <stdint.h>
#include <math.h>

/* ================================================================
 * 内部：基站坐标表（运行时由 us_ls_set_anchor 填充）
 * ================================================================ */
typedef struct
{
    float x;
    float y;
    float z;
} Anchor3D;

static Anchor3D g_anchor[US_ANCHOR_NUM];
static uint16_t g_anchor_addr[US_ANCHOR_NUM]; /* 对应的 LoRa 地址，用于查声速 */

/* ================================================================
 * us_ls_core_init
 * ================================================================ */
void us_ls_core_init(void)
{
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        g_anchor[i].x      = 0.0f;
        g_anchor[i].y      = 0.0f;
        g_anchor[i].z      = 0.0f;
        g_anchor_addr[i]   = 0;
    }
}

/* ================================================================
 * us_ls_set_anchor
 * ================================================================ */
void us_ls_set_anchor(uint8_t id, float x, float y, float z)
{
    if (id >= US_ANCHOR_NUM)
    {
        return;
    }
    g_anchor[id].x = x;
    g_anchor[id].y = y;
    g_anchor[id].z = z;
}

/**
 * @brief 同时设置基站坐标和 LoRa 地址（供 us_定位ator 调用）
 *        LoRa 地址用于在解算时向 sound_speed 模块查询对应声速
 */
void us_ls_set_anchor_full(uint8_t id, float x, float y, float z, uint16_t addr)
{
    if (id >= US_ANCHOR_NUM)
    {
        return;
    }
    g_anchor[id].x    = x;
    g_anchor[id].y    = y;
    g_anchor[id].z    = z;
    g_anchor_addr[id] = addr;
}

/* ================================================================
 * 内部：ToF(ms) → 距离(m)
 *        声速从 sound_speed 模块按基站地址查询
 * ================================================================ */
static float tof_ms_to_distance_m(uint8_t anchor_idx_0based, float tof_ms)
{
    if (!isfinite(tof_ms) || tof_ms <= 0.0f)
    {
        return 0.0f;
    }

    /* 向声速模块查询该基站对应的声速（默认 340 m/s）*/
    float c = sound_speed_get(g_anchor_addr[anchor_idx_0based]);

    return c * tof_ms / 1000.0f;
}

/* ================================================================
 * 内部：高斯-牛顿最小二乘，求解 (x, y)
 *
 * 观测方程：
 *   f_k(x,y) = sqrt((x-ax_k)^2 + (y-ay_k)^2 + (Z_TAG-az_k)^2) - d_k = 0
 *
 * 每次迭代：
 *   H = J^T J + lambda*I   （2x2，lambda=US_LS_DAMPING 为 LM 阻尼）
 *   g = J^T r
 *   delta = -H^{-1} g
 * ================================================================ */
static int us_ls_solve_xy(
    const uint8_t *anchor_idx,   /* 基站编号数组，0-based，长度 n */
    const float   *dist_m,       /* 对应距离（m），长度 n         */
    uint8_t        n,
    float         *x_io,
    float         *y_io)
{
    if (n < US_MIN_VALID_NUM || x_io == NULL || y_io == NULL)
    {
        return 0;
    }

    float x = *x_io;
    float y = *y_io;

    for (int iter = 0; iter < US_LS_MAX_ITER; iter++)
    {
        /* Hessian 近似（加阻尼）和梯度向量 */
        float H00 = US_LS_DAMPING;
        float H01 = 0.0f;
        float H11 = US_LS_DAMPING;
        float g0  = 0.0f;
        float g1  = 0.0f;

        for (uint8_t k = 0; k < n; k++)
        {
            uint8_t id = anchor_idx[k];

            if (id >= US_ANCHOR_NUM)
            {
                return 0;
            }

            float dx = x - g_anchor[id].x;
            float dy = y - g_anchor[id].y;
            float dz = Z_TAG - g_anchor[id].z;

            float d_pred = sqrtf(dx * dx + dy * dy + dz * dz);

            if (!isfinite(d_pred) || d_pred < 1.0e-6f)
            {
                return 0;
            }

            /* 残差 r = d_pred - d_measured */
            float r  = d_pred - dist_m[k];

            /* Jacobian 行：[dx/d_pred, dy/d_pred] */
            float jx = dx / d_pred;
            float jy = dy / d_pred;

            H00 += jx * jx;
            H01 += jx * jy;
            H11 += jy * jy;

            g0  += jx * r;
            g1  += jy * r;
        }

        /* 解 2x2 线性方程：H * delta = -g */
        float det = H00 * H11 - H01 * H01;

        if (fabsf(det) < 1.0e-9f || !isfinite(det))
        {
            return 0;
        }

        float inv00 =  H11 / det;
        float inv01 = -H01 / det;
        float inv11 =  H00 / det;

        float delta_x = -(inv00 * g0 + inv01 * g1);
        float delta_y = -(inv01 * g0 + inv11 * g1);

        if (!isfinite(delta_x) || !isfinite(delta_y))
        {
            return 0;
        }

        x += delta_x;
        y += delta_y;

        /* 收敛判断 */
        if ((delta_x * delta_x + delta_y * delta_y) < US_LS_EPS * US_LS_EPS)
        {
            break;
        }
    }

    *x_io = x;
    *y_io = y;

    return 1;
}

/* ================================================================
 * us_process_one_group（对外接口）
 * ================================================================ */
int us_process_one_group(
    const UltrasonicSample group_samples[US_GROUP_SIZE],
    float      *x_last,
    float      *y_last,
    Position2D *out_pos)
{
    uint8_t anchor_idx[US_GROUP_SIZE];
    float   dist_m[US_GROUP_SIZE];
    uint8_t valid_num = 0;

    if (group_samples == NULL || x_last == NULL ||
        y_last == NULL       || out_pos == NULL)
    {
        return 0;
    }

    /* 初始化输出 */
    out_pos->valid    = 0;
    out_pos->used_num = 0;
    out_pos->x        = 0.0f;
    out_pos->y        = 0.0f;
    out_pos->time     = group_samples[US_GROUP_SIZE - 1].time;

    /* 筛选有效样本，anchor_id 范围 1~US_ANCHOR_NUM */
    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        uint8_t anchor_id = group_samples[i].anchor_id;

        if (anchor_id < 1 || anchor_id > US_ANCHOR_NUM)
        {
            continue;
        }

        uint8_t idx = anchor_id - 1;  /* 转为 0-based */

        float d = tof_ms_to_distance_m(idx, group_samples[i].tof_ms);

        if (isfinite(d) && d > 0.0f)
        {
            anchor_idx[valid_num] = idx;
            dist_m[valid_num]     = d;
            valid_num++;
        }
    }

    /* 有效基站不足，丢弃 */
    if (valid_num < US_MIN_VALID_NUM)
    {
        return 0;
    }

    /* 以上次结果为初值，执行迭代 */
    float x = *x_last;
    float y = *y_last;

    int ok = us_ls_solve_xy(anchor_idx, dist_m, valid_num, &x, &y);

    if (!ok)
    {
        return 0;
    }


    out_pos->x        = x;
    out_pos->y        = y;
    out_pos->valid    = 1;
    out_pos->used_num = valid_num;
    out_pos->time     = group_samples[US_GROUP_SIZE - 1].time;

    return 1;
}

/* ToF(ms) -> 斜距(m) 已由 tof_ms_to_distance_m 完成；
 * 这里再减去垂直高度差 dz，投影成水平距离 dxy，
 * 和 test_img_opt_top 中 dxy = sqrt(d3^2 - dz^2) 的语义一致。 */
float us_tof_to_hdist_m(uint8_t id, float tof_ms)
{
    float d3, dz, d2;

    if (id >= US_ANCHOR_NUM)
        return 0.0f;

    d3 = tof_ms_to_distance_m(id, tof_ms);
    if (d3 <= 0.0f)
        return 0.0f;

    dz = Z_TAG - g_anchor[id].z;
    d2 = d3 * d3 - dz * dz;
    if (d2 <= 0.0f)
        return 0.0f;

    return sqrtf(d2);
}
