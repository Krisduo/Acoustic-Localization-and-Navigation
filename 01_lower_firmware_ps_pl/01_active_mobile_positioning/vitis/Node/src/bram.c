#include "../inc/bram.h"
#include "../inc/axi_timer.h"
#include "../inc/sound_speed.h"
#include "../inc/slot_ctrl.h"
#include "../inc/us_locator.h"
#include "../inc/wave_stream.h"
#include "../inc/img_opt.h"
#include "../inc/exp_irq.h"
#include "../inc/exp_log.h"
#include <math.h>

static int32_t pcm_data[DATA_NUM];
static volatile uint8_t bram_pending, bram_overwritten;
static volatile WaveMeasurementIdentity bram_identity_latched;
static volatile uint32_t s_bram_intr_cnt;

void IntrHandler(void)
{
    s_bram_intr_cnt++;
    uint8_t slot = slot_ctrl_bs_get_acoustic_slot();
    WaveMeasurementIdentity identity =
        wave_stream_begin_measurement(slot, timestamp_now_us());
    identity.bs_addr = sound_measure_get_sender_by_slot(slot);
    if (bram_pending) {
        bram_overwritten = 1;
        wave_stream_note_measurement_drop();
        return;
    }
    bram_identity_latched = identity;
    bram_pending = 1;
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

double bram_read_process(ConfigParams *params)
{
    WaveMeasurementIdentity identity;
    uint32_t generation, invalid, unmatched, duplicate;
    uint8_t overwritten;
    uint32_t irq = exp_irq_save();
    if (!bram_pending) {
        exp_irq_restore(irq);
        return 0;
    }
    identity = bram_identity_latched;
    generation = s_bram_intr_cnt;
    overwritten = bram_overwritten;
    bram_pending = bram_overwritten = 0;
    exp_irq_restore(irq);

    sound_measure_get_map_counts(&invalid, &unmatched, &duplicate);
    exp_log_set_slot_counters(invalid, unmatched, duplicate);
    if (!overwritten) {
        for (int i = 0; i < DATA_NUM; i++) {
            int32_t value = XBram_ReadReg(XPAR_BRAM_0_BASEADDR,
                                          BRAM_DATA_BYTE * (START_ADDR + 1 + i));
            pcm_data[i] = value >> 8;
        }
        overwritten = generation != s_bram_intr_cnt;
    }
    if (overwritten) {
        exp_meas_record_t dropped = {0};
        dropped.boot_id = identity.boot_id;
        dropped.meas_id = identity.measurement_id;
        dropped.slot_id = identity.acoustic_slot;
        dropped.bs_addr = identity.bs_addr;
        dropped.bs_idx = -1;
        dropped.isr_ts_us = identity.device_tick_us;
        dropped.proc_ts_us = timestamp_now_us();
        dropped.tof_ms = dropped.sound_speed_mps = dropped.d3d_m = dropped.dxy_m = NAN;
        dropped.z_tag_m = Z_TAG;
        dropped.status_code = EXP_MEAS_BRAM_OVERRUN;
        exp_log_meas(&dropped);
        return 0;
    }

    float tof_ms = calculate_distance(pcm_data, DATA_NUM, params);
    uint64_t proc_ts_us = timestamp_now_us();
    exp_meas_record_t record;
    us_locator_on_tof(&identity, tof_ms, proc_ts_us, &record);
    if (record.tof_valid && identity.bs_addr != 0 && img_opt_is_enabled()) {
        uint8_t index = record.bs_idx < 0 ? 0xffu : (uint8_t)record.bs_idx;
        uint8_t mask = index < 4 ? (uint8_t)(1u << index) : 0;
        wave_stream_send_range(&identity, tof_ms, index, mask);
    }
    if (identity.bs_addr != 0 && img_opt_is_enabled())
        wave_stream_capture_if_due(&identity, pcm_data, DATA_NUM);
    return tof_ms;
}
