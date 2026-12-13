#include "../inc/img_opt.h"
#include "xil_io.h"
#include <string.h>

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
#define REG_EST_X      0x090
#define REG_EST_Y      0x094

#define REG_BS_US      0x050
#define REG_BS_UWB     0x070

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
#define IMG_WIN_LEN    30
#define REG_INV_DT     0x044

typedef struct {
    uint64_t  ts_us;
    float vx,vy;
    uint8_t vvx,vvy;

    float us[4];
    uint8_t usv[4];
    uint64_t  us_ts_us[4];

    float uwb[4];
    uint8_t uwbv[4];
}img_frame_t;

static img_frame_t s_win[IMG_WINDOW];
static uint32_t    s_frame_idx = 0;
static uint8_t     s_use_uwb = 0;
static volatile uint32_t   s_rev = 0;        /* 数据版本号，新数据 +1 */
static uint32_t            s_last_rev = 0;   /* 已经提交给 RTL 的版本号 */
static uint8_t s_have_us = 0;
//增加静态开关
static volatile uint8_t s_img_enabled = 0;

//新增函数
void img_opt_reset_window(void)
{
    memset(s_win, 0, sizeof(s_win));
    s_frame_idx = 0;
    s_rev = 0;
    s_last_rev = 0;
    s_have_us = 0;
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
//新增函数


static inline u32 q16(float v)
{
    float q = v * 4096.0f;
    if (q >= 0.0f) q += 0.5f; else q -= 0.5f;
    return (u32)((s32)q);
}

void img_opt_init(void)
{
    memset(s_win,0,sizeof(s_win));
    s_frame_idx = 0;
    s_use_uwb = 0;
    s_have_us = 0;

    s_img_enabled = 0;
    img_opt_reset_window();

    Xil_Out32(IMG_OPT_BASE + REG_DT, q16(IMG_DT_SEC));
    Xil_Out32(IMG_OPT_BASE + REG_INV_DT,q16(1.0f / IMG_DT_SEC));
    Xil_Out32(IMG_OPT_BASE + REG_INIT_X,   q16(-6.6f));    // zuobiaochuzhi
    Xil_Out32(IMG_OPT_BASE + REG_INIT_Y,   q16(0.5f));     //
    Xil_Out32(IMG_OPT_BASE + REG_USE_UWB,  s_use_uwb);
    Xil_Out32(IMG_OPT_BASE + REG_MI,       (IMG_WIN_LEN) | (IMG_MAX_ITER << 5));
    Xil_Out32(IMG_OPT_BASE + REG_VCOEFF,   q16(5.0f));
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_US, q16(100.0f));
    Xil_Out32(IMG_OPT_BASE + REG_SIGMA_UWB,q16(20.0f));
    Xil_Out32(IMG_OPT_BASE + REG_LM,       q16(0.05f));
    Xil_Out32(IMG_OPT_BASE + REG_MAX_STEP, q16(0.35f));
    Xil_Out32(IMG_OPT_BASE + REG_PIVOT,    1u);
    Xil_Out32(IMG_OPT_BASE + REG_STOP,     q16(0.00000001f));
}

void img_opt_set_initial(float x, float y)
{
    Xil_Out32(IMG_OPT_BASE + REG_INIT_X, q16(x));
    Xil_Out32(IMG_OPT_BASE + REG_INIT_Y, q16(y));
}

void img_opt_set_use_uwb(uint8_t en)
{
    s_use_uwb = en ? 1 : 0;
    Xil_Out32(IMG_OPT_BASE + REG_USE_UWB,  s_use_uwb);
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
    {
        Xil_Out32(IMG_OPT_BASE + REG_BS_US + i * 4, q16(bs_xy[i]));
    }
}

void img_opt_set_bs_uwb(const float bs_xy[8])
{
    for (uint8_t i = 0; i < 8; i++)
    {
        Xil_Out32(IMG_OPT_BASE + REG_BS_UWB + i * 4, q16(bs_xy[i]));
    }
}

void img_opt_update_vel(uint64_t ts_us, float vx, float vy)
{
    if (!s_img_enabled)
        return;

    img_frame_t *f = &s_win[s_frame_idx % IMG_WINDOW];

    memset(f, 0, sizeof(*f));
    f->ts_us = ts_us;
    f->vx = vx;
    f->vy = vy;
    f->vvx = 1;
    f->vvy = 1;

    s_frame_idx++;
    s_rev++;
}
void img_opt_set_us(uint8_t bs_idx,float dist_m, uint64_t ts_us,uint8_t valid)
{
    if (!s_img_enabled)
        return;

    img_frame_t *f;

    if (bs_idx >= 4) return;
    if (s_frame_idx == 0) return;

    f = &s_win[(s_frame_idx - 1) % IMG_WINDOW];

    f->us[bs_idx] = dist_m;
    f->usv[bs_idx] = valid ? 1 : 0;
    f->us_ts_us[bs_idx] = valid ? ts_us : 0;

    s_rev++;
    if (valid) s_have_us = 1;
}

void img_opt_set_uwb(uint8_t bs_idx, float dist_m, uint8_t valid)
{
    if (!s_img_enabled)
        return;

    img_frame_t *f;

    if (bs_idx >= 4)
        return;
    if (s_frame_idx == 0)
        return;

    f = &s_win[(s_frame_idx - 1) % IMG_WINDOW];
    f->uwb[bs_idx]  = dist_m;
    f->uwbv[bs_idx] = valid ? 1u : 0u;
    s_rev++;
}

bool img_opt_submit(float *est_x, float *est_y)
{
    if (!s_img_enabled)
        return false;

    uint32_t ws = (s_frame_idx < IMG_WINDOW) ? s_frame_idx : IMG_WINDOW;
    uint32_t start;
    uint32_t timeout;
    uint32_t rev;

    if(ws == 0)
        return false;

//     if (!s_have_us) {
//     static uint32_t no_us_cnt = 0;
//     if ((no_us_cnt++ % 200) == 0)
//         printf("WAIT_US frame=%lu\n",
//                (unsigned long)s_frame_idx);
//     return false;
// }
//     //等待超声数据到来
//     if (!s_have_us)
//         return false;
    
    /* 没有新数据就不重复启动 RTL */
    if (s_rev == s_last_rev)
        return false;

    /* 当前窗口至少要有超声或UWB锚点，否则纯IMU会飘 */
    uint32_t has_anchor = 0;
    for (uint32_t n = 0; n < ws; n++) {
        const img_frame_t *f = &s_win[(s_frame_idx - ws + n) % IMG_WINDOW];
        for (uint8_t a = 0; a < 4; a++) {
            if (f->usv[a] || f->uwbv[a]) {
                has_anchor = 1;
                break;
            }
        }
        if (has_anchor)
            break;
    }

    if (!has_anchor)
        return false;


    rev = s_rev;   /* 快照：RTL 运行期间新到的数据会再触发一次 */
    start = s_frame_idx - ws;

    for(uint32_t n=0; n<ws ; n++){
        const img_frame_t *f = &s_win[(start + n) % IMG_WINDOW];

        Xil_Out32(IMG_OPT_BASE + REG_VEL_XY + (n*2+0)*4,q16(f->vx));
        Xil_Out32(IMG_OPT_BASE + REG_VEL_XY + (n*2+1)*4,q16(f->vy));
        Xil_Out32(IMG_OPT_BASE + REG_VEL_VAL + (n*2+0)*4, f->vvx);
        Xil_Out32(IMG_OPT_BASE + REG_VEL_VAL + (n*2+1)*4, f->vvy);

        for (int a = 0; a < 4; a++) {
            float rel = 0.0f;
            
            Xil_Out32(IMG_OPT_BASE + REG_US_XY + (n*4+a)*4, q16(f->us[a]));
            Xil_Out32(IMG_OPT_BASE + REG_US_VAL + (n*4+a)*4, f->usv[a]);

            if(f->usv[a] == 1){//超声数据有效
                if(n>0){
                    const img_frame_t *prev = &s_win[(start + n-1) % IMG_WINDOW];
                    float dt =(float)((int64_t)f->ts_us -(int64_t)prev->ts_us) / 1000000.0f;

                    if(dt<=0.0f)
                        dt=IMG_DT_SEC;
                    
                    int64_t diff_us =(int64_t)f->us_ts_us[a] -(int64_t)prev->ts_us;

                    rel = (float)diff_us / 1000000.0f;

                    if (rel < 0.0f) rel = 0.0f;
                    if (rel > dt)   rel = dt;

                }else{
                    rel = IMG_DT_SEC;
                }
            }
            Xil_Out32(IMG_OPT_BASE + REG_US_TIME + (n*4+a)*4, q16(rel));
            Xil_Out32(IMG_OPT_BASE + REG_UWB_XY  + (n*4+a)*4, q16(f->uwb[a]));
            Xil_Out32(IMG_OPT_BASE + REG_UWB_VAL + (n*4+a)*4, f->uwbv[a]);

        }
    }
    /* 每次提交前，把实际窗口大小同步给 RTL，避免前几帧用旧槽位 */
    Xil_Out32(IMG_OPT_BASE + REG_MI, ws | (IMG_MAX_ITER << 5));

    Xil_Out32(IMG_OPT_BASE + REG_CTRL, IMG_CTRL_START);

    timeout = 3000000;

    while((Xil_In32(IMG_OPT_BASE + REG_CTRL) & IMG_CTRL_DONE) == 0){
        if(--timeout == 0)
            return false;
    }
    s_last_rev = rev;   /* 本次窗口已提交 */

    if (est_x)
        *est_x = ((float)(s32)Xil_In32(IMG_OPT_BASE + REG_EST_X)) / 4096.0f;
    if (est_y)
        *est_y = ((float)(s32)Xil_In32(IMG_OPT_BASE + REG_EST_Y)) / 4096.0f;

    return true;


}


uint32_t img_opt_frame_count(void)
{
    return s_frame_idx;
}

