#include "../inc/bram.h"
#include "../inc/axi_timer.h"
#include "../inc/sound_speed.h"
#include "../inc/slot_ctrl.h"
#include "../inc/us_locator.h"
#include "../inc/wave_stream.h" /* NEW */
#include "../inc/bs_group.h" /* NEW: preserve existing address-to-index mapping. */
#include "../inc/img_opt.h" /* NEW: capture starts with the existing positioning gate. */
#include <xil_printf.h>
#include "../inc/axi_timer.h"

static int32_t pcm_data[DATA_NUM] = {0};
static volatile int bram_pending = 0;
/* Lock the acoustic slot at the instant the BRAM frame is completed. */
static volatile uint8_t bram_slot_latched = 0xFF;
static volatile WaveMeasurementIdentity bram_identity_latched; /* NEW */
static double time_at_point = 0;
extern utc_time_t g_utc;
static volatile uint32_t s_bram_intr_cnt = 0;


void IntrHandler(void)
{
    s_bram_intr_cnt++;
    uint32_t cycle_id = 0u;
    uint8_t slot = 0xffu, cycle_aligned = 0u;
    /* MODIFIED: latch one coherent scheduler identity at BRAM completion. */
    slot_ctrl_get_measurement_position(&cycle_id, &slot, &cycle_aligned);
    WaveMeasurementIdentity identity =
        wave_stream_begin_measurement(slot, cycle_id, cycle_aligned,
                                      timestamp_now_us());
    if (bram_pending) {
        /* NEW: do not relabel an overwritten BRAM image as a complete frame. */
        wave_stream_note_measurement_drop();
        return;
    }
    bram_slot_latched = slot;
    bram_identity_latched = identity;
    bram_pending = 1;
}

int bram_intr_init(XScuGic *intc)
{
    int Status;
    XScuGic_SetPriorityTriggerType(intc, BRAM_INTR_ID, 0x97, 0x03);

    Status = XScuGic_Connect(intc, BRAM_INTR_ID, (Xil_ExceptionHandler)IntrHandler, NULL);

    if (Status != XST_SUCCESS)
    {
        return XST_FAILURE;
    } 
    XScuGic_Enable(intc, BRAM_INTR_ID);

    return XST_SUCCESS;
}

double bram_read_process(ConfigParams *params)
{
    if(bram_pending)
    {
        int32_t read_data;
        volatile int pcm_index = 0;
        uint8_t slot = bram_slot_latched;
        WaveMeasurementIdentity identity = bram_identity_latched; // NEW
        bram_pending = 0;
        uint16_t sender = 0u;
        uint8_t group_idx = 0xffu;
        SiteBSlotStatus slot_status =
            sound_measure_get_sender_by_slot(slot, &sender, &group_idx);
        identity.bs_addr = sender;
        identity.group_idx = group_idx;
        identity.slot_status = (uint8_t)slot_status;
        
        // ── 计时点1:开始 ──────────────────────────
        // uint32_t t0 = g_utc.ms * 1000u + g_utc.us;


        for (int i = BRAM_DATA_BYTE*(START_ADDR + 1);
                i < BRAM_DATA_BYTE*(START_ADDR + DATA_NUM + 1);
                i += BRAM_DATA_BYTE)
        {
            read_data = XBram_ReadReg(XPAR_BRAM_0_BASEADDR, i);
            pcm_data[pcm_index++] = (read_data >> 8);
        }

        // ── 计时点2:读BRAM完成 ────────────────────
        // uint32_t t1 = g_utc.ms * 1000u + g_utc.us;

        time_at_point = calculate_distance(pcm_data, DATA_NUM, params);
        
        // ── 计时点3:计算距离完成 ──────────────────
        // uint32_t t2 = g_utc.ms * 1000u + g_utc.us;
        
        // uint8_t  slot_after   = slot_ctrl_bs_get_acoustic_slot();
        // uint16_t 发送er_after = sound_measure_get_发送er_by_slot(slot_after);

        // if (发送er_before != 发送er_after)
        // {
        //     xil_printf("[bram] 跨时隙丢弃:bs %u -> %u(超时或时间同步跳变)\r\n",
        //                发送er_before, 发送er_after);
        // }
        uint8_t tof_valid = (uint8_t)(time_at_point > 0 && sender != 0u
                                      && img_opt_is_enabled());
        uint8_t accepted = wave_stream_record_measurement(
            &identity, sound_measure_expected_mask(), tof_valid);
        if (accepted)
        {
            // 转换为ms,喂给定位模块
            float tof_ms = (float)(time_at_point);  // calculate_distance 返回的已经是ms
            uint64_t ts_us = timestamp_now_us();
            /* MODIFIED: exact TOF is preserved; metadata cannot enter solver. */
            wave_stream_send_range(&identity, tof_ms);
            us_locator_on_tof(sender, tof_ms, ts_us);
        }
        else {
            if (slot_status == SITEB_SLOT_OK && !tof_valid)
                identity.slot_status = SITEB_TOF_INVALID;
            /* NEW: invalid slot/duplicate/unaligned observations remain visible. */
            wave_stream_send_measurement_error(&identity);
        }
        /* NEW: PCM is already safe in DDR; delayed UART never rereads BRAM. */
        if (accepted)
            wave_stream_capture_if_due(&identity, pcm_data, DATA_NUM);
        
        // ── 计时点4:定位完成 ──────────────────────
        // uint32_t t3 = g_utc.ms * 1000u + g_utc.us;

        // printf("[timing] bram=%d us  calc=%d us  定位ate=%d us  total=%d us\r\n",
        //            t1 - t0,
        //            t2 - t1,
        //            t3 - t2,
        //            t3 - t0);
            printf("[bram] cnt=%u slot=%u sender=0x%04X tof=%.3f\r\n",
                   (unsigned)s_bram_intr_cnt, slot, sender, time_at_point);
       
        return time_at_point;
        
    }
    return 0;
}
