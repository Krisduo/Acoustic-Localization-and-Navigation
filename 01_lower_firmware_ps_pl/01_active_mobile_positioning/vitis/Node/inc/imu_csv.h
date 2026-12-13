#ifndef IMU_CSV_H
#define IMU_CSV_H
#include <stdint.h>
void imu_csv_process_line(const char *line);

extern volatile float g_imu_ts;
extern float g_imu_vx;
extern float g_imu_vy;
extern float g_imu_ax;
extern float g_imu_ay;
extern float g_imu_az;
extern float g_imu_gx;
extern float g_imu_gy;
extern float g_imu_gz;
extern float g_imu_yaw_raw;    /* IMU 原始 yaw，度，f[16] */
extern float g_imu_yaw_world;  /* 换算后的世界系 yaw，度 */
extern float g_imu_bias;
extern float g_imu_a_fwd;
extern float   g_uwb_hdist[4];
extern uint8_t g_uwb_valid[4];
extern float g_uwb_raw[4];   /* 底板串口原始 UWB 斜距 f[1]~f[4] */

#endif
