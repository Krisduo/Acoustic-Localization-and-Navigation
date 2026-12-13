/* NEW: pure, host-testable Site B cycle bookkeeping. */
#ifndef SITEB_ACQUISITION_H
#define SITEB_ACQUISITION_H

#include <stdint.h>

typedef enum {
    SITEB_SLOT_OK = 0,
    SITEB_INVALID_SLOT = 1,
    SITEB_UNMAPPED_SLOT = 2,
    SITEB_UNALIGNED_CYCLE = 3,
    SITEB_DUPLICATE_MEASUREMENT = 4,
    SITEB_OUT_OF_ORDER = 5,
    SITEB_TOF_INVALID = 6,
    SITEB_DUPLICATE_SLOT_MAPPING = 7
} SiteBSlotStatus;

typedef struct {
    uint32_t cycle_id;
    uint8_t expected_mask;
    uint8_t received_mask;
    uint8_t fresh_mask;
    uint8_t timeout_mask;
    uint8_t error_mask;       /* bits 0..3 anchors; bit 7 unassigned slot error */
    uint8_t stale_mask;
    uint8_t never_seen_mask;
    uint8_t cycle_complete;
    uint8_t aligned;
    uint32_t invalid_slot_count;
    uint32_t duplicate_count;
    uint32_t out_of_order_count;
} SiteBCycleStatus;

typedef struct {
    SiteBCycleStatus current;
    uint8_t ever_seen_mask;
    uint8_t have_cycle;
    uint8_t last_slot;
    uint8_t have_last_slot;
} SiteBCycleTracker;

/* Returns SITEB_SLOT_OK only for one unique configured mapping. */
SiteBSlotStatus siteb_map_slot(uint8_t raw_slot,
                               const uint8_t *slots,
                               const uint16_t *addresses,
                               uint8_t count,
                               uint16_t *address,
                               uint8_t *group_idx);
uint8_t siteb_expected_mask(const uint8_t *slots, uint8_t count);

void siteb_cycle_tracker_init(SiteBCycleTracker *tracker);
void siteb_cycle_begin(SiteBCycleTracker *tracker, uint32_t cycle_id,
                       uint8_t expected_mask, uint8_t aligned);
/* Returns 1 only when this observation is safe to publish as a fresh range. */
uint8_t siteb_cycle_note(SiteBCycleTracker *tracker, uint8_t raw_slot,
                         uint8_t group_idx, SiteBSlotStatus status,
                         uint8_t tof_valid);
void siteb_cycle_snapshot(const SiteBCycleTracker *tracker,
                          SiteBCycleStatus *status);
void siteb_cycle_close(SiteBCycleTracker *tracker, SiteBCycleStatus *status);

#endif
