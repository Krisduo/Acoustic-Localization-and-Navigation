#ifndef US_LOCATOR_H
#define US_LOCATOR_H

#include <stdint.h>
#include "us_ls_core.h"
#include "wave_stream.h"
#include "exp_log.h"

#define FIELD_X_MIN  (-100.0f)
#define FIELD_X_MAX  (100.0f)
#define FIELD_Y_MIN  (-100.0f)
#define FIELD_Y_MAX  (100.0f)

typedef struct {
    uint32_t boot_id, meas_id;
    uint64_t rx_ts_us;
    uint16_t bs_addr;
    float tof_ms, dxy_m;
    uint8_t tof_valid, hdist_valid, reported_flag;
} us_latest_measurement_t;

extern us_latest_measurement_t g_us_latest[4];

void              us_locator_init(void);
void us_locator_sync_anchors(void);
void us_locator_on_tof(const WaveMeasurementIdentity *identity, float tof_ms,
                       uint64_t timestamp_us, exp_meas_record_t *record);
const Position2D *us_locator_get_pos(void);
const UsLsStat   *us_locator_get_stat(void);

#endif