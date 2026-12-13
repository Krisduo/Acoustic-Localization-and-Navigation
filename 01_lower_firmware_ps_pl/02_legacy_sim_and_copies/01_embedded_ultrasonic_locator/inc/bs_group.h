/*
 * bs_group.h - 四基站地址与三维坐标配置表
 *
 * 坐标单位为 m，z 必须表示声学中心高度。表中顺序同时决定定位槽位编号，
 * 因此运行期间不应在保留旧量测的情况下重排条目。
 */

#ifndef BS_GROUP_H
#define BS_GROUP_H

#include <stdint.h>

#include "us_ls_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint16_t addr;
    float x;
    float y;
    float z;
    uint8_t valid;
} BsEntry;

void bs_group_init(void);
int bs_group_set(
    uint8_t index,
    uint16_t addr,
    float x,
    float y,
    float z);
uint8_t bs_group_get_count(void);
const BsEntry *bs_group_get(uint8_t index);

#ifdef __cplusplus
}
#endif

#endif
