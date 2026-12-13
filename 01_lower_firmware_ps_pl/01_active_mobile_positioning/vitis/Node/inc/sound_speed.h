/*
 * sound_speed.h - 声速管理模块(节点)
 *
 * 保存网关下发的各服务bs对应声速值。
 * 初始值为标准声速 SOUND_SPEED_DEFAULT,收到 MSG_SOUND_SPEED 后更新。
 */

#ifndef SOUND_SPEED_H
#define SOUND_SPEED_H

#include <stdint.h>
#include "protocol.h"
#include <string.h>
#include "xil_printf.h"

void sound_speed_init(void);
void sound_speed_update(const uint8_t *payload, uint8_t len);
float sound_speed_get(uint16_t bs_addr);
uint16_t sound_measure_get_sender_by_slot(uint8_t current_acoustic_slot);
void sound_measure_get_map_counts(uint32_t *invalid, uint32_t *unmatched,
                                  uint32_t *duplicate);

#endif /* SOUND_SPEED_H */
