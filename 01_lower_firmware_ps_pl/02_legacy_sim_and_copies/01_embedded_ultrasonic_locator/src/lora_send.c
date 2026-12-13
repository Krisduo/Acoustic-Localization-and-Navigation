/*
 * lora_send.c - 主机测试使用的 LoRa 上报记录器
 *
 * 本实现不发送射频报文，只保存最近一次原始 TOF 和坐标上报，供单元测试核对
 * 定位模块的数据流。真实节点工程应替换此文件，而不是同时链接两个实现。
 */

#include "../inc/lora_send.h"

#include <string.h>

static LoraRawTofRecord s_last_raw_tof;
static LoraCoordRecord s_last_coord;

void lora_send_raw_tof(
    uint16_t node_addr,
    uint16_t bs_addr,
    float tof_ms,
    uint8_t anchor_index,
    uint8_t valid_mask)
{
    s_last_raw_tof.node_addr = node_addr;
    s_last_raw_tof.bs_addr = bs_addr;
    s_last_raw_tof.tof_ms = tof_ms;
    s_last_raw_tof.anchor_index = anchor_index;
    s_last_raw_tof.valid_mask = valid_mask;
    s_last_raw_tof.valid = 1;
}

void lora_send_coord_report(
    uint16_t node_addr,
    float x,
    float y,
    float z,
    uint8_t status)
{
    s_last_coord.node_addr = node_addr;
    s_last_coord.x = x;
    s_last_coord.y = y;
    s_last_coord.z = z;
    s_last_coord.status = status;
    s_last_coord.valid = 1;
}

void lora_send_reset_records(void)
{
    memset(&s_last_raw_tof, 0, sizeof(s_last_raw_tof));
    memset(&s_last_coord, 0, sizeof(s_last_coord));
}

const LoraRawTofRecord *lora_send_get_last_raw_tof(void)
{
    return &s_last_raw_tof;
}

const LoraCoordRecord *lora_send_get_last_coord(void)
{
    return &s_last_coord;
}
