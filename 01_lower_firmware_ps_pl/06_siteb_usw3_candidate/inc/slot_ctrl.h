/*
 * slot_ctrl.h - 时隙控制模块(节点)
 *
 * MODIFIED: 维护 protocol.h 定义的 0~39 共 40 个 20ms UWB 时隙。
 * 每次 slot_ctrl_tick() 被调用时推进一个 UWB 时隙。
 * 遍历 bs_group,在匹配节点可用 UWB 时隙时调用 slot_ctrl_on_uwb_slot()。
 */

#ifndef SLOT_CTRL_H
#define SLOT_CTRL_H

#include <stdint.h>
#include "xil_printf.h"
#include "sleep.h"

/* 初始化时隙控制,由 join_fsm_on_bs_group() 在两个状态时调用。 */
void slot_ctrl_init(void);

/* 推进时隙计数器,并检查是否需要触发 UWB。 */
void slot_ctrl_tick(void);

/* 返回当前 UWB 时隙编号,范围 0~39。 */
uint8_t slot_ctrl_get_current_slot(void);

/* 到达节点 UWB 时隙时调用,触发 UWB 发起信号。 */
void slot_ctrl_on_uwb_slot(void);

/* 按当前 RTC 时间硬同步 UWB 时隙。 */
void slot_ctrl_node_sync_with_rtc(void);

/* 返回当前对应的超声时隙编号。 */
uint8_t slot_ctrl_bs_get_acoustic_slot(void);

/* NEW: coherent scheduler identity latched at the BRAM-complete event. */
void slot_ctrl_get_measurement_position(uint32_t *cycle_id,
                                        uint8_t *acoustic_slot,
                                        uint8_t *cycle_aligned);

#endif /* SLOT_CTRL_H */
