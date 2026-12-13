/*
 * lora_send.h - 定位模块的 LoRa 上报适配接口
 *
 * 当前仓库提供主机侧记录实现，用于编译和算法测试，不包含射频驱动。移植到
 * 节点固件时应由真实 LoRa 发送模块实现相同函数签名。
 */

#ifndef LORA_SEND_H
#define LORA_SEND_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint16_t node_addr;
    uint16_t bs_addr;
    float tof_ms;
    uint8_t anchor_index;
    uint8_t valid_mask;
    uint8_t valid;
} LoraRawTofRecord;

typedef struct
{
    uint16_t node_addr;
    float x;
    float y;
    float z;
    uint8_t status;
    uint8_t valid;
} LoraCoordRecord;

void lora_send_raw_tof(
    uint16_t node_addr,
    uint16_t bs_addr,
    float tof_ms,
    uint8_t anchor_index,
    uint8_t valid_mask);

void lora_send_coord_report(
    uint16_t node_addr,
    float x,
    float y,
    float z,
    uint8_t status);

void lora_send_reset_records(void);
const LoraRawTofRecord *lora_send_get_last_raw_tof(void);
const LoraCoordRecord *lora_send_get_last_coord(void);

#ifdef __cplusplus
}
#endif

#endif
