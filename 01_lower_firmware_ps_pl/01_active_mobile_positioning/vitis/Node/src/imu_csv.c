#include "../inc/imu_csv.h"
#include "../inc/img_opt.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "../inc/bs_group.h"
#include "../inc/axi_timer.h"

#define UWB_TAG_Z  0.22f   /* 节点上UWB模块高度，按实际改 */

#ifndef M_PI
#define M_PI 3.14159265358979323846f
#endif

#define IMG_DECIM  1u   /* 50Hz */
static uint32_t s_img_decim = 0;


#define IMU_G      9.81f
#define MAX_DT     0.1f
#define IMU_DT_SEC   0.02f   /* 实际一帧时间，单位s */
#define PRINT_EVERY 5

#define BIAS_CAL_SAMPLES 100u   /* 100帧 * 0.02s = 2s */

static float s_last_ts = -1.0f;
static float s_vx = 0.0f;
static float s_vy = 0.0f;
static uint32_t s_cnt = 0;
#define YAW0_DEG  90.0f   /* 车头对准世界+X时为0，对准+Y时为90 */

static float s_wx_prev = 0.0f;
static float s_wy_prev = 0.0f;
static float s_yaw_ref = NAN;
static float s_yaw_world = 0.0f;
static float s_ax_bias = 0.0f;
static float s_bias_sum = 0.0f;
static uint32_t s_bias_cnt = 0;

volatile  float g_imu_ts = 0.0f;
float g_imu_vx = 0.0f;
float g_imu_vy = 0.0f;
float g_imu_ax = 0.0f;
float g_imu_ay = 0.0f;
float g_imu_az = 0.0f;
float g_imu_gx = 0.0f;
float g_imu_gy = 0.0f;
float g_imu_gz = 0.0f;
float g_imu_yaw_raw = 0.0f;
float g_imu_yaw_world = 0.0f;
float g_imu_bias  = 0.0f;   /* 当前使用的零偏 */
float g_imu_a_fwd = 0.0f;   /* 去零偏后的前向加速度 */

static float uwb_slant_to_hdist(uint8_t bs_idx, float d3);
static void  feed_uwb_from_line(const float f[18]);
static void imu_commit_img_frame(const float f[18],
                                 float vx,
                                 float vy);
float   g_uwb_hdist[4] = {0, 0, 0, 0};
uint8_t g_uwb_valid[4] = {0, 0, 0, 0};
float g_uwb_raw[4] = {0.0f, 0.0f, 0.0f, 0.0f};

void imu_csv_process_line(const char *line)
{

    if (!img_opt_is_enabled())
        return;

    char buf[192];
    float f[18];
    int i = 0;
    char *p;

    strncpy(buf, line, sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = '\0';

    p = strtok(buf, ",");
    while (p && i < 18) {
        f[i++] = (float)atof(p);
        p = strtok(NULL, ",");
    }

    if (i < 18)
        return;

    //IMU数据处理
    float ts           = f[0];
    float forward_raw  = f[6];   /* IMU +Y，小车前向 */
    float lateral_raw  = f[5];   /* IMU +X，小车横向 */
    float az_raw       = f[7];
    float yaw_raw      = f[16];

    float yaw0 = YAW0_DEG * (float)M_PI / 180.0f;

    g_imu_ts = ts;
    g_imu_ax = lateral_raw;
    g_imu_ay = forward_raw;
    g_imu_az = az_raw;
    g_imu_gx = f[8];
    g_imu_gy = f[9];
    g_imu_gz = f[10];

    if (!isfinite(s_yaw_ref))
        s_yaw_ref = yaw_raw;

    s_yaw_world = yaw0 +
                  (yaw_raw - s_yaw_ref) * (float)M_PI / 180.0f;

    g_imu_yaw_raw   = yaw_raw;
    g_imu_yaw_world = s_yaw_world * 57.2958f;

    /* 前 BIAS_CAL_SAMPLES 帧只测零偏，不积分 */
    if (s_bias_cnt < BIAS_CAL_SAMPLES) {
        s_bias_sum += forward_raw;
        s_bias_cnt++;
        s_ax_bias = s_bias_sum / (float)s_bias_cnt;

        g_imu_bias  = s_ax_bias;
        g_imu_a_fwd = 0.0f;

        s_last_ts  = ts;
        s_vx       = 0.0f;
        s_vy       = 0.0f;
        s_wx_prev  = 0.0f;
        s_wy_prev  = 0.0f;

        g_imu_vx = 0.0f;
        g_imu_vy = 0.0f;


        //零偏校准部分
        // uint64_t t_us = timestamp_now_us();
        
        // img_opt_update_vel(t_us, 0.0f, 0.0f);
        // feed_uwb_from_line(f);

        imu_commit_img_frame(f, 0.0f, 0.0f);
        return;
    }

    float a_forward = forward_raw - s_ax_bias;
    g_imu_bias  = s_ax_bias;
    g_imu_a_fwd = a_forward;

    float wx = a_forward * cosf(s_yaw_world);
    float wy = a_forward * sinf(s_yaw_world);

    if (s_last_ts > 0.0f) {
        float dt = ts - s_last_ts;
        if (dt <= 0.0f || dt > MAX_DT)
            dt = IMU_DT_SEC;

        s_vx += 0.5f * (wx + s_wx_prev) * dt;
        s_vy += 0.5f * (wy + s_wy_prev) * dt;
    }

    s_wx_prev = wx;
    s_wy_prev = wy;
    s_last_ts = ts;

    g_imu_vx = s_vx;
    g_imu_vy = s_vy;

    imu_commit_img_frame(f, s_vx, s_vy);
    // img_opt_update_vel(t_us, s_vx, s_vy);

}


static float uwb_slant_to_hdist(uint8_t bs_idx,float d3)
{
    const BsEntry *bs = bs_group_get(bs_idx);
    float dz,d2;

    if(!bs || !(d3>0.0f))
        return 0.0f;


    dz = UWB_TAG_Z - bs->z;
    d2 = d3*d3 - dz*dz;

    if(d2<=0.0f)
        return 0.0f;

    return sqrtf(d2);
}

static void feed_uwb_from_line(const float f[18])
{
    /* f1->BS3, f2->BS2, f3->BS1, f4->BS0 */
    static const uint16_t uwb_col_addr[4] = {
        0x0004,   /* f1 = BS3 */
        0x0003,   /* f2 = BS2 */
        0x0002,   /* f3 = BS1 */
        0x0001    /* f4 = BS0 */
    };

    img_opt_set_use_uwb(1);

    for (uint8_t a = 0; a < 4; a++) {
        g_uwb_valid[a] = 0;
        g_uwb_hdist[a] = 0.0f;
    }

    for (uint8_t col = 0; col < 4; col++) {
    uint16_t addr = uwb_col_addr[col];
    float d3 = f[1 + col];

    if (!(d3 > 0.1f) || d3 >= 100.0f)
        continue;

    uint8_t a = 0xFF;
    for (uint8_t i = 0; i < bs_group_get_count(); i++) {
        const BsEntry *bs = bs_group_get(i);
        if (bs && bs->addr == addr) {
            a = i;
            break;
        }
    }

    if (a == 0xFF)
        continue;

    float dxy = uwb_slant_to_hdist(a, d3);
    if (dxy > 0.1f) {
        g_uwb_hdist[a] = dxy;
        g_uwb_valid[a] = 1;
        img_opt_set_uwb(a, dxy, 1u);
    }
}
}

static void imu_commit_img_frame(const float f[18],
                                 float vx,
                                 float vy)
{
    s_img_decim++;

    if (s_img_decim < IMG_DECIM)
        return;

    s_img_decim = 0;

    uint64_t t_us = timestamp_now_us();

    /* 先新开一帧，再把 UWB 写到这一帧 */
    img_opt_update_vel(t_us, f[0], vx, vy);
    feed_uwb_from_line(f);
}



