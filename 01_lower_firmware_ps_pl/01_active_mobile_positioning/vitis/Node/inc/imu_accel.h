#ifndef IMU_ACCEL_H
#define IMU_ACCEL_H

#include <stdint.h>
#include <stdbool.h>

#define IMU_ACCEL_HEAD0        0xAA
#define IMU_ACCEL_HEAD1        0x55
#define IMU_ACCEL_TYPE         0x02
#define IMU_ACCEL_PAYLOAD_LEN  16u   /* ax4 + ay4 + az4 + ts_ms4 */

typedef struct {
    float    ax;      /* 世界系 X 加速度，m/s^2 */
    float    ay;      /* 世界系 Y 加速度，m/s^2 */
    float    az;      /* 世界系 Z 加速度，m/s^2 */
    uint32_t ts_ms;   /* 毫秒时间戳 */
} imu_accel_t;

void imu_accel_init(void);
void imu_accel_feed_byte(uint8_t byte);
bool imu_accel_get(imu_accel_t *out);

#endif