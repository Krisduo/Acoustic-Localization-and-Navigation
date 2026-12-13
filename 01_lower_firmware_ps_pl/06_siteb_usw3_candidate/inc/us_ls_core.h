/*
 * us_ls_core.h - 超声最小二乘定位核心算法（节点）
 *
 * 功能：
 *   - 维护最多 4 个基站的三维坐标（运行时可动态设置）
 *   - 将 ToF(ms) 转换为距离(m)，声速从 sound_speed 模块实时查询
 *   - 高斯-牛顿迭代法求解二维坐标 (x, y)
 *   - 每组 4 条样本，有效基站 >= 3 时触发解算
 *
 * 依赖：
 *   sound_speed.h  —— 实时声速查询
 *   <math.h>       —— sqrtf / fabsf / isfinite
 */

#ifndef US_LS_CORE_H
#define US_LS_CORE_H

#include <stdint.h>
#include <math.h>

/* ================================================================
 * 编译期常量
 * ================================================================ */
#define US_ANCHOR_NUM       4           /* 最大基站数                   */
#define US_GROUP_SIZE       4           /* 每组样本数（与基站数相同）   */
#define US_MIN_VALID_NUM    3           /* 触发解算所需最少有效基站数   */

#define US_LS_MAX_ITER      15          /* 高斯-牛顿最大迭代次数        */
#define US_LS_EPS           1.0e-6f     /* 迭代收敛阈值（m）            */
#define US_LS_DAMPING       1.0e-3f     /* LM 阻尼项，防止 Hessian 奇异 */

#define Z_TAG               0.0f           /* 节点固定高度（m），按实际修改 */

/* ================================================================
 * 数据结构
 * ================================================================ */

/** 单次超声样本 */
typedef struct
{
    uint8_t anchor_id;  /* 基站编号 1~US_ANCHOR_NUM（0 表示无效）*/
    float   tof_ms;     /* 飞行时间，单位 ms                      */
    float   time;       /* 采样时刻（秒内毫秒），用于记录组时间   */
} UltrasonicSample;

/** 二维定位结果 */
typedef struct
{
    float   x;          /* 估计 X 坐标（m）                       */
    float   y;          /* 估计 Y 坐标（m）                       */
    float   time;       /* 本组最后一个样本的时间戳               */
    uint8_t valid;      /* 1 = 本次解算有效，0 = 无效             */
    uint8_t used_num;   /* 本次使用的有效基站数（3 或 4）         */
} Position2D;

/** 统计计数 */
typedef struct
{
    uint32_t cnt_group_total;   /* 总组数                         */
    uint32_t cnt_solve_ok;      /* 成功解算组数                   */
    uint32_t cnt_drop;          /* 丢弃组数（有效基站 < 3 或迭代失败）*/
    uint32_t cnt_solve_4valid;  /* 4 基站解算次数                 */
    uint32_t cnt_solve_3valid;  /* 3 基站解算次数                 */
    uint32_t cnt_drop_le2valid; /* 有效基站 <= 2 导致的丢弃次数  */
} UsLsStat;

/* ================================================================
 * 接口
 * ================================================================ */

/**
 * @brief 初始化核心模块，清零基站坐标表
 */
void us_ls_core_init(void);

/**
 * @brief 运行时设置某个基站的三维坐标
 *
 * @param id  基站编号，范围 0 ~ US_ANCHOR_NUM-1
 * @param x   X 坐标（m）
 * @param y   Y 坐标（m）
 * @param z   Z 坐标（m）
 */
void us_ls_set_anchor(uint8_t id, float x, float y, float z);

/**
 * @brief 对一组 US_GROUP_SIZE 条样本执行定位解算
 *
 * @param group_samples  输入的 US_GROUP_SIZE 条超声样本
 * @param x_last         上次定位结果 x，作为迭代初值（解算成功后更新）
 * @param y_last         上次定位结果 y，作为迭代初值（解算成功后更新）
 * @param out_pos        输出定位结果
 * @return               1 = 成功，0 = 丢弃/失败
 */
int us_process_one_group(
    const UltrasonicSample group_samples[US_GROUP_SIZE],
    float *x_last,
    float *y_last,
    Position2D *out_pos);

void us_ls_set_anchor_full(uint8_t id, float x, float y, float z, uint16_t addr);
float us_tof_to_hdist_m(uint8_t id, float tof_ms);

#endif /* US_LS_CORE_H */
