#ifndef IMU_UART_H
#define IMU_UART_H

#include <stdint.h>
#include "xparameters.h"
#include "xuartps.h"
#include "imu.h"

#define IMU_UART1_DEVICE_BASE  XPAR_XUARTPS_1_BASEADDR
#define IMU_UART1_BAUD         115200u

#define IMU_TYPE_QUAT          0x03u
#define IMU_QUAT_PAYLOAD_LEN   21u  /* type(1) + q0..q3(16) + ts_ms(4) */

int  imu_uart1_init(void);
void imu_uart1_send_bytes(const uint8_t *data, uint16_t len);
void imu_uart1_send_raw(const imu_raw_t *raw);
void imu_uart1_send_quat(const float q[4], uint32_t ts_ms);

#endif
