#include "../inc/img_opt.h"
#include "../inc/axi_timer.h"
#include "../inc/exp_irq.h"
#include "../inc/exp_log.h"
#include "xil_io.h"
#include <string.h>
#include <math.h>

#define REG_CTRL       0x000
#define REG_STATUS     0x004
#define REG_DT         0x00C
#define REG_INIT_X     0x010
#define REG_INIT_Y     0x014
#define REG_USE_UWB    0x018
#define REG_MI         0x01C
#define REG_VCOEFF     0x024
#define REG_SIGMA_US   0x028
#define REG_SIGMA_UWB  0x02C
#define REG_LM         0x030
#define REG_MAX_STEP   0x038
#define REG_PIVOT      0x03C
#define REG_STOP       0x040
#define REG_INV_DT     0x044
#define REG_BS_US      0x050
#define REG_BS_UWB     0x070
#define REG_EST_X      0x090
#define REG_EST_Y      0x094
#define REG_VEL_XY     0x100
#define REG_VEL_VAL    0x200
#define REG_US_XY      0x300
#define REG_US_VAL     0x500
#define REG_US_TIME    0x700
#define REG_UWB_XY     0x900
#define REG_UWB_VAL    0xB00
#define IMG_CTRL_START 0x1u
#define IMG_CTRL_DONE  0x2u
#define IMG_DT_SEC     0.02f
#define IMG_MAX_ITER   10

typedef struct {
    uint64_t ts_us;
    float source_ts_s, vx, vy;
    uint8_t vvx, vvy;
    float us[4];
    uint8_t usv[4];
    uint64_t us_ts_us[4], us_isr_ts_us[4];
    uint32_t us_boot_id[4];
    float uwb[4];
    uint8_t uwbv[4];
} img_frame_t;

typedef struct {
    img_frame_t frames[IMG_WINDOW];
    uint32_t us_meas_id[IMG_WINDOW][4];
    uint32_t frame_idx, rev;
    uint8_t enabled;
} img_opt_snapshot_t;

static img_frame_t s_win[IMG_WINDOW];
static uint32_t s_us_meas_id[IMG_WINDOW][4];
static uint32_t s_frame_idx, s_last_rev, s_solve_id;
static volatile uint32_t s_rev;
static volatile uint8_t s_img_enabled;
static uint8_t s_use_uwb;

void img_opt_reset_window(void)
{
    uint32_t irq = exp_irq_save();
    memset(s_win, 0, sizeof(s_win));
    memset(s_us_meas_id, 0, sizeof(s_us_meas_id));
    s_frame_idx = s_rev = s_last_rev = 0;
    exp_irq_restore(irq);
}

void img_opt_enable(void)
{
    img_opt_reset_window();
    s_img_enabled = 1;
}

uint8_t img_opt_is_enabled(void)
{
    return s_img_enabled;
}

static inline u32 q16(float v)
{
    float q = v * 4096.0f;
    if (q >= 0.0f) q += 0.5f; else q -= 0.5f;
    return (u32)((s32)q);
}

void img_opt_init(void)
{
    s_use_uwb = 0;
    s_img_enabled = 0;
    img_opt_reset_window();
    Xil_Out32(IMG_OPT_BASE + REG_DT, q16(IMG_DT_SEC));
    Xil_Out32(IMG_OPT_BASE + REG_INV_DT, q16(1.0f / IMG_DT_SEC));
    Xil_Out32(IMG_OPT_BASE + REG_INIT_X, q16(-6.6f));
    Xil_Out32(IMG_OPT_BASE + REG_INIT_Y, q16(0.5f));
    Xil_Out32(IMG_OPT_BASE + REG_USE_UWB, s_use_uwb);
    Xil_Out32(IMG_OPT_BASE + REG_MI, IMG_WINDOW | (IMG_MAX_ITER << 5));
    Xil_Out32(IMG_OPT_BASE + REG_VCOEFF, q16(5.0f));
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_US, q16(100.0f));
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_UWB, q16(20.0f));
    Xil_Out32(IMG_OPT_BASE + REG_LM, q16(0.05f));
    Xil_Out32(IMG_OPT_BASE + REG_MAX_STEP, q16(0.35f));
    Xil_Out32(IMG_OPT_BASE + REG_PIVOT, 1u);
    /* Q12 squared-step threshold: 1/4096 = 0.000244140625 m^2. */
    Xil_Out32(IMG_OPT_BASE + REG_STOP, 1u);
}

void img_opt_set_initial(float x, float y)
{
    Xil_Out32(IMG_OPT_BASE + REG_INIT_X, q16(x));
    Xil_Out32(IMG_OPT_BASE + REG_INIT_Y, q16(y));
}

void img_opt_set_use_uwb(uint8_t en)
{
    s_use_uwb = en ? 1 : 0;
    Xil_Out32(IMG_OPT_BASE + REG_USE_UWB, s_use_uwb);
}

void img_opt_set_v_weight(float w)
{
    Xil_Out32(IMG_OPT_BASE + REG_VCOEFF, q16(w));
}

void img_opt_set_us_weight(float w)
{
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_US, q16(w));
}

void img_opt_set_uwb_weight(float w)
{
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_UWB, q16(w));
}

void img_opt_set_bs_us(const float bs_xy[8])
{
    for (uint8_t i = 0; i < 8; i++)
        Xil_Out32(IMG_OPT_BASE + REG_BS_US + i * 4, q16(bs_xy[i]));
}

void img_opt_set_bs_uwb(const float bs_xy[8])
{
    for (uint8_t i = 0; i < 8; i++)
        Xil_Out32(IMG_OPT_BASE + REG_BS_UWB + i * 4, q16(bs_xy[i]));
}

void img_opt_update_vel(uint64_t ts_us, float source_ts_s, float vx, float vy)
{
    if (!s_img_enabled) return;
    uint32_t index = s_frame_idx % IMG_WINDOW;
    img_frame_t *f = &s_win[index];
    memset(f, 0, sizeof(*f));
    memset(s_us_meas_id[index], 0, sizeof(s_us_meas_id[index]));
    f->ts_us = ts_us;
    f->source_ts_s = source_ts_s;
    f->vx = vx;
    f->vy = vy;
    f->vvx = f->vvy = 1;
    s_frame_idx++;
    s_rev++;
}

void img_opt_set_us(uint8_t bs_idx, float dist_m, uint64_t ts_us,
                    uint64_t isr_ts_us, uint32_t meas_boot_id,
                    uint32_t meas_id, uint8_t valid)
{
    uint32_t irq = exp_irq_save();
    if (s_img_enabled && bs_idx < 4 && s_frame_idx != 0) {
        uint32_t index = (s_frame_idx - 1) % IMG_WINDOW;
        img_frame_t *f = &s_win[index];
        f->us[bs_idx] = dist_m;
        f->usv[bs_idx] = valid ? 1 : 0;
        f->us_ts_us[bs_idx] = valid ? ts_us : 0;
        f->us_isr_ts_us[bs_idx] = isr_ts_us;
        f->us_boot_id[bs_idx] = meas_boot_id;
        s_us_meas_id[index][bs_idx] = meas_id;
        s_rev++;
    }
    exp_irq_restore(irq);
}

void img_opt_set_uwb(uint8_t bs_idx, float dist_m, uint8_t valid)
{
    if (!s_img_enabled || bs_idx >= 4 || s_frame_idx == 0) return;
    img_frame_t *f = &s_win[(s_frame_idx - 1) % IMG_WINDOW];
    f->uwb[bs_idx] = dist_m;
    f->uwbv[bs_idx] = valid ? 1 : 0;
    s_rev++;
}

img_opt_result_t img_opt_submit_ex(void)
{
    /* Static storage avoids exhausting the 8 KiB application stack. */
    static img_opt_snapshot_t snapshot;
    img_opt_result_t result = {0};
    exp_solve_record_t record = {0};
    uint32_t irq, ws, start, timeout, previous_done;
    uint16_t ref_index = 0;
    result.solve_id = ++s_solve_id;
    result.reason = OPT_FAIL_DISABLED;
    result.x = result.y = NAN;
    record.solve_id = result.solve_id;
    record.config_ver = EXP_CONFIG_VER;

    irq = exp_irq_save();
    memcpy(snapshot.frames, s_win, sizeof(s_win));
    memcpy(snapshot.us_meas_id, s_us_meas_id, sizeof(s_us_meas_id));
    snapshot.frame_idx = s_frame_idx;
    snapshot.rev = s_rev;
    snapshot.enabled = s_img_enabled;
    record.solve_ts_us = timestamp_now_us();
    exp_irq_restore(irq);

    ws = snapshot.frame_idx < IMG_WINDOW ? snapshot.frame_idx : IMG_WINDOW;
    start = snapshot.frame_idx - ws;
    record.win_rev = snapshot.rev;
    record.win_imu_count = (uint8_t)ws;
    for (uint32_t n = 0; n < ws; n++) {
        const img_frame_t *f = &snapshot.frames[(start + n) % IMG_WINDOW];
        for (uint8_t a = 0; a < 4; a++) {
            if (f->usv[a]) {
                record.win_us_valid_cnt++;
                record.active_us_mask |= (uint8_t)(1u << a);
            }
            if (f->uwbv[a]) record.win_uwb_valid_cnt++;
        }
    }
    if (!snapshot.enabled) goto finished;
    if (ws == 0) {
        result.reason = OPT_FAIL_EMPTY_WIN;
        goto finished;
    }
    if (snapshot.rev == s_last_rev) {
        result.reason = OPT_FAIL_NO_NEW_REV;
        goto finished;
    }
    if (record.win_us_valid_cnt == 0 && record.win_uwb_valid_cnt == 0) {
        result.reason = OPT_FAIL_NO_ANCHOR;
        goto finished;
    }

    for (uint32_t n = 0; n < ws; n++) {
        uint32_t index = (start + n) % IMG_WINDOW;
        const img_frame_t *f = &snapshot.frames[index];
        Xil_Out32(IMG_OPT_BASE + REG_VEL_XY + (n*2)*4, q16(f->vx));
        Xil_Out32(IMG_OPT_BASE + REG_VEL_XY + (n*2+1)*4, q16(f->vy));
        Xil_Out32(IMG_OPT_BASE + REG_VEL_VAL + (n*2)*4, f->vvx);
        Xil_Out32(IMG_OPT_BASE + REG_VEL_VAL + (n*2+1)*4, f->vvy);
        for (uint8_t a = 0; a < 4; a++) {
            float rel = 0.0f;
            if (f->usv[a] == 1) {
                if (n > 0) {
                    const img_frame_t *prev = &snapshot.frames[(start+n-1) % IMG_WINDOW];
                    float dt = (float)((int64_t)f->ts_us - (int64_t)prev->ts_us) / 1000000.0f;
                    if (dt <= 0.0f) dt = IMG_DT_SEC;
                    rel = (float)((int64_t)f->us_ts_us[a] - (int64_t)prev->ts_us) / 1000000.0f;
                    if (rel < 0.0f) rel = 0.0f;
                    if (rel > dt) rel = dt;
                } else {
                    rel = IMG_DT_SEC;
                }
            }
            u32 distance_q = q16(f->us[a]);
            u32 rel_q = q16(rel);
            Xil_Out32(IMG_OPT_BASE + REG_US_XY + (n*4+a)*4, distance_q);
            Xil_Out32(IMG_OPT_BASE + REG_US_VAL + (n*4+a)*4, f->usv[a]);
            Xil_Out32(IMG_OPT_BASE + REG_US_TIME + (n*4+a)*4, rel_q);
            Xil_Out32(IMG_OPT_BASE + REG_UWB_XY + (n*4+a)*4, q16(f->uwb[a]));
            Xil_Out32(IMG_OPT_BASE + REG_UWB_VAL + (n*4+a)*4, f->uwbv[a]);
            if (f->usv[a]) {
                exp_used_ref_t ref = {0};
                ref.solve_id = result.solve_id;
                ref.ref_index = ref_index++;
                ref.ref_count = record.win_us_valid_cnt;
                ref.frame_idx = start + n;
                ref.window_idx = (uint8_t)n;
                ref.bs_idx = a;
                ref.meas_boot_id = f->us_boot_id[a];
                ref.meas_id = snapshot.us_meas_id[index][a];
                ref.dxy_m = f->us[a];
                ref.us_ts_us = f->us_ts_us[a];
                ref.isr_ts_us = f->us_isr_ts_us[a];
                ref.imu_ts_us = f->ts_us;
                ref.imu_source_ts_s = f->source_ts_s;
                ref.dxy_q12 = (int32_t)distance_q;
                ref.rel_q12 = (int32_t)rel_q;
                exp_log_used_ref(&ref);
            }
        }
    }
    Xil_Out32(IMG_OPT_BASE + REG_MI, ws | (IMG_MAX_ITER << 5));
    previous_done = Xil_In32(IMG_OPT_BASE + REG_CTRL) & IMG_CTRL_DONE;
    Xil_Out32(IMG_OPT_BASE + REG_CTRL, IMG_CTRL_START);
    timeout = 3000000;
    result.reason = OPT_FAIL_PL_TIMEOUT;
    /* Old bitstreams clear the previous DONE only after loading the window. */
    while (previous_done && (Xil_In32(IMG_OPT_BASE + REG_CTRL) & IMG_CTRL_DONE)) {
        if (--timeout == 0) goto read_failure_status;
    }
    while ((Xil_In32(IMG_OPT_BASE + REG_CTRL) & IMG_CTRL_DONE) == 0) {
        if (--timeout == 0) goto read_failure_status;
    }
    s_last_rev = snapshot.rev;
    result.pl_status_raw = Xil_In32(IMG_OPT_BASE + REG_STATUS);
    result.x = (float)(s32)Xil_In32(IMG_OPT_BASE + REG_EST_X) / 4096.0f;
    result.y = (float)(s32)Xil_In32(IMG_OPT_BASE + REG_EST_Y) / 4096.0f;
    result.iter_used = (uint8_t)(result.pl_status_raw >> IMG_STATUS_ITER_SHIFT);
    if ((result.pl_status_raw & IMG_STATUS_VERSION_MASK) != IMG_STATUS_VERSION_V1) {
        result.reason = OPT_FAIL_PL_STATUS_UNSUPPORTED;
        result.iter_used = (uint8_t)result.pl_status_raw;
    } else if ((result.pl_status_raw & IMG_STATUS_SOLVER_FAIL) ||
               !isfinite(result.x) || !isfinite(result.y)) {
        result.reason = OPT_FAIL_PL_NUMERICAL;
    } else if (!(result.pl_status_raw & IMG_STATUS_CONVERGED)) {
        result.reason = OPT_FAIL_NOT_CONVERGED;
    } else if (!(result.pl_status_raw & IMG_STATUS_EST_VALID)) {
        result.reason = OPT_FAIL_PL_NUMERICAL;
    } else {
        result.reason = OPT_OK;
        result.output_valid = 1;
    }
    goto finished;
read_failure_status:
    result.pl_status_raw = Xil_In32(IMG_OPT_BASE + REG_STATUS);
finished:
    record.success = result.output_valid;
    record.reason_code = (uint8_t)result.reason;
    record.pl_status_raw = result.pl_status_raw;
    exp_log_solve(&record);
    return result;
}

uint32_t img_opt_frame_count(void)
{
    return s_frame_idx;
}
