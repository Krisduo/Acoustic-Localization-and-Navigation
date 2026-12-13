/* NEW: USW2 binary stream.  Wire integers are little-endian.
 * PCM is signed 24-bit two's-complement, little-endian, one integer code per
 * sample (no scaling).  Packing drops only the unused sign-extension byte. */
#include "../inc/wave_stream.h"
#include "../inc/uartlite_pl_intr.h"
#include "xstatus.h"
#include <string.h>

#define USW2_MAGIC0             0xA5u
#define USW2_MAGIC1             0x5Au
#define USW2_VERSION            2u
#define USW2_HEADER_SIZE        56u
#define USW2_CRC_SIZE           4u
#define USW2_TYPE_RANGE         1u
#define USW2_TYPE_WAVE_CHUNK    2u
#define USW2_TYPE_STATUS        3u
#define USW2_FLAG_PCM24LE       0x01u
#define USW2_MAX_PAYLOAD        (WAVE_CHUNK_SAMPLES * 3u)
#define USW2_MAX_PACKET         (USW2_HEADER_SIZE + USW2_MAX_PAYLOAD + USW2_CRC_SIZE)
#define USW2_CHUNK_COUNT        ((WAVE_SAMPLE_COUNT + WAVE_CHUNK_SAMPLES - 1u) / WAVE_CHUNK_SAMPLES)

typedef struct {
    WaveMeasurementIdentity identity;
    int32_t pcm[WAVE_SAMPLE_COUNT];
} WaveSnapshot;

static WaveSnapshot s_ring[WAVE_CAPTURE_RING_FRAMES];
static uint8_t s_head, s_tail, s_count;
static uint16_t s_tx_chunk;
static uint8_t s_next_anchor_slot;
static uint32_t s_next_capture_round;
static uint32_t s_measurement_id;
static uint32_t s_packet_seq;
static uint32_t s_capture_drop;
static uint32_t s_tx_drop;
static uint32_t s_measurement_drop; /* NEW */
static uint32_t s_captured;
static uint16_t s_node_addr;
static uint32_t s_boot_id;
static uint64_t s_next_wave_tx_us;
static uint64_t s_next_status_us;

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

static void put64(uint8_t *p, uint64_t v)
{
    put32(p, (uint32_t)v); put32(p + 4, (uint32_t)(v >> 32));
}

static uint32_t crc32_ieee(const uint8_t *data, uint32_t len)
{
    uint32_t crc = 0xffffffffu;
    while (len--) {
        crc ^= *data++;
        for (uint8_t bit = 0; bit < 8u; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return ~crc;
}

static uint16_t make_packet(uint8_t *out, uint8_t type, uint8_t flags,
                            const WaveMeasurementIdentity *id,
                            uint8_t found_idx, uint8_t valid_mask,
                            uint16_t chunk_index, uint16_t chunk_count,
                            uint16_t sample_offset, uint16_t sample_count,
                            uint16_t total_samples,
                            const uint8_t *payload, uint16_t payload_len)
{
    memset(out, 0, USW2_HEADER_SIZE);
    out[0] = USW2_MAGIC0; out[1] = USW2_MAGIC1;
    out[2] = USW2_VERSION; out[3] = type; out[4] = flags;
    out[5] = USW2_HEADER_SIZE; put16(out + 6, payload_len);
    put32(out + 8, ++s_packet_seq);
    put32(out + 12, id ? id->boot_id : s_boot_id);
    put32(out + 16, id ? id->measurement_id : 0u);
    put64(out + 20, id ? id->device_tick_us : 0u);
    put16(out + 28, id ? id->node_addr : s_node_addr);
    put16(out + 30, id ? id->bs_addr : 0u);
    out[32] = id ? id->acoustic_slot : 0xffu;
    out[33] = found_idx; out[34] = valid_mask;
    put16(out + 36, chunk_index); put16(out + 38, chunk_count);
    put16(out + 40, sample_offset); put16(out + 42, sample_count);
    put16(out + 44, total_samples);
    put32(out + 48, s_capture_drop);
    put32(out + 52, s_tx_drop);
    if (payload_len) memcpy(out + USW2_HEADER_SIZE, payload, payload_len);
    put32(out + USW2_HEADER_SIZE + payload_len,
          crc32_ieee(out, USW2_HEADER_SIZE + payload_len));
    return (uint16_t)(USW2_HEADER_SIZE + payload_len + USW2_CRC_SIZE);
}

void wave_stream_init(uint16_t node_addr, uint64_t boot_tick_us)
{
    s_head = s_tail = s_count = 0u;
    s_tx_chunk = 0u;
    s_next_anchor_slot = 0u;
    s_next_capture_round = 0u;
    s_measurement_id = s_packet_seq = 0u;
    s_capture_drop = s_tx_drop = s_measurement_drop = s_captured = 0u;
    s_node_addr = node_addr;
    /* MODIFIED: no NVM boot counter exists in this design.  The synchronized
     * device clock and node address form a best-effort per-boot identifier. */
    s_boot_id = (uint32_t)boot_tick_us ^ (uint32_t)(boot_tick_us >> 32)
                ^ ((uint32_t)node_addr << 16) ^ 0x55535732u;
    if (s_boot_id == 0u) s_boot_id = 1u;
    s_next_wave_tx_us = boot_tick_us;
    s_next_status_us = boot_tick_us + 1000000u;
}

WaveMeasurementIdentity wave_stream_begin_measurement(uint8_t acoustic_slot,
                                                       uint64_t device_tick_us)
{
    WaveMeasurementIdentity id;
    id.boot_id = s_boot_id;
    id.measurement_id = ++s_measurement_id; /* NEW: allocated at BRAM completion. */
    id.device_tick_us = device_tick_us;
    id.node_addr = s_node_addr;
    id.bs_addr = 0u;
    id.acoustic_slot = acoustic_slot;
    return id;
}

void wave_stream_send_range(const WaveMeasurementIdentity *id, float tof_ms,
                            uint8_t found_idx, uint8_t valid_mask)
{
    uint8_t payload[8], packet[USW2_HEADER_SIZE + 8u + USW2_CRC_SIZE];
    put16(payload, id->bs_addr);
    memcpy(payload + 2, &tof_ms, sizeof(tof_ms));
    payload[6] = found_idx; payload[7] = valid_mask;
    uint16_t len = make_packet(packet, USW2_TYPE_RANGE, 0u, id,
                               found_idx, valid_mask, 0u, 0u, 0u, 0u, 0u,
                               payload, sizeof(payload));
    if (uart1_enqueue_pri_packet(packet, len) != XST_SUCCESS) s_tx_drop++;
}

void wave_stream_capture_if_due(const WaveMeasurementIdentity *id,
                                const int32_t *pcm24, uint32_t sample_count)
{
    if (!id || !pcm24 || sample_count != WAVE_SAMPLE_COUNT ||
        id->acoustic_slot >= 4u) return;
    uint32_t round = (id->measurement_id - 1u) / 4u;
    if (round < s_next_capture_round || id->acoustic_slot != s_next_anchor_slot)
        return;

    /* NEW: deterministic round-robin schedule; a full queue drops the newest
     * snapshot and never overwrites data still awaiting transmission. */
    s_next_capture_round = round + WAVE_CAPTURE_EVERY_ROUNDS;
    s_next_anchor_slot = (uint8_t)((s_next_anchor_slot + 1u) & 3u);
    if (s_count == WAVE_CAPTURE_RING_FRAMES) {
        s_capture_drop++;
        return;
    }
    WaveSnapshot *dst = &s_ring[s_head];
    dst->identity = *id;
    memcpy(dst->pcm, pcm24, sizeof(dst->pcm));
    s_head = (uint8_t)((s_head + 1u) % WAVE_CAPTURE_RING_FRAMES);
    s_count++;
    s_captured++;
}

static void send_status(uint64_t now_us)
{
    uint8_t payload[20], packet[USW2_HEADER_SIZE + 20u + USW2_CRC_SIZE];
    put32(payload + 0, s_measurement_id);
    put32(payload + 4, s_captured);
    put32(payload + 8, s_measurement_drop);
    put32(payload + 12, s_capture_drop);
    put32(payload + 16, s_tx_drop);
    uint16_t len = make_packet(packet, USW2_TYPE_STATUS, 0u, NULL,
                               0xffu, 0u, 0u, 0u, 0u, 0u, 0u,
                               payload, sizeof(payload));
    if (uart1_enqueue_pri_packet(packet, len) != XST_SUCCESS) s_tx_drop++;
    s_next_status_us = now_us + 1000000u;
}

void wave_stream_poll(uint64_t now_us)
{
    if ((int64_t)(now_us - s_next_status_us) >= 0) send_status(now_us);
    if (!s_count || (int64_t)(now_us - s_next_wave_tx_us) < 0) return;

    WaveSnapshot *src = &s_ring[s_tail];
    uint16_t offset = (uint16_t)(s_tx_chunk * WAVE_CHUNK_SAMPLES);
    uint16_t count = WAVE_CHUNK_SAMPLES;
    if ((uint32_t)offset + count > WAVE_SAMPLE_COUNT)
        count = (uint16_t)(WAVE_SAMPLE_COUNT - offset);
    uint8_t payload[USW2_MAX_PAYLOAD], packet[USW2_MAX_PACKET];
    for (uint16_t i = 0; i < count; ++i) {
        uint32_t value = (uint32_t)src->pcm[offset + i] & 0x00ffffffu;
        payload[i * 3u] = (uint8_t)value;
        payload[i * 3u + 1u] = (uint8_t)(value >> 8);
        payload[i * 3u + 2u] = (uint8_t)(value >> 16);
    }
    uint16_t len = make_packet(packet, USW2_TYPE_WAVE_CHUNK,
                               USW2_FLAG_PCM24LE, &src->identity,
                               0xffu, 0u, s_tx_chunk, USW2_CHUNK_COUNT,
                               offset, count, WAVE_SAMPLE_COUNT,
                               payload, (uint16_t)(count * 3u));
    if (uart1_enqueue_wave_packet(packet, len) == XST_SUCCESS) {
        if (++s_tx_chunk == USW2_CHUNK_COUNT) {
            s_tx_chunk = 0u;
            s_tail = (uint8_t)((s_tail + 1u) % WAVE_CAPTURE_RING_FRAMES);
            s_count--;
        }
    } else {
        s_tx_drop++;
    }
    /* NEW: explicit serial budget.  Full chunks are 252 bytes, so the default
     * interval is 31.5 ms at 8000 bytes/s; range/status queues remain first. */
    s_next_wave_tx_us = now_us + ((uint64_t)len * 1000000u
                                  + WAVE_TX_LIMIT_BYTES_PER_SEC - 1u)
                                 / WAVE_TX_LIMIT_BYTES_PER_SEC;
}

uint32_t wave_stream_capture_drop_count(void) { return s_capture_drop; }
uint32_t wave_stream_tx_drop_count(void) { return s_tx_drop; }
void wave_stream_note_measurement_drop(void) { s_measurement_drop++; }
