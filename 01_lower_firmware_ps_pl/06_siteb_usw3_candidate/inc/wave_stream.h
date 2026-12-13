/* MODIFIED: USW3 acquisition metadata; positioning math is untouched. */
#ifndef WAVE_STREAM_H
#define WAVE_STREAM_H

#include <stdint.h>
#include "siteb_acquisition.h"

#define WAVE_SAMPLE_RATE_HZ             156250u
#define WAVE_SAMPLE_COUNT               15625u
#define WAVE_CAPTURE_RING_FRAMES        2u
#define WAVE_CAPTURE_EVERY_CYCLES       12u
#define WAVE_CHUNK_SAMPLES              64u
#define WAVE_TX_LIMIT_BYTES_PER_SEC     6000u /* MODIFIED: 52.1% of 115200 8N1. */
#define SITEB_WAVEFORM_ENABLED_DEFAULT  0u    /* NEW: TOF/status have priority. */

typedef struct {
    uint64_t boot_id;
    uint32_t measurement_id;
    uint32_t cycle_id;
    uint64_t device_tick_us; /* BRAM-complete ISR time, not first PCM sample. */
    uint16_t node_addr;
    uint16_t bs_addr;
    uint8_t acoustic_slot;
    uint8_t group_idx;
    uint8_t slot_status;
    uint8_t cycle_aligned;
} WaveMeasurementIdentity;

void wave_stream_init(uint16_t node_addr);
/* NEW: called once after first post-join gateway UTC sync. */
uint8_t wave_stream_begin_boot(uint64_t synchronized_utc_us);
uint8_t wave_stream_is_ready(void);
WaveMeasurementIdentity wave_stream_begin_measurement(uint8_t acoustic_slot,
                                                       uint32_t cycle_id,
                                                       uint8_t cycle_aligned,
                                                       uint64_t device_tick_us);
/* NEW: updates cycle masks and rejects invalid/duplicate/unaligned input. */
uint8_t wave_stream_record_measurement(WaveMeasurementIdentity *identity,
                                       uint8_t expected_mask,
                                       uint8_t tof_valid);
void wave_stream_send_range(const WaveMeasurementIdentity *identity,
                            float tof_ms);
void wave_stream_send_measurement_error(const WaveMeasurementIdentity *identity);
void wave_stream_capture_if_due(const WaveMeasurementIdentity *identity,
                                const int32_t *pcm24, uint32_t sample_count);
void wave_stream_poll(uint64_t now_us, uint32_t scheduler_cycle_id,
                      uint8_t expected_mask, uint8_t cycle_aligned);
void wave_stream_note_measurement_drop(void);
uint32_t wave_stream_capture_drop_count(void);
uint32_t wave_stream_tx_drop_count(void);

#endif
