/*
 * slot_ctrl.h - base station slot control.
 *
 * Maintains 100 UWB slots of 20 ms each. The software slot counter is kept
 * aligned to the RTC boundary; acoustic emission can be delayed separately.
 */

#ifndef SLOT_CTRL_H
#define SLOT_CTRL_H

#include <stdint.h>
#include "sleep.h"

void slot_ctrl_bs_init(void);
void slot_ctrl_bs_set_acoustic_slot(uint8_t slot);
void slot_ctrl_bs_tick(void);
void slot_ctrl_bs_emit_pending(void);
void slot_ctrl_on_acoustic_slot(void);
void slot_ctrl_bs_sync_with_rtc(void);
uint8_t slot_ctrl_bs_get_acoustic_slot(void);

#endif /* SLOT_CTRL_H */
