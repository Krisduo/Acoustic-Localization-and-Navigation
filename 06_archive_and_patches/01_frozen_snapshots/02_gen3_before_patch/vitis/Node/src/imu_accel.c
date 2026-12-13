#include "../inc/imu_accel.h"
#include <string.h>
#include "xil_exception.h"

typedef enum {
    S_HEAD0 = 0,
    S_HEAD1,
    S_LEN,
    S_PAYLOAD,
    S_CHK
} accel_state_t;

static volatile imu_accel_t s_accel;
static volatile uint8_t     s_ready;

static accel_state_t s_state = S_HEAD0;
static uint8_t       s_buf[64];
static uint8_t       s_idx;
static uint8_t       s_len;
static uint8_t       s_xor;

void imu_accel_init(void)
{
    s_state = S_HEAD0;
    s_idx   = 0;
    s_len   = 0;
    s_xor   = 0;
    s_ready = 0;
    memset((void *)&s_accel, 0, sizeof(s_accel));
}

static void accel_reset(void)
{
    s_state = S_HEAD0;
    s_idx   = 0;
    s_len   = 0;
    s_xor   = 0;
}

static void accel_parse(void)
{
    imu_accel_t a;

    if (s_buf[0] != IMU_ACCEL_TYPE)
        return;
    if (s_len != IMU_ACCEL_PAYLOAD_LEN)
        return;

    memcpy(&a.ax,    &s_buf[1],  4);
    memcpy(&a.ay,    &s_buf[5],  4);
    memcpy(&a.az,    &s_buf[9],  4);
    memcpy(&a.ts_ms, &s_buf[13], 4);

    if (a.ax < -100.0f || a.ax > 100.0f ||
        a.ay < -100.0f || a.ay > 100.0f ||
        a.az < -100.0f || a.az > 100.0f)
        return;

    s_accel = a;
    s_ready = 1;
}

void imu_accel_feed_byte(uint8_t byte)
{
    switch (s_state) {
        case S_HEAD0:
            if (byte == IMU_ACCEL_HEAD0)
                s_state = S_HEAD1;
            break;

        case S_HEAD1:
            if (byte == IMU_ACCEL_HEAD1) {
                s_state = S_LEN;
            } else {
                s_state = (byte == IMU_ACCEL_HEAD0) ? S_HEAD1 : S_HEAD0;
            }
            break;

        case S_LEN:
            s_len = byte;
            if (s_len < 4 || s_len > 64) {
                accel_reset();
                break;
            }
            s_idx = 0;
            s_xor = IMU_ACCEL_HEAD0 ^ IMU_ACCEL_HEAD1 ^ byte;
            s_state = S_PAYLOAD;
            break;

        case S_PAYLOAD:
            s_buf[s_idx++] = byte;
            s_xor ^= byte;
            if (s_idx >= s_len)
                s_state = S_CHK;
            break;

        case S_CHK:
            if (byte == s_xor)
                accel_parse();
            accel_reset();
            break;

        default:
            accel_reset();
            break;
    }
}

bool imu_accel_get(imu_accel_t *out)
{
    if (!out || !s_ready)
        return false;

    Xil_ExceptionDisable();
    out->ax    = s_accel.ax;
    out->ay    = s_accel.ay;
    out->az    = s_accel.az;
    out->ts_ms = s_accel.ts_ms;
    s_ready    = 0;
    Xil_ExceptionEnable();

    return true;
}