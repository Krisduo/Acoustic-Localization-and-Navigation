/*
 * lora_发送.h - LoRa 帧组装与发送接口
 *
 * 封装设备主动发出的 LoRa 帧:
 *   - 组装帧头 LoraHdr
 *   - 填充载荷
 *   - 调用 Lora_SendData 发出
 */

#ifndef LORA_SEND_H
#define LORA_SEND_H

#include <stdint.h>
#include <string.h>
#include "xil_printf.h"
#include "xuartps.h"
#include "xgpiops.h"

uint8_t lora_build_hdr(uint8_t *buf, uint16_t dst, uint16_t src,uint8_t msg_type);
int lora_send_join_request(uint16_t self_addr, uint32_t device_id,uint8_t device_type);
int lora_send_heartbeat(uint16_t self_addr, uint8_t status);
int lora_send_leave(uint16_t self_addr, uint8_t reason);
int lora_send_coord_report(uint16_t self_addr, float x, float y, float z, uint8_t method);
int lora_send_sound_measure(uint16_t self_addr, const uint16_t *neighbor_addrs, const uint32_t *tof_us, uint8_t count);
int lora_send_raw_tof(uint16_t self_addr, uint16_t bs_addr, float tof_ms,
                      uint8_t found_idx, uint8_t valid_mask);

#endif
