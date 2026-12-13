#ifndef IMG_OPT_H
#define IMG_OPT_H

#include <stdint.h>
#include <stdbool.h>

#define IMG_OPT_BASE  0x40020000
#define IMG_WINDOW    30



void img_opt_init(void);
//新增三个接口
void img_opt_reset_window(void);
void img_opt_enable(void);
uint8_t img_opt_is_enabled(void);


void img_opt_set_initial(float x, float y);
void img_opt_set_use_uwb(uint8_t en);
void img_opt_set_v_weight(float w);
void img_opt_set_us_weight(float w);
void img_opt_set_uwb_weight(float w);

void img_opt_set_bs_us(const float bs_xy[8]);
void img_opt_set_bs_uwb(const float bs_xy[8]);

typedef enum {
    OPT_OK = 0,
    OPT_FAIL_DISABLED,
    OPT_FAIL_EMPTY_WIN,
    OPT_FAIL_NO_NEW_REV,
    OPT_FAIL_NO_ANCHOR,
    OPT_FAIL_PL_TIMEOUT,
    OPT_FAIL_PL_NUMERICAL,
    OPT_FAIL_NOT_CONVERGED,
    OPT_FAIL_PL_STATUS_UNSUPPORTED
} img_opt_fail_reason_t;

#define IMG_STATUS_VERSION_MASK 0xff000000u
#define IMG_STATUS_VERSION_V1   0xa1000000u
#define IMG_STATUS_EST_VALID    (1u << 8)
#define IMG_STATUS_SOLVER_FAIL  (1u << 9)
#define IMG_STATUS_CONVERGED    (1u << 10)
#define IMG_STATUS_ITER_SHIFT   16u

typedef struct {
    uint32_t solve_id;
    img_opt_fail_reason_t reason;
    float x, y;
    uint8_t output_valid, iter_used;
    uint32_t pl_status_raw;
} img_opt_result_t;

void img_opt_update_vel(uint64_t ts_us, float source_ts_s, float vx, float vy);
void img_opt_set_us(uint8_t bs_idx, float dist_m, uint64_t ts_us,
                    uint64_t isr_ts_us, uint32_t meas_boot_id,
                    uint32_t meas_id, uint8_t valid);
void img_opt_set_uwb(uint8_t bs_idx, float dist_m, uint8_t valid);

img_opt_result_t img_opt_submit_ex(void);
uint32_t img_opt_frame_count(void);

#endif
