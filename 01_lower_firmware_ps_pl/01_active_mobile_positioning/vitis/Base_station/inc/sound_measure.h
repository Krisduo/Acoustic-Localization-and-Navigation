/*
 * sound_measure.h - 声速测量模块(基站)
 *
 * 职责:
 *   1. 保存网关下发的邻居列表(MSG_BS_NEIGHBOR_LIST)
 *   2. HAL 层完成一次飞行时间测量后调用 sound_measure_on_tof_ready()
 *   3. 收齐所有邻居的飞行时间后,调用 lora_发送_sound_measure() 上报网关
 *   4. 上报后自动清零,等待下一轮
 */

#ifndef SOUND_MEASURE_H
#define SOUND_MEASURE_H

#include <stdint.h>
#include <string.h>
#include "xil_printf.h"

void sound_measure_init(void);
void sound_measure_set_neighbors(const uint8_t *payload, uint8_t len);
void sound_measure_on_tof_ready(uint16_t neighbor_addr, uint32_t tof_us);
uint8_t sound_measure_get_neighbor_count(void);
uint16_t sound_measure_get_sender_by_slot(uint8_t acoustic_slot);
uint16_t sound_measure_get_sender_by_time(void);

#endif /* SOUND_MEASURE_H */
