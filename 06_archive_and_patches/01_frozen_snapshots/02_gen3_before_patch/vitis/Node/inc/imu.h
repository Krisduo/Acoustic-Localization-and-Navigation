#ifndef IMU_H
#define IMU_H

#include <stdint.h>
#include <stdbool.h>

#define IMU_HEAD0           0xAA
#define IMU_HEAD1           0x55
#define IMU_TYPE_RAW        0x02
#define IMU_RAW_PAYLOAD_LEN 29u   /* type(1) + ax/ay/az/gx/gy/gz/ts(28) */
#define IMU_FRAME_MAX_LEN   64u

typedef struct {
    float    ax, ay, az;   /* body-frame acceleration, m/s^2 */
    float    gx, gy, gz;   /* body-frame gyro, rad/s */
    uint32_t ts_ms;        /* timestamp, ms */
} imu_raw_t;

typedef struct {
    float    vx;           /* world-frame velocity, m/s */
    float    vy;           /* world-frame velocity, m/s */
    uint32_t ts_ms;
} imu_vel_t;

void imu_init(void);
void imu_feed_byte(uint8_t byte);
bool imu_get_raw(imu_raw_t *out);
bool imu_get_vel(imu_vel_t *out);

#endif