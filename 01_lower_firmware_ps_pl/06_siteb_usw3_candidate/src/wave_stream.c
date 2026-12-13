/* MODIFIED: USW3, scheduler-cycle identity and strict measurement provenance. */
#include "../inc/wave_stream.h"
#ifdef SITEB_HOST_TEST
#define XST_SUCCESS 0
extern int uart1_enqueue_pri_packet(const uint8_t *data, uint16_t len);
extern int uart1_enqueue_wave_packet(const uint8_t *data, uint16_t len);
#else
#include "../inc/uartlite_pl_intr.h"
#include "xstatus.h"
#endif
#include <string.h>

#define USW3_MAGIC0 0xA5u
#define USW3_MAGIC1 0x5Au
#define USW3_VERSION 3u
#define USW3_HEADER_SIZE 72u
#define USW3_CRC_SIZE 4u
#define USW3_TYPE_RANGE 1u
#define USW3_TYPE_WAVE_CHUNK 2u
#define USW3_TYPE_STATUS 3u
#define USW3_TYPE_CYCLE_STATUS 4u
#define USW3_TYPE_MEAS_ERROR 5u
#define USW3_FLAG_PCM24LE 0x01u
#define USW3_MAX_PAYLOAD (WAVE_CHUNK_SAMPLES * 3u)
#define USW3_MAX_PACKET (USW3_HEADER_SIZE + USW3_MAX_PAYLOAD + USW3_CRC_SIZE)
#define USW3_CHUNK_COUNT ((WAVE_SAMPLE_COUNT + WAVE_CHUNK_SAMPLES - 1u) / WAVE_CHUNK_SAMPLES)

typedef struct { WaveMeasurementIdentity identity; int32_t pcm[WAVE_SAMPLE_COUNT]; } WaveSnapshot;
static WaveSnapshot s_ring[WAVE_CAPTURE_RING_FRAMES];
static uint8_t s_head, s_tail, s_count, s_ready;
static uint16_t s_tx_chunk;
static uint8_t s_next_anchor_slot;
static uint32_t s_next_capture_cycle, s_measurement_id, s_packet_seq;
static uint32_t s_capture_drop, s_tx_drop, s_measurement_drop, s_captured;
static uint16_t s_node_addr;
static uint64_t s_boot_id, s_next_wave_tx_us, s_next_status_us;
static SiteBCycleTracker s_cycles;

static void put16(uint8_t *p,uint16_t v){p[0]=(uint8_t)v;p[1]=(uint8_t)(v>>8);}
static void put32(uint8_t *p,uint32_t v){p[0]=(uint8_t)v;p[1]=(uint8_t)(v>>8);p[2]=(uint8_t)(v>>16);p[3]=(uint8_t)(v>>24);}
static void put64(uint8_t *p,uint64_t v){put32(p,(uint32_t)v);put32(p+4,(uint32_t)(v>>32));}
static uint32_t crc32_ieee(const uint8_t *data,uint32_t len){uint32_t crc=0xffffffffu;while(len--){crc^=*data++;for(uint8_t b=0;b<8u;++b)crc=(crc>>1)^(0xedb88320u&(uint32_t)-(int32_t)(crc&1u));}return ~crc;}

static uint16_t make_packet(uint8_t *out,uint8_t type,uint8_t flags,
 const WaveMeasurementIdentity *id,const SiteBCycleStatus *cycle,
 uint16_t chunk_index,uint16_t chunk_count,uint16_t sample_offset,
 uint16_t sample_count,uint16_t total_samples,const uint8_t *payload,uint16_t payload_len)
{
    SiteBCycleStatus zero; memset(&zero,0,sizeof(zero)); if(!cycle)cycle=&zero;
    memset(out,0,USW3_HEADER_SIZE);out[0]=USW3_MAGIC0;out[1]=USW3_MAGIC1;
    out[2]=USW3_VERSION;out[3]=type;out[4]=flags;out[5]=USW3_HEADER_SIZE;
    put16(out+6,payload_len);put32(out+8,++s_packet_seq);put64(out+12,id?id->boot_id:s_boot_id);
    put32(out+20,id?id->measurement_id:0u);put32(out+24,id?id->cycle_id:cycle->cycle_id);
    put64(out+28,id?id->device_tick_us:0u);put16(out+36,id?id->node_addr:s_node_addr);
    put16(out+38,id?id->bs_addr:0u);out[40]=id?id->acoustic_slot:0xffu;
    out[41]=id?id->group_idx:0xffu;out[42]=id?id->slot_status:0xffu;
    out[43]=id?id->cycle_aligned:cycle->aligned;put16(out+44,chunk_index);
    put16(out+46,chunk_count);put16(out+48,sample_offset);put16(out+50,sample_count);
    put16(out+52,total_samples);out[54]=cycle->expected_mask;out[55]=cycle->received_mask;
    out[56]=cycle->fresh_mask;out[57]=cycle->timeout_mask;out[58]=cycle->error_mask;
    out[59]=cycle->stale_mask;out[60]=cycle->never_seen_mask;out[61]=cycle->cycle_complete;
    put32(out+62,s_capture_drop);put32(out+66,s_tx_drop);
    if(payload_len)memcpy(out+USW3_HEADER_SIZE,payload,payload_len);
    put32(out+USW3_HEADER_SIZE+payload_len,crc32_ieee(out,USW3_HEADER_SIZE+payload_len));
    return (uint16_t)(USW3_HEADER_SIZE+payload_len+USW3_CRC_SIZE);
}

void wave_stream_init(uint16_t node_addr){s_head=s_tail=s_count=s_ready=0u;s_tx_chunk=0u;s_next_anchor_slot=0u;s_next_capture_cycle=0u;s_measurement_id=s_packet_seq=0u;s_capture_drop=s_tx_drop=s_measurement_drop=s_captured=0u;s_node_addr=node_addr;s_boot_id=0u;s_next_wave_tx_us=s_next_status_us=0u;siteb_cycle_tracker_init(&s_cycles);}
uint8_t wave_stream_begin_boot(uint64_t utc_us){if(s_ready)return 1u;if(!utc_us)return 0u;s_boot_id=utc_us;s_ready=1u;s_next_status_us=1000000u;return 1u;}
uint8_t wave_stream_is_ready(void){return s_ready;}

WaveMeasurementIdentity wave_stream_begin_measurement(uint8_t slot,uint32_t cycle_id,uint8_t aligned,uint64_t tick_us){WaveMeasurementIdentity id;memset(&id,0,sizeof(id));id.boot_id=s_boot_id;id.measurement_id=++s_measurement_id;id.cycle_id=cycle_id;id.device_tick_us=tick_us;id.node_addr=s_node_addr;id.acoustic_slot=slot;id.group_idx=0xffu;id.slot_status=SITEB_UNMAPPED_SLOT;id.cycle_aligned=aligned;return id;}
static void sync_cycle(uint32_t cycle_id,uint8_t expected,uint8_t aligned);
uint8_t wave_stream_record_measurement(WaveMeasurementIdentity *id,uint8_t expected,uint8_t tof_valid){if(!id||!s_ready)return 0u;sync_cycle(id->cycle_id,expected,id->cycle_aligned);SiteBSlotStatus status=(SiteBSlotStatus)id->slot_status;uint8_t accepted=siteb_cycle_note(&s_cycles,id->acoustic_slot,id->group_idx,status,tof_valid);if(!accepted&&status==SITEB_SLOT_OK)id->slot_status=id->cycle_aligned?SITEB_DUPLICATE_MEASUREMENT:SITEB_UNALIGNED_CYCLE;return accepted;}
static void snapshot(SiteBCycleStatus *s){memset(s,0,sizeof(*s));if(s_cycles.have_cycle)siteb_cycle_snapshot(&s_cycles,s);}

void wave_stream_send_range(const WaveMeasurementIdentity *id,float tof_ms){uint8_t payload[8],packet[USW3_HEADER_SIZE+8u+USW3_CRC_SIZE];SiteBCycleStatus c;snapshot(&c);put16(payload,id->bs_addr);memcpy(payload+2,&tof_ms,sizeof(tof_ms));payload[6]=id->group_idx;payload[7]=c.fresh_mask;uint16_t len=make_packet(packet,USW3_TYPE_RANGE,0u,id,&c,0,0,0,0,0,payload,sizeof(payload));if(uart1_enqueue_pri_packet(packet,len)!=XST_SUCCESS)s_tx_drop++;}
void wave_stream_send_measurement_error(const WaveMeasurementIdentity *id){uint8_t packet[USW3_HEADER_SIZE+USW3_CRC_SIZE];SiteBCycleStatus c;snapshot(&c);uint16_t len=make_packet(packet,USW3_TYPE_MEAS_ERROR,0u,id,&c,0,0,0,0,0,0,0);if(uart1_enqueue_pri_packet(packet,len)!=XST_SUCCESS)s_tx_drop++;}

void wave_stream_capture_if_due(const WaveMeasurementIdentity *id,const int32_t *pcm24,uint32_t n){if(!SITEB_WAVEFORM_ENABLED_DEFAULT||!id||!pcm24||n!=WAVE_SAMPLE_COUNT||id->acoustic_slot>=4u||id->slot_status!=SITEB_SLOT_OK)return;if(id->cycle_id<s_next_capture_cycle||id->acoustic_slot!=s_next_anchor_slot)return;s_next_capture_cycle=id->cycle_id+WAVE_CAPTURE_EVERY_CYCLES;s_next_anchor_slot=(uint8_t)((s_next_anchor_slot+1u)&3u);if(s_count==WAVE_CAPTURE_RING_FRAMES){s_capture_drop++;return;}WaveSnapshot *d=&s_ring[s_head];d->identity=*id;memcpy(d->pcm,pcm24,sizeof(d->pcm));s_head=(uint8_t)((s_head+1u)%WAVE_CAPTURE_RING_FRAMES);s_count++;s_captured++;}

static void status_payload(uint8_t *p,const SiteBCycleStatus *c){put32(p,s_measurement_id);put32(p+4,s_captured);put32(p+8,s_measurement_drop);put32(p+12,s_capture_drop);put32(p+16,s_tx_drop);put32(p+20,c?c->invalid_slot_count:0u);put32(p+24,c?c->duplicate_count:0u);put32(p+28,c?c->out_of_order_count:0u);
#ifdef SITEB_HOST_TEST
put32(p+32,0u);put32(p+36,0u);put32(p+40,0u);
#else
put32(p+32,fwd_drop_cnt);put32(p+36,pri_drop_cnt);put32(p+40,wave_drop_cnt);
#endif
}
static void send_cycle_status(const SiteBCycleStatus *c){uint8_t payload[44],packet[USW3_HEADER_SIZE+44u+USW3_CRC_SIZE];status_payload(payload,c);uint16_t len=make_packet(packet,USW3_TYPE_CYCLE_STATUS,0u,0,c,0,0,0,0,0,payload,sizeof(payload));if(uart1_enqueue_pri_packet(packet,len)!=XST_SUCCESS)s_tx_drop++;}
static void sync_cycle(uint32_t cycle_id,uint8_t expected,uint8_t aligned){if(!s_cycles.have_cycle){siteb_cycle_begin(&s_cycles,cycle_id,expected,aligned);return;}if(s_cycles.current.cycle_id==cycle_id)return;SiteBCycleStatus closed;siteb_cycle_close(&s_cycles,&closed);send_cycle_status(&closed);siteb_cycle_begin(&s_cycles,cycle_id,expected,aligned);}
static void send_transport_status(uint64_t now){SiteBCycleStatus c;snapshot(&c);uint8_t payload[44],packet[USW3_HEADER_SIZE+44u+USW3_CRC_SIZE];status_payload(payload,&c);uint16_t len=make_packet(packet,USW3_TYPE_STATUS,0u,0,&c,0,0,0,0,0,payload,sizeof(payload));if(uart1_enqueue_pri_packet(packet,len)!=XST_SUCCESS)s_tx_drop++;s_next_status_us=now+1000000u;}

void wave_stream_poll(uint64_t now,uint32_t cycle_id,uint8_t expected,uint8_t aligned){if(!s_ready)return;sync_cycle(cycle_id,expected,aligned);if((int64_t)(now-s_next_status_us)>=0)send_transport_status(now);if(!s_count||(int64_t)(now-s_next_wave_tx_us)<0)return;WaveSnapshot *src=&s_ring[s_tail];uint16_t offset=(uint16_t)(s_tx_chunk*WAVE_CHUNK_SAMPLES),count=WAVE_CHUNK_SAMPLES;if((uint32_t)offset+count>WAVE_SAMPLE_COUNT)count=(uint16_t)(WAVE_SAMPLE_COUNT-offset);uint8_t payload[USW3_MAX_PAYLOAD],packet[USW3_MAX_PACKET];for(uint16_t i=0;i<count;++i){uint32_t v=(uint32_t)src->pcm[offset+i]&0x00ffffffu;payload[i*3u]=(uint8_t)v;payload[i*3u+1u]=(uint8_t)(v>>8);payload[i*3u+2u]=(uint8_t)(v>>16);}SiteBCycleStatus c;snapshot(&c);uint16_t len=make_packet(packet,USW3_TYPE_WAVE_CHUNK,USW3_FLAG_PCM24LE,&src->identity,&c,s_tx_chunk,USW3_CHUNK_COUNT,offset,count,WAVE_SAMPLE_COUNT,payload,(uint16_t)(count*3u));if(uart1_enqueue_wave_packet(packet,len)==XST_SUCCESS){if(++s_tx_chunk==USW3_CHUNK_COUNT){s_tx_chunk=0u;s_tail=(uint8_t)((s_tail+1u)%WAVE_CAPTURE_RING_FRAMES);s_count--;}}else s_tx_drop++;s_next_wave_tx_us=now+((uint64_t)len*1000000u+WAVE_TX_LIMIT_BYTES_PER_SEC-1u)/WAVE_TX_LIMIT_BYTES_PER_SEC;}
uint32_t wave_stream_capture_drop_count(void){return s_capture_drop;}
uint32_t wave_stream_tx_drop_count(void){return s_tx_drop;}
void wave_stream_note_measurement_drop(void){s_measurement_drop++;}
