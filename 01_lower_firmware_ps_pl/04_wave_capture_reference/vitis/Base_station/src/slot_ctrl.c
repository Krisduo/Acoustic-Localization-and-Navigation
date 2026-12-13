/*
 * slot_ctrl.c - base station slot control.
 */

#include "../inc/slot_ctrl.h"
#include "../inc/protocol.h"
#include "../inc/axi_timer.h"
#include "../inc/gpio_emio.h"
#include "xil_printf.h"

extern XGpioPs xgpio_ps;
extern utc_time_t g_utc;

static uint8_t s_uwb_slot = 0;
static volatile uint8_t s_skip_next_uwb = 0;
static uint8_t s_acoustic_slot = 0xFF;
static volatile uint8_t s_acoustic_emit_pending = 0;

void slot_ctrl_on_acoustic_slot(void)
{
    XGpioPs_WritePin(&xgpio_ps, sonic_start_signal, 1);
    usleep(50);
    XGpioPs_WritePin(&xgpio_ps, sonic_start_signal, 0);
}

void slot_ctrl_bs_init(void)
{
    s_uwb_slot = 0;
    s_skip_next_uwb = 0;
    s_acoustic_slot = 0xFF;
    s_acoustic_emit_pending = 0;

    xil_printf("[slot_ctrl] init done (bs), wait acoustic slot allocation\r\n");
}

void slot_ctrl_bs_set_acoustic_slot(uint8_t acoustic_slot)
{
    if (acoustic_slot >= ACOUSTIC_SLOT_COUNT)
    {
        xil_printf("[slot_ctrl] acoustic slot out of range: %d,ignore\r\n", acoustic_slot);
        return;
    }

    s_acoustic_slot = acoustic_slot;
    xil_printf("[slot_ctrl] acoustic slot set: %d\r\n", s_acoustic_slot);
}

void slot_ctrl_bs_tick(void)
{
    s_uwb_slot++;
    if (s_uwb_slot >= UWB_SLOT_COUNT)
    {
        s_uwb_slot = 0;
    }

    if (s_skip_next_uwb)
    {
        s_skip_next_uwb--;
        s_acoustic_emit_pending = 0;
        return;
    }

    if (s_acoustic_slot != 0xFF &&
        s_uwb_slot == (uint8_t)(s_acoustic_slot * UWB_PER_ACOUSTIC))
    {
        s_acoustic_emit_pending = 1;
    }
}

void slot_ctrl_bs_emit_pending(void)
{
    if (s_acoustic_emit_pending)
    {
        s_acoustic_emit_pending = 0;
        slot_ctrl_on_acoustic_slot();
    }
}

uint8_t slot_ctrl_bs_get_acoustic_slot(void)
{
    return s_uwb_slot / UWB_PER_ACOUSTIC;
}

void slot_ctrl_bs_sync_with_rtc(void)
{
    uint64_t total_us = (uint64_t)g_utc.second * 1000000ULL
                      + (uint64_t)g_utc.ms * 1000u
                      + (uint64_t)g_utc.us;
    uint32_t total_slots = (uint32_t)(total_us / (UWB_SLOT_DURATION_MS * 1000u));

    s_uwb_slot = (uint8_t)(total_slots % UWB_SLOT_COUNT);
    s_skip_next_uwb = UWB_PER_ACOUSTIC;
    s_acoustic_emit_pending = 0;
}
