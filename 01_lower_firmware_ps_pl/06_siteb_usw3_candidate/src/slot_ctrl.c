/*
 * slot_ctrl.c - 时隙控制模块实现(节点)
 */

#include "../inc/slot_ctrl.h"
#include "../inc/bs_group.h"
#include "../inc/protocol.h"
#include "../inc/axi_timer.h"
#include "../inc/gpio_emio.h"
#include <stdint.h>

extern XGpioPs xgpio_ps;
extern utc_time_t g_utc;

/* 节点时隙状态 */
static uint8_t  s_cur_slot  = 0;
static uint8_t  s_enabled   = 0;     /* join_fsm_on_bs_group 调用 init 后置 1 */
static volatile uint8_t s_skip_next_uwb = 0;  /* 校时后跳过两个 UWB 周期 */
static volatile uint32_t s_cycle_id = 0u; /* NEW: scheduler-derived, not packet-counted. */
static volatile uint8_t s_cycle_aligned = 0u; /* NEW: first full cycle after sync only. */
static volatile uint32_t s_state_seq = 0u; /* NEW: lock-free coherent snapshot. */

void slot_ctrl_on_uwb_slot(void)
{

    XGpioPs_WritePin(&xgpio_ps, uwb_start_signal, 1);
    usleep(50);
    XGpioPs_WritePin(&xgpio_ps, uwb_start_signal, 0);
}

void slot_ctrl_init(void)
{
    s_state_seq++;
    s_cur_slot = 0;
    s_cycle_id = 0u;
    s_cycle_aligned = 0u;
    s_state_seq++;
    s_enabled  = 1;
    // 打印：模块初始化完成
    xil_printf("[slot_ctrl] init done (node), slot control started\r\n");
}

void slot_ctrl_tick(void)
{
    if (!s_enabled) return;

    s_state_seq++;
    s_cur_slot++;
    if (s_cur_slot >= UWB_SLOT_COUNT)
    {
        s_cur_slot = 0;
        s_cycle_id++; /* NEW: true boundary of the 40 x 20 ms schedule. */
        s_cycle_aligned = 1u;
    }
    s_state_seq++;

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
    uint64_t total_us    = (uint64_t)g_utc.second * 1000000ULL
                         + (uint64_t)g_utc.ms * 1000u
                         + (uint64_t)g_utc.us;
    uint32_t total_slots = (uint32_t)(total_us / (UWB_SLOT_DURATION_MS * 1000u));
    s_state_seq++;
    s_cur_slot = (uint8_t)(total_slots % UWB_SLOT_COUNT);
    s_cycle_id++; /* MODIFIED: a hard scheduler jump starts a distinct partial cycle. */
    s_cycle_aligned = 0u;
    s_state_seq++;
    s_skip_next_uwb = 2;  /* 校时后跳过两个 UWB 周期 */
    //xil_printf("[slot_ctrl] 节点时隙已对齐:slot=%d\r\n", s_cur_slot);
}

uint8_t slot_ctrl_bs_get_acoustic_slot(void)
{
    return s_cur_slot / UWB_PER_ACOUSTIC;
}

void slot_ctrl_get_measurement_position(uint32_t *cycle_id,
                                        uint8_t *acoustic_slot,
                                        uint8_t *cycle_aligned)
{
    uint32_t before, after, cycle;
    uint8_t slot, aligned;
    do {
        before = s_state_seq;
        if (before & 1u) continue;
        cycle = s_cycle_id;
        slot = (uint8_t)(s_cur_slot / UWB_PER_ACOUSTIC);
        aligned = s_cycle_aligned;
        after = s_state_seq;
    } while (before != after || (after & 1u));
    if (cycle_id) *cycle_id = cycle;
    if (acoustic_slot) *acoustic_slot = slot;
    if (cycle_aligned) *cycle_aligned = aligned;
}
