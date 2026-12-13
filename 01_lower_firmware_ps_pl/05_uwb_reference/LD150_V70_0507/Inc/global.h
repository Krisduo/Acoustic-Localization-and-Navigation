#ifndef GLOBAL_H
#define GLOBAL_H

#include "stm32f1xx_hal.h"

extern volatile uint8_t uwb_flag;//system on
extern uint8_t tag_count;
extern uint8_t max_anchor_num;
extern volatile uint8_t sonic_flag;
extern volatile uint8_t sonic_anchor_id;

typedef struct
{
  float gyro_x, gyro_y, gyro_z;
  float accel_x, accel_y, accel_z;
  float mag_x, mag_y, mag_z;
}ImuData_t;//没有用到的惯导变量，用于保持串口输出结构

typedef struct
{
  float quat_w, quat_x, quat_y, quat_z;
  float roll, pitch, yaw;
}Attitude_t;//没有用到的惯导变量，用于保持串口输出结构


#endif