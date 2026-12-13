#include "../inc/imu.h"
#include "../inc/attitude.h"

#include <string.h>
#include <math.h>
#include "xil_exception.h"
#include "xil_printf.h"

#define IMU_DEBUG_PRINT 1   /* 1=打印调试，0=关闭 */

typedef enum {
    IMU_S_HEAD0 = 0,
    IMU_S_HEAD1,
    IMU_S_LEN,
    IMU_S_PAYLOAD,
    IMU_S_CHK
} imu_state_t;

static volatile imu_raw_t s_raw;
static volatile uint8_t   s_ready;

static imu_state_t s_state = IMU_S_HEAD0;
static uint8_t     s_buf[IMU_FRAME_MAX_LEN];
static uint8_t     s_idx;
static uint8_t     s_len;
static uint8_t     s_xor;

static float    s_vx = 0.0f;
static float    s_vy = 0.0f;
static float    s_wax_prev = 0.0f;
static float    s_way_prev = 0.0f;
static uint8_t  s_has_prev = 0;
static uint32_t s_last_ms = 0;
static uint32_t s_dbg_cnt = 0;

void imu_init(void)
{
    s_state = IMU_S_HEAD0;
    s_idx   = 0;
    s_len   = 0;
    s_xor   = 0;
    s_ready = 0;

    s_vx       = 0.0f;
    s_vy       = 0.0f;
    s_wax_prev = 0.0f;
    s_way_prev = 0.0f;
    s_has_prev = 0;
    s_last_ms  = 0;
    s_dbg_cnt  = 0;

    memset((void *)&s_raw, 0, sizeof(s_raw));

    att_init();
}

static void imu_reset(void)
{
    s_state = IMU_S_HEAD0;
    s_idx   = 0;
    s_len   = 0;
    s_xor   = 0;
}

static void imu_parse_payload(void)
{
    imu_raw_t r;

    if (s_buf[0] != IMU_TYPE_RAW)
        return;
    if (s_len != IMU_RAW_PAYLOAD_LEN)
        return;

    /* 帧格式：
     * AA 55 1D 02 [ax4][ay4][az4][gx4][gy4][gz4][ts4] XOR
     */
    memcpy(&r.ax,    &s_buf[1],  4);
    memcpy(&r.ay,    &s_buf[5],  4);
    memcpy(&r.az,    &s_buf[9],  4);
    memcpy(&r.gx,    &s_buf[13], 4);
    memcpy(&r.gy,    &s_buf[17], 4);
    memcpy(&r.gz,    &s_buf[21], 4);
    memcpy(&r.ts_ms, &s_buf[25], 4);

    /* 简单合理性检查 */
    if (r.ax < -100.0f || r.ax > 100.0f ||
        r.ay < -100.0f || r.ay > 100.0f ||
        r.az < -100.0f || r.az > 100.0f ||
        r.gx < -100.0f || r.gx > 100.0f ||
        r.gy < -100.0f || r.gy > 100.0f ||
        r.gz < -100.0f || r.gz > 100.0f)
        return;

    s_raw   = r;
    s_ready = 1;
}

void imu_feed_byte(uint8_t byte)
{
    switch (s_state) {
        case IMU_S_HEAD0:
            if (byte == IMU_HEAD0)
                s_state = IMU_S_HEAD1;
            break;

        case IMU_S_HEAD1:
            if (byte == IMU_HEAD1) {
                s_state = IMU_S_LEN;
            } else {
                s_state = (byte == IMU_HEAD0) ? IMU_S_HEAD1 : IMU_S_HEAD0;
            }
            break;

        case IMU_S_LEN:
            s_len = byte;
            if (s_len < 4 || s_len > IMU_FRAME_MAX_LEN) {
                imu_reset();
                break;
            }
            s_idx = 0;
            s_xor = IMU_HEAD0 ^ IMU_HEAD1 ^ byte;
            s_state = IMU_S_PAYLOAD;
            break;

        case IMU_S_PAYLOAD:
            s_buf[s_idx++] = byte;
            s_xor ^= byte;
            if (s_idx >= s_len)
                s_state = IMU_S_CHK;
            break;

        case IMU_S_CHK:
            if (byte == s_xor)
                imu_parse_payload();
            imu_reset();
            break;

        default:
            imu_reset();
            break;
    }
}

/* 取原始 IMU 数据，不清 s_ready，imu_get_vel 还能再用 */
bool imu_get_raw(imu_raw_t *out)
{
    if (!out || !s_ready)
        return false;

    Xil_ExceptionDisable();
    out->ax    = s_raw.ax;
    out->ay    = s_raw.ay;
    out->az    = s_raw.az;
    out->gx    = s_raw.gx;
    out->gy    = s_raw.gy;
    out->gz    = s_raw.gz;
    out->ts_ms = s_raw.ts_ms;
    Xil_ExceptionEnable();

    return true;
}

/* 四元数姿态 + 重力补偿 + 梯形积分 -> vx/vy */
bool imu_get_vel(imu_vel_t *out)
{
    imu_raw_t r;
    float dt, wx, wy, wz, axw, ayw;

    if (!out || !s_ready)
        return false;

    Xil_ExceptionDisable();
    r = s_raw;
    s_ready = 0;
    Xil_ExceptionEnable();

    dt = (float)(r.ts_ms - s_last_ms) / 1000.0f;
    s_last_ms = r.ts_ms;
    if (dt <= 0.0f || dt > 0.1f)
        dt = 0.02f;

    /* 陀螺仪必须是 rad/s；如果是 deg/s，先乘 0.0174532925f */
    att_update(dt, r.gx, r.gy, r.gz, r.ax, r.ay, r.az);

    /* 车体系加速度 -> 世界系 */
    att_rotate_body_to_world(r.ax, r.ay, r.az, &wx, &wy, &wz);

    /* 减重力；Z轴向上约定，方向不对就改成 +9.81f 或调整轴 */
    wz -= 9.81f;

    /* 梯形积分 */
    if (s_has_prev) {
        s_vx += 0.5f * (wx + s_wax_prev) * dt;
        s_vy += 0.5f * (wy + s_way_prev) * dt;
    }
    s_wax_prev = wx;
    s_way_prev = wy;
    s_has_prev = 1;

    out->vx    = s_vx;
    out->vy    = s_vy;
    out->ts_ms = r.ts_ms;

#if IMU_DEBUG_PRINT
    if ((s_dbg_cnt++ % 10) == 0) {
        xil_printf("[IMU] ts=%lu ax=%.3f ay=%.3f az=%.3f "
                   "gx=%.3f gy=%.3f gz=%.3f vx=%.3f vy=%.3f\r\n",
                   (unsigned long)r.ts_ms,
                   r.ax, r.ay, r.az,
                   r.gx, r.gy, r.gz,
                   s_vx, s_vy);
    }
#endif

    return true;
}