#ifndef US_LOCATOR_H
#define US_LOCATOR_H

#include <stdint.h>
#include "us_ls_core.h"  // 复用 Position2D、UsLsStat

#define FIELD_X_MIN  (-100.0f)
#define FIELD_X_MAX  (100.0f)
#define FIELD_Y_MIN  (-100.0f)
#define FIELD_Y_MAX  (100.0f)

extern float   g_us_latest_tof_ms[4];
extern uint8_t g_us_latest_valid[4];

void              us_locator_init(void);
void us_locator_sync_anchors(void);
void us_locator_on_tof(uint16_t bs_addr,float tof_ms,uint64_t timestamp_us);
const Position2D *us_locator_get_pos(void);
const UsLsStat   *us_locator_get_stat(void);

#endif