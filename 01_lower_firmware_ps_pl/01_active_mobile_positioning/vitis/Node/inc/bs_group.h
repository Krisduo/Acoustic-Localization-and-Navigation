/*
 * bs_group.h - bs服务组管理(节点)
 *
 * 保存网关下发的bs服务组信息(地址、UWB时隙、坐标),
 * 供 slot_ctrl、uwb_ranging、acoustic_定位、positioning 查询使用。
 */

#ifndef BS_GROUP_H
#define BS_GROUP_H

#include <stdint.h>
#include "protocol.h"
#include <string.h>
#include "xil_printf.h"

//数据结构
typedef struct {
    uint16_t addr;          /* bs LoRa 地址(小端)                      */
    uint8_t  uwb_slot;      /* 网关分配的 UWB 测距时隙编号(UWB_SLOT_FIRST~99) */
    float    x;             /* bs固定坐标 X(米)                        */
    float    y;             /* bs固定坐标 Y(米)                        */
    float    z;             /* bs固定坐标 Z(米)                        */
    uint8_t  acoustic_slot; /* bs超声时隙                        */
} BsEntry;

typedef struct {
    uint8_t first_slot;  /* 起始时隙编号(>= UWB_SLOT_FIRST)*/
    uint8_t step;        /* 步长(= 共享node数,独占时为1)  */
    uint8_t count;       /* 时隙总数                         */
} SlotDesc;

/* ================================================================
 * 接口
 * ================================================================ */

void bs_group_init(void);
void bs_group_parse(const uint8_t *payload, uint8_t len);
void bs_group_apply(void);
uint8_t bs_group_has_pending(void); 
uint8_t bs_group_get_count(void);
uint32_t bs_group_duplicate_config_count(void);
const BsEntry *bs_group_get(uint8_t index);
const SlotDesc *bs_group_get_slot_desc(void);
uint8_t bs_group_is_my_slot(uint8_t slot);

#endif /* BS_GROUP_H */
