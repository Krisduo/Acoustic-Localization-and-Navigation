/* NEW: SOFTWARE_SIM test of the actual USW3 encoder/boot retention path. */
#include "../node/inc/wave_stream.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint8_t packets[64][320];
static uint16_t lengths[64];
static unsigned packet_count;
int uart1_enqueue_pri_packet(const uint8_t *p,uint16_t n){assert(packet_count<64);memcpy(packets[packet_count],p,n);lengths[packet_count++]=n;return 0;}
int uart1_enqueue_wave_packet(const uint8_t *p,uint16_t n){return uart1_enqueue_pri_packet(p,n);}
static uint32_t le32(const uint8_t *p){return (uint32_t)p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24);}
static uint64_t le64(const uint8_t *p){return (uint64_t)le32(p)|((uint64_t)le32(p+4)<<32);}

static WaveMeasurementIdentity measurement(uint32_t cycle,uint8_t slot,uint64_t tick)
{
    WaveMeasurementIdentity id=wave_stream_begin_measurement(slot,cycle,1u,tick);
    id.bs_addr=(uint16_t)(slot+1u);id.group_idx=slot;id.slot_status=SITEB_SLOT_OK;
    return id;
}

int main(void)
{
    wave_stream_init(0x0100u);assert(!wave_stream_is_ready());
    assert(!wave_stream_begin_boot(0u));assert(wave_stream_begin_boot(1234567890123ull));
    assert(wave_stream_begin_boot(9999999999999ull)); /* reconnect/resync retains boot */
    for(uint8_t slot=0;slot<4u;++slot){
        WaveMeasurementIdentity id=measurement(10u,slot,1000u+slot);
        assert(id.boot_id==1234567890123ull);
        assert(wave_stream_record_measurement(&id,0x0fu,1u));
        wave_stream_send_range(&id,8.0f+(float)slot);
    }
    wave_stream_poll(2000000u,11u,0x0fu,1u); /* closes complete cycle 10 */
    int found_cycle=0;
    for(unsigned i=0;i<packet_count;++i){
        assert(packets[i][2]==3u && packets[i][5]==72u);
        assert(le64(packets[i]+12)==1234567890123ull);
        if(packets[i][3]==4u){found_cycle=1;assert(le32(packets[i]+24)==10u);assert(packets[i][54]==15u);assert(packets[i][56]==15u);assert(packets[i][61]==1u);}
    }
    assert(found_cycle);
    WaveMeasurementIdentity bad=measurement(11u,0u,3000u);bad.slot_status=SITEB_INVALID_SLOT;bad.group_idx=0xffu;bad.bs_addr=0u;
    assert(!wave_stream_record_measurement(&bad,0x0fu,0u));wave_stream_send_measurement_error(&bad);
    assert(packets[packet_count-1][3]==5u && packets[packet_count-1][40]==0u);
    /* A device restart reinitializes state and obtains a different synchronized ID. */
    wave_stream_init(0x0100u);assert(wave_stream_begin_boot(1234567890124ull));
    WaveMeasurementIdentity restarted=measurement(0u,0u,10u);
    assert(restarted.boot_id==1234567890124ull);
    puts("SOFTWARE_SIM_PASS wave_stream_usw3_boot_reconnect");return 0;
}
