/*
 * slot_ctrl.c - 时隙控制模块实现(节点)
 */

#include "../inc/slot_ctrl.h"
#include "../inc/bs_group.h"
#include "../inc/protocol.h"
#include "../inc/axi_timer.h"
#include "../inc/gpio_emio.h"
#include "xil_exception.h"
#include <stdint.h>

extern XGpioPs xgpio_ps;
extern utc_time_t g_utc;

/* 节点时隙状态 */
static volatile uint8_t  s_cur_slot  = 0;
/* Never reuse a capture round after a wrap or a hard time correction. */
static volatile uint32_t s_capture_round = 0;
static volatile uint8_t s_capture_round_aligned = 0;
static uint8_t  s_enabled   = 0;     /* join_fsm_on_bs_group 调用 init 后置 1 */
static volatile uint8_t s_skip_next_uwb = 0;  /* 校时后跳过两个 UWB 周期 */

void slot_ctrl_on_uwb_slot(void)
{
    XGpioPs_WritePin(&xgpio_ps, uwb_start_signal, 1);
    usleep(50);
    XGpioPs_WritePin(&xgpio_ps, uwb_start_signal, 0);
}

void slot_ctrl_init(void)
{
    s_capture_round++;
    s_capture_round_aligned = 0;
    s_cur_slot = 0;
    s_enabled  = 1;
    // 打印：模块初始化完成
    xil_printf("[slot_ctrl] init done (node), slot control started\r\n");
}

void slot_ctrl_tick(void)
{
    if (!s_enabled) return;

    s_cur_slot++;
    if (s_cur_slot >= UWB_SLOT_COUNT)
    {
        s_cur_slot = 0;
        s_capture_round++;
        s_capture_round_aligned = 1;
    }

    /* 在一轮时隙开始时应用待更新的bs服务组。 */
    if (s_cur_slot == 0 && bs_group_has_pending())
    {
        bs_group_apply();
    }

    /* 校时后短暂跳过 UWB 触发,避免硬同步瞬间错位。 */
    if (s_skip_next_uwb)
    {
        s_skip_next_uwb--;
        return;
    }

    if (s_cur_slot % UWB_PER_ACOUSTIC == 0)
    {
        // 超声时隙边界,UWB 模块保持接收状态。
        // 打印：当前 UWB 时隙号
        //xil_printf("slot %d\r\n", s_cur_slot);
    }
    else if (bs_group_is_my_slot(s_cur_slot))
    {
        slot_ctrl_on_uwb_slot();
    }
}

uint8_t slot_ctrl_get_current_slot(void)
{
    return s_cur_slot;
}

void slot_ctrl_node_sync_with_rtc(void)
{
    Xil_ExceptionDisable();
    uint64_t total_us    = (uint64_t)g_utc.second * 1000000ULL
                         + (uint64_t)g_utc.ms * 1000u
                         + (uint64_t)g_utc.us;
    uint32_t total_slots = (uint32_t)(total_us / (UWB_SLOT_DURATION_MS * 1000u));
    s_cur_slot = (uint8_t)(total_slots % UWB_SLOT_COUNT);
    s_capture_round++;
    s_capture_round_aligned = 0;
    s_skip_next_uwb = 2;  /* 校时后跳过两个 UWB 周期 */
    Xil_ExceptionEnable();
    //xil_printf("[slot_ctrl] 节点时隙已对齐:slot=%d\r\n", s_cur_slot);
}

uint8_t slot_ctrl_bs_get_acoustic_slot(void)
{
    return s_cur_slot / UWB_PER_ACOUSTIC;
}

void slot_ctrl_get_capture_position(uint32_t *round, uint8_t *slot,
                                    uint8_t *aligned)
{
    /* Caller holds interrupts disabled, or is the BRAM ISR. */
    *round = s_capture_round;
    *slot = s_cur_slot / UWB_PER_ACOUSTIC;
    *aligned = s_capture_round_aligned;
}
