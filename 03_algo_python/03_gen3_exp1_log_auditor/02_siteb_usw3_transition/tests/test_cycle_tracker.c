/* NEW: SOFTWARE_SIM tests; no hardware claims. */
#include "../node/inc/siteb_acquisition.h"
#include <assert.h>
#include <stdio.h>

static void normal_and_missing(void)
{
    SiteBCycleTracker t; SiteBCycleStatus s;
    siteb_cycle_tracker_init(&t);
    siteb_cycle_begin(&t, 10u, 0x0fu, 1u);
    for (uint8_t i=0;i<4u;++i) assert(siteb_cycle_note(&t,i,i,SITEB_SLOT_OK,1u));
    siteb_cycle_close(&t,&s);
    assert(s.cycle_complete && s.fresh_mask==0x0f && s.timeout_mask==0u);

    siteb_cycle_begin(&t,11u,0x0fu,1u);
    for(uint8_t i=1;i<4u;++i) assert(siteb_cycle_note(&t,i,i,SITEB_SLOT_OK,1u));
    siteb_cycle_close(&t,&s);
    assert(!s.cycle_complete && s.timeout_mask==0x01u && s.stale_mask==0x01u);

    /* Continuous BS1 dropout stays traceable in every real cycle. */
    for(uint32_t cycle=12u;cycle<15u;++cycle){
        siteb_cycle_begin(&t,cycle,0x0fu,1u);
        for(uint8_t i=1;i<4u;++i)assert(siteb_cycle_note(&t,i,i,SITEB_SLOT_OK,1u));
        siteb_cycle_close(&t,&s);
        assert(s.timeout_mask==0x01u && s.stale_mask==0x01u && !s.cycle_complete);
    }

    siteb_cycle_begin(&t,15u,0x0fu,1u);
    for(uint8_t i=0;i<4u;++i) assert(siteb_cycle_note(&t,i,i,SITEB_SLOT_OK,1u));
    siteb_cycle_close(&t,&s);
    assert(s.cycle_complete && !(s.stale_mask&1u));
}

static void strict_mapping(void)
{
    const uint8_t slots[4]={0,1,2,3}; const uint16_t addr[4]={1,2,3,4};
    uint16_t a=99; uint8_t g=99;
    assert(siteb_map_slot(2,slots,addr,4,&a,&g)==SITEB_SLOT_OK && a==3 && g==2);
    assert(siteb_map_slot(4,slots,addr,4,&a,&g)==SITEB_INVALID_SLOT && a==0 && g==0xff);
    const uint8_t bad[4]={0,1,1,3};
    assert(siteb_map_slot(1,bad,addr,4,&a,&g)==SITEB_DUPLICATE_SLOT_MAPPING);
    assert(siteb_map_slot(2,bad,addr,4,&a,&g)==SITEB_UNMAPPED_SLOT);
}

static void duplicate_order_alignment_and_wrap(void)
{
    SiteBCycleTracker t; SiteBCycleStatus s; siteb_cycle_tracker_init(&t);
    siteb_cycle_begin(&t,0xfffffffeu,0x0fu,0u);
    assert(!siteb_cycle_note(&t,0,0,SITEB_SLOT_OK,1));
    siteb_cycle_close(&t,&s); assert(!s.cycle_complete && (s.error_mask&1u));
    siteb_cycle_begin(&t,0xffffffffu,0x0fu,1u);
    assert(siteb_cycle_note(&t,1,1,SITEB_SLOT_OK,1));
    assert(!siteb_cycle_note(&t,1,1,SITEB_SLOT_OK,1));
    assert(!siteb_cycle_note(&t,0,0,SITEB_SLOT_OK,1));
    siteb_cycle_close(&t,&s);
    assert(s.duplicate_count==1u && s.out_of_order_count==1u && !s.cycle_complete);
    /* uint32 wrap is unambiguous with boot_id; it does not infer a reboot. */
    siteb_cycle_begin(&t,0u,0x0fu,1u); assert(t.current.cycle_id==0u);
}

int main(void)
{
    normal_and_missing(); strict_mapping(); duplicate_order_alignment_and_wrap();
    puts("SOFTWARE_SIM_PASS cycle_tracker"); return 0;
}
