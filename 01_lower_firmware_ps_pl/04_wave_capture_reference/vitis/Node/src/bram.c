#include "../inc/bram.h"
#include "../inc/bs_group.h"
#include "../inc/slot_ctrl.h"
#include "xuartps.h"
#include "xuartps_hw.h"
#include "xil_exception.h"
#include "xparameters.h"
#include "xil_printf.h"

typedef struct {
    uint32_t raw[DATA_NUM];
    uint16_t bs_addr;
    uint8_t acoustic_slot;
    uint8_t reserved;
} WaveFrame;

/* .bss is in DDR in the existing linker script. No heap allocation is used. */
static WaveFrame s_frames[WAVE_MAX_FRAMES];
static uint32_t s_count;
static volatile uint32_t s_dropped;
static volatile uint8_t s_active;
static volatile uint8_t s_pending;
static volatile uint8_t s_pending_slot;
static volatile uint16_t s_pending_bs;
static volatile uint32_t s_pending_round;
static volatile uint8_t s_pending_aligned;
static volatile uint8_t s_pending_lost;
static uint16_t s_expected_bs[ACOUSTIC_SLOT_COUNT];
static uint32_t s_round;
static uint32_t s_discarded_cycles;
static uint8_t s_round_accept;
static uint8_t s_round_mask;
static uint8_t s_round_bad;
static uint8_t s_round_committed;
static XUartPs s_uart1;

#define WAVE_FULL_MASK ((1u << ACOUSTIC_SLOT_COUNT) - 1u)

/* Freeze the four BS addresses for this capture. Unknown/ambiguous slots fail. */
static int capture_group_snapshot(void)
{
    uint8_t mask = 0u;
    if (bs_group_get_count() != ACOUSTIC_SLOT_COUNT) return XST_FAILURE;
    for (uint8_t i = 0; i < ACOUSTIC_SLOT_COUNT; ++i) {
        const BsEntry *bs = bs_group_get(i);
        if (!bs || bs->addr < ADDR_BS_START || bs->addr > ADDR_BS_END ||
            bs->acoustic_slot >= ACOUSTIC_SLOT_COUNT ||
            (mask & (1u << bs->acoustic_slot))) return XST_FAILURE;
        for (uint8_t slot = 0; slot < ACOUSTIC_SLOT_COUNT; ++slot) {
            if ((mask & (1u << slot)) && s_expected_bs[slot] == bs->addr)
                return XST_FAILURE;
        }
        s_expected_bs[bs->acoustic_slot] = bs->addr;
        mask |= (uint8_t)(1u << bs->acoustic_slot);
    }
    return mask == WAVE_FULL_MASK ? XST_SUCCESS : XST_FAILURE;
}

static void discard_round(void)
{
    if (!s_round_accept || s_round_committed) return;
    for (uint8_t slot = 0; slot < ACOUSTIC_SLOT_COUNT; ++slot) {
        if (s_round_mask & (1u << slot)) s_dropped++;
    }
    s_discarded_cycles++;
    xil_printf("[wave] discard round=%lu received=0x%X missing=0x%X invalid=%u\r\n",
               (unsigned long)s_round, (unsigned)s_round_mask,
               (unsigned)(WAVE_FULL_MASK & ~s_round_mask), (unsigned)s_round_bad);
}

static void advance_round(uint32_t round, uint8_t aligned)
{
    /* Also handles uint32_t wrap; stale completions never rewind the collector. */
    if ((int32_t)(round - s_round) <= 0) return;
    discard_round();
    s_round = round;
    s_round_accept = aligned;
    s_round_mask = 0u;
    s_round_bad = 0u;
    s_round_committed = 0u;
}

/* An unmatched slot must never be silently attributed to the first BS. */
static uint16_t bs_for_slot(uint8_t slot)
{
    uint16_t addr = 0xFFFFu;
    uint8_t matches = 0u;
    uint8_t count = bs_group_get_count();
    for (uint8_t i = 0; i < count; i++) {
        const BsEntry *bs = bs_group_get(i);
        if (bs && bs->acoustic_slot == slot) {
            addr = bs->addr;
            matches++;
        }
    }
    return matches == 1u ? addr : 0xFFFFu;
}

void IntrHandler(void)
{
    if (!s_active) return;
    if (s_pending) {
        s_dropped++;
        /* BRAM may already hold a newer waveform: invalidate both completions. */
        s_pending_lost = 1u;
        return;
    }
    uint32_t round;
    uint8_t slot, aligned;
    slot_ctrl_get_capture_position(&round, &slot, &aligned);
    s_pending_round = round;
    s_pending_slot = slot;
    s_pending_aligned = aligned;
    s_pending_bs = bs_group_get_count() == ACOUSTIC_SLOT_COUNT
                   ? bs_for_slot(slot) : 0xFFFFu;
    s_pending_lost = 0u;
    s_pending = 1u;
}

int bram_intr_init(XScuGic *intc)
{
    XScuGic_SetPriorityTriggerType(intc, BRAM_INTR_ID, 0x97, 0x03);
    int status = XScuGic_Connect(intc, BRAM_INTR_ID,
                                 (Xil_ExceptionHandler)IntrHandler, NULL);
    if (status != XST_SUCCESS) return XST_FAILURE;
    XScuGic_Enable(intc, BRAM_INTR_ID);
    return XST_SUCCESS;
}

int wave_uart_init(void)
{
    XUartPs_Config *cfg = XUartPs_LookupConfig(XPAR_XUARTPS_1_BASEADDR);
    if (!cfg) return XST_FAILURE;
    if (XUartPs_CfgInitialize(&s_uart1, cfg, cfg->BaseAddress) != XST_SUCCESS)
        return XST_FAILURE;
    XUartPs_SetOperMode(&s_uart1, XUARTPS_OPER_MODE_NORMAL);
    return XUartPs_SetBaudRate(&s_uart1, WAVE_UART_BAUD);
}

int wave_capture_start(void)
{
    uint8_t slot, aligned;
    Xil_ExceptionDisable();
    s_active = 0u;
    if (capture_group_snapshot() != XST_SUCCESS) {
        Xil_ExceptionEnable();
        return XST_FAILURE;
    }
    s_count = 0u;
    s_dropped = 0u;
    s_pending = 0u;
    s_pending_lost = 0u;
    s_discarded_cycles = 0u;
    slot_ctrl_get_capture_position(&s_round, &slot, &aligned);
    /* Never keep a partial cycle that was running when capture was armed. */
    s_round_accept = 0u;
    s_round_mask = 0u;
    s_round_bad = 0u;
    s_round_committed = 0u;
    s_active = 1u;
    Xil_ExceptionEnable();
    return XST_SUCCESS;
}

void wave_capture_poll(void)
{
    uint8_t slot;
    uint16_t bs;
    uint8_t pending, aligned, lost, current_slot, current_aligned;
    uint32_t round, current_round;
    Xil_ExceptionDisable();
    pending = s_pending;
    if (!s_active) {
        Xil_ExceptionEnable();
        return;
    }
    slot = s_pending_slot;
    bs = s_pending_bs;
    round = s_pending_round;
    aligned = s_pending_aligned;
    lost = s_pending_lost;
    slot_ctrl_get_capture_position(&current_round, &current_slot, &current_aligned);
    /* Keep s_pending asserted through the BRAM read, to detect overwrite. */
    Xil_ExceptionEnable();

    if (!pending) {
        advance_round(current_round, current_aligned);
        return;
    }

    advance_round(round, aligned);
    if (lost || round != s_round || !s_round_accept || s_round_committed ||
        s_round_bad || slot >= ACOUSTIC_SLOT_COUNT ||
        s_count + ACOUSTIC_SLOT_COUNT > WAVE_MAX_FRAMES ||
        bs != s_expected_bs[slot] || (s_round_mask & (1u << slot))) {
        s_dropped++;
        if (round == s_round && s_round_accept && !s_round_committed)
            s_round_bad = 1u;
    } else {
        /* Tentative storage beyond s_count is invisible until all four arrive. */
        WaveFrame *frame = &s_frames[s_count + slot];
        frame->bs_addr = bs;
        frame->acoustic_slot = slot;
        for (uint32_t i = 0; i < DATA_NUM; i++) {
            frame->raw[i] = XBram_ReadReg(XPAR_BRAM_0_BASEADDR,
                                         BRAM_DATA_BYTE * (START_ADDR + i));
        }
        s_round_mask |= (uint8_t)(1u << slot);
    }

    Xil_ExceptionDisable();
    lost |= s_pending_lost;
    s_pending = 0u;
    s_pending_lost = 0u;
    slot_ctrl_get_capture_position(&current_round, &current_slot, &current_aligned);
    /* A sync or slot boundary during copying makes the read ambiguous. */
    if (lost || current_round != round || current_slot != slot) s_round_bad = 1u;
    if (!s_round_bad && s_round_mask == WAVE_FULL_MASK && !s_round_committed) {
        s_count += ACOUSTIC_SLOT_COUNT;
        s_round_committed = 1u;
    }
    Xil_ExceptionEnable();

    advance_round(current_round, current_aligned);
    if (lost && current_round != round) s_round_bad = 1u;
}

void wave_capture_stop(void)
{
    Xil_ExceptionDisable();
    s_active = 0u;
    s_pending = 0u;
    Xil_ExceptionEnable();
    discard_round();
    s_round_accept = 0u;
}

uint32_t wave_capture_count(void)
{
    return s_count;
}

uint32_t wave_capture_dropped(void)
{
    return s_dropped;
}

uint32_t wave_capture_discarded_cycles(void)
{
    return s_discarded_cycles;
}

void wave_capture_transmit(void)
{
    /* BSP stdout is PS UART1 (0xE0001000), configured by wave_uart_init(). */
    xil_printf("USW_ASCII1 frames=%lu samples=%u rate=156250\r\n",
               (unsigned long)s_count, (unsigned)DATA_NUM);

    for (uint32_t seq = 0; seq < s_count; seq++) {
        const WaveFrame *frame = &s_frames[seq];
        xil_printf("FRAME seq=%lu bs=0x%04X slot=%u samples=%u\r\n",
                   (unsigned long)seq, (unsigned)frame->bs_addr,
                   (unsigned)frame->acoustic_slot, (unsigned)DATA_NUM);
        for (uint32_t i = 0; i < DATA_NUM; i++) {
            /* PL PCM occupies raw[31:8]. Sign-extend its 24-bit value. */
            uint32_t sample = frame->raw[i] >> 8;
            int32_t pcm24 = (int32_t)sample;
            if ((sample & 0x00800000u) != 0u) {
                pcm24 -= 0x01000000;
            }
            xil_printf("%d\r\n", (int)pcm24);
        }
        xil_printf("END_FRAME seq=%lu\r\n", (unsigned long)seq);
    }
    xil_printf("END_CAPTURE frames=%lu\r\n", (unsigned long)s_count);
    while (XUartPs_IsSending(&s_uart1)) { }
}
