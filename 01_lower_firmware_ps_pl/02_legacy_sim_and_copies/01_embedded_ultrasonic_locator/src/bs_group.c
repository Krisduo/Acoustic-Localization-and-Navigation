/*
 * bs_group.c - 四基站运行时配置表
 *
 * 条目按定位槽位顺序保存。get_count() 返回已配置的连续前缀长度，因此配置
 * 应从索引 0 开始连续写入；这种约束保证地址查找、槽位和 LS 坐标编号一致。
 */

#include "../inc/bs_group.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

static BsEntry s_base_stations[US_ANCHOR_NUM];

void bs_group_init(void)
{
    memset(s_base_stations, 0, sizeof(s_base_stations));
}

int bs_group_set(
    uint8_t index,
    uint16_t addr,
    float x,
    float y,
    float z)
{
    if (index >= US_ANCHOR_NUM || !isfinite(x) || !isfinite(y) ||
        !isfinite(z))
    {
        return 0;
    }

    /*
     * 同一地址不能映射到两个定位槽位，否则收到报文时无法唯一确定坐标和
     * 声速通道。允许覆盖当前 index 自身，便于重新测量后更新坐标。
     */
    for (uint8_t i = 0; i < US_ANCHOR_NUM; i++)
    {
        if (i != index && s_base_stations[i].valid &&
            s_base_stations[i].addr == addr)
        {
            return 0;
        }
    }

    s_base_stations[index].addr = addr;
    s_base_stations[index].x = x;
    s_base_stations[index].y = y;
    s_base_stations[index].z = z;
    s_base_stations[index].valid = 1;

    return 1;
}

uint8_t bs_group_get_count(void)
{
    uint8_t count = 0;

    while (count < US_ANCHOR_NUM && s_base_stations[count].valid)
    {
        count++;
    }

    return count;
}

const BsEntry *bs_group_get(uint8_t index)
{
    if (index >= US_ANCHOR_NUM || !s_base_stations[index].valid)
    {
        return NULL;
    }

    return &s_base_stations[index];
}
