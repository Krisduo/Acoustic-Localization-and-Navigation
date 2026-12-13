#ifndef EXP_LOG_H
#define EXP_LOG_H

#include <stdint.h>

#ifndef EXP_LOG_DEFAULT_ENABLE
#define EXP_LOG_DEFAULT_ENABLE 1
#endif
#define EXP_CONFIG_VER 0x00010001u
#define EXP_LOG_SCHEMA_VER 1u

extern volatile uint8_t g_exp_log_enable;
extern volatile uint32_t g_boot_id;

typedef enum {
    EXP_MEAS_OK, EXP_MEAS_NO_PEAK, EXP_MEAS_INVALID_SLOT_MAP,
    EXP_MEAS_UNKNOWN_BS, EXP_MEAS_HDIST_INVALID, EXP_MEAS_OPT_DISABLED,
    EXP_MEAS_BRAM_OVERRUN
} exp_meas_status_t;

typedef enum {
    EXP_POS_VALID_ABS, EXP_POS_PREDICTED_ONLY, EXP_POS_INVALID
} exp_pos_type_t;

typedef struct {
    uint32_t boot_id, meas_id;
    uint8_t slot_id;
    uint16_t bs_addr;
    int8_t bs_idx;
    uint64_t isr_ts_us, proc_ts_us;
    float tof_ms, sound_speed_mps, d3d_m, dxy_m, z_tag_m;
    uint8_t status_code, tof_valid, hdist_valid;
} exp_meas_record_t;

typedef struct {
    uint32_t solve_id;
    uint64_t solve_ts_us;
    uint32_t win_rev;
    uint8_t win_imu_count;
    uint16_t win_us_valid_cnt, win_uwb_valid_cnt;
    uint8_t active_us_mask, success, reason_code;
    uint32_t pl_status_raw, config_ver;
} exp_solve_record_t;

typedef struct {
    uint32_t solve_id;
    uint16_t ref_index, ref_count;
    uint32_t frame_idx;
    uint8_t window_idx, bs_idx;
    uint32_t meas_boot_id, meas_id;
    float dxy_m;
    uint64_t us_ts_us, isr_ts_us, imu_ts_us;
    float imu_source_ts_s;
    int32_t dxy_q12, rel_q12;
} exp_used_ref_t;

typedef struct {
    uint32_t solve_id;
    uint64_t pos_ts_us;
    float x_m, y_m;
    uint8_t output_valid, output_type;
} exp_pos_record_t;

void exp_log_init(uint16_t node_addr);
void exp_log_poll(uint64_t now_us);
void exp_log_meas(const exp_meas_record_t *record);
void exp_log_solve(const exp_solve_record_t *record);
void exp_log_used_ref(const exp_used_ref_t *record);
void exp_log_pos(const exp_pos_record_t *record);
void exp_log_set_slot_counters(uint32_t invalid, uint32_t unmatched,
                               uint32_t duplicate);
uint32_t exp_log_drop_count(void);
uint32_t exp_log_high_water(void);

#endif
