/*
 * slot_ctrl.h - 时隙控制模块(节点)
 *
 * 维护 0~UWB_SLOT_COUNT-1 的 UWB 时隙计数器。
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

/* 返回当前 UWB 时隙编号,范围 0~UWB_SLOT_COUNT-1。 */
uint8_t slot_ctrl_get_current_slot(void);

/* 到达节点 UWB 时隙时调用,触发 UWB 发起信号。 */
void slot_ctrl_on_uwb_slot(void);

/* 按当前 RTC 时间硬同步 UWB 时隙。 */
void slot_ctrl_node_sync_with_rtc(void);

/* 返回当前对应的超声时隙编号。 */
uint8_t slot_ctrl_bs_get_acoustic_slot(void);

/* Atomic round/slot snapshot. Call with interrupts disabled (or in ISR).
 * aligned is false until the first natural cycle boundary after init/sync. */
void slot_ctrl_get_capture_position(uint32_t *round, uint8_t *slot,
                                    uint8_t *aligned);

#endif /* SLOT_CTRL_H */
