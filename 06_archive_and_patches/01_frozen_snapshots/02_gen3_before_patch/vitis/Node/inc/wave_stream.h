/* NEW: bandwidth-bounded, measurement-ID keyed waveform transport.
 * This module observes PCM/TOF only; it does not alter ranging or positioning. */
#ifndef WAVE_STREAM_H
#define WAVE_STREAM_H

#include <stdint.h>

#define WAVE_SAMPLE_RATE_HZ             156250u
#define WAVE_SAMPLE_COUNT               15625u
#define WAVE_CAPTURE_RING_FRAMES        2u
#define WAVE_CAPTURE_EVERY_ROUNDS       12u
#define WAVE_CHUNK_SAMPLES              64u
#define WAVE_TX_LIMIT_BYTES_PER_SEC     8000u

typedef struct {
    uint32_t boot_id;
    uint32_t measurement_id;
    uint64_t device_tick_us;
    uint16_t node_addr;
    uint16_t bs_addr;
    uint8_t acoustic_slot;
} WaveMeasurementIdentity;

void wave_stream_init(uint16_t node_addr, uint64_t boot_tick_us);
WaveMeasurementIdentity wave_stream_begin_measurement(uint8_t acoustic_slot,
                                                       uint64_t device_tick_us);
void wave_stream_send_range(const WaveMeasurementIdentity *identity,
                            float tof_ms, uint8_t found_idx,
                            uint8_t valid_mask);
void wave_stream_capture_if_due(const WaveMeasurementIdentity *identity,
                                const int32_t *pcm24, uint32_t sample_count);
void wave_stream_poll(uint64_t now_us);
void wave_stream_note_measurement_drop(void); /* NEW: BRAM completion overrun. */

uint32_t wave_stream_capture_drop_count(void);
uint32_t wave_stream_tx_drop_count(void);

#endif
