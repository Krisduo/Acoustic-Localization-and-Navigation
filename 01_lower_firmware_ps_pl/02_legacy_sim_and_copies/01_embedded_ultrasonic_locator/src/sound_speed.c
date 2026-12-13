/*
 * sound_speed.c - 主机可验证的按地址等效声速表
 *
 * 本实现只负责保存每个基站的标定值，不估计温湿度或传播环境。未知地址返回
 * 初始化时指定的默认值，使缺少条目时行为可重复；调用方应通过实验日志检查
 * 是否发生默认值回退，不能把回退结果当成已完成通道标定。
 */

#include "../inc/sound_speed.h"
#include "../inc/us_ls_core.h"

#include <math.h>
#include <stddef.h>

typedef struct
{
    uint16_t addr;
    float speed_mps;
    uint8_t valid;
} SoundSpeedEntry;

static SoundSpeedEntry s_speed_table[US_ANCHOR_NUM];
static float s_default_speed_mps = SOUND_SPEED_DEFAULT_MPS;

void sound_speed_init(float default_speed_mps)
{
    s_default_speed_mps =
        (isfinite(default_speed_mps) && default_speed_mps > 0.0f)
            ? default_speed_mps
            : SOUND_SPEED_DEFAULT_MPS;

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        s_speed_table[i].addr = 0;
        s_speed_table[i].speed_mps = 0.0f;
        s_speed_table[i].valid = 0;
    }
}

int sound_speed_set(uint16_t anchor_addr, float speed_mps)
{
    if (!isfinite(speed_mps) || speed_mps <= 0.0f)
    {
        return 0;
    }

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (s_speed_table[i].valid &&
            s_speed_table[i].addr == anchor_addr)
        {
            s_speed_table[i].speed_mps = speed_mps;
            return 1;
        }
    }

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (!s_speed_table[i].valid)
        {
            s_speed_table[i].addr = anchor_addr;
            s_speed_table[i].speed_mps = speed_mps;
            s_speed_table[i].valid = 1;
            return 1;
        }
    }

    return 0;
}

float sound_speed_get(uint16_t anchor_addr)
{
    float speed_mps = s_default_speed_mps;
    uint8_t used_default_fallback = 0;
    sound_speed_get_with_status(
        anchor_addr,
        &speed_mps,
        &used_default_fallback);
    return speed_mps;
}

int sound_speed_get_with_status(
    uint16_t anchor_addr,
    float *speed_mps,
    uint8_t *used_default_fallback)
{
    if (speed_mps == NULL || used_default_fallback == NULL)
    {
        return 0;
    }

    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (s_speed_table[i].valid &&
            s_speed_table[i].addr == anchor_addr)
        {
            *speed_mps = s_speed_table[i].speed_mps;
            *used_default_fallback = 0;
            return 1;
        }
    }

    *speed_mps = s_default_speed_mps;
    *used_default_fallback = 1;
    return 1;
}

int sound_speed_is_configured(uint16_t anchor_addr)
{
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (s_speed_table[i].valid &&
            s_speed_table[i].addr == anchor_addr)
        {
            return 1;
        }
    }
    return 0;
}
