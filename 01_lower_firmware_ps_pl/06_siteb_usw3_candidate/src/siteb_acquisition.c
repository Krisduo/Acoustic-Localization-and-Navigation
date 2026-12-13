/* NEW: no Xilinx dependency; exercised by tests/test_cycle_tracker.c. */
#include "../inc/siteb_acquisition.h"
#include <string.h>

SiteBSlotStatus siteb_map_slot(uint8_t raw_slot,
                               const uint8_t *slots,
                               const uint16_t *addresses,
                               uint8_t count,
                               uint16_t *address,
                               uint8_t *group_idx)
{
    uint8_t matches = 0u;
    uint8_t match = 0xffu;
    if (address) *address = 0u;
    if (group_idx) *group_idx = 0xffu;
    if (raw_slot >= 4u || !slots || !addresses)
        return SITEB_INVALID_SLOT;
    for (uint8_t i = 0u; i < count; ++i) {
        if (slots[i] == raw_slot) { matches++; match = i; }
    }
    if (matches == 0u) return SITEB_UNMAPPED_SLOT;
    if (matches != 1u) return SITEB_DUPLICATE_SLOT_MAPPING;
    if (address) *address = addresses[match];
    if (group_idx) *group_idx = match;
    return SITEB_SLOT_OK;
}

uint8_t siteb_expected_mask(const uint8_t *slots, uint8_t count)
{
    uint8_t result = 0u;
    if (!slots) return 0u;
    for (uint8_t i = 0u; i < count && i < 8u; ++i)
        if (slots[i] < 4u) result |= (uint8_t)(1u << i);
    return result;
}

void siteb_cycle_tracker_init(SiteBCycleTracker *t)
{
    if (t) memset(t, 0, sizeof(*t));
}

void siteb_cycle_begin(SiteBCycleTracker *t, uint32_t cycle_id,
                       uint8_t expected_mask, uint8_t aligned)
{
    if (!t) return;
    memset(&t->current, 0, sizeof(t->current));
    t->current.cycle_id = cycle_id;
    t->current.expected_mask = expected_mask;
    t->current.aligned = aligned ? 1u : 0u;
    t->have_cycle = 1u;
    t->have_last_slot = 0u;
}

uint8_t siteb_cycle_note(SiteBCycleTracker *t, uint8_t raw_slot,
                         uint8_t group_idx, SiteBSlotStatus status,
                         uint8_t tof_valid)
{
    if (!t || !t->have_cycle) return 0u;
    uint8_t bit = group_idx < 8u ? (uint8_t)(1u << group_idx) : 0u;
    if (raw_slot >= 4u || group_idx >= 8u) {
        t->current.error_mask |= 0x80u;
        t->current.invalid_slot_count++;
        return 0u;
    }
    if (t->have_last_slot && raw_slot < t->last_slot) {
        t->current.out_of_order_count++;
        t->current.error_mask |= bit;
        status = SITEB_OUT_OF_ORDER;
    }
    t->last_slot = raw_slot;
    t->have_last_slot = 1u;
    if (t->current.received_mask & bit) {
        t->current.duplicate_count++;
        t->current.error_mask |= bit;
        return 0u;
    }
    t->current.received_mask |= bit;
    if (!t->current.aligned) status = SITEB_UNALIGNED_CYCLE;
    if (status != SITEB_SLOT_OK || !tof_valid) {
        t->current.error_mask |= bit;
        return 0u;
    }
    t->current.fresh_mask |= bit;
    t->ever_seen_mask |= bit;
    return 1u;
}

static void finalize(const SiteBCycleTracker *t, SiteBCycleStatus *s)
{
    *s = t->current;
    s->timeout_mask = (uint8_t)(s->expected_mask & (uint8_t)~s->received_mask);
    s->stale_mask = (uint8_t)(s->expected_mask & t->ever_seen_mask
                              & (uint8_t)~s->fresh_mask);
    s->never_seen_mask = (uint8_t)(s->expected_mask & (uint8_t)~t->ever_seen_mask);
    s->cycle_complete = (uint8_t)(s->aligned
        && s->fresh_mask == s->expected_mask
        && s->timeout_mask == 0u && s->error_mask == 0u);
}

void siteb_cycle_snapshot(const SiteBCycleTracker *t, SiteBCycleStatus *s)
{
    if (!t || !s) return;
    finalize(t, s);
}

void siteb_cycle_close(SiteBCycleTracker *t, SiteBCycleStatus *s)
{
    if (!t || !s) return;
    finalize(t, s);
    t->have_cycle = 0u;
}
