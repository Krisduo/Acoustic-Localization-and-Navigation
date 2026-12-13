#include "../inc/imu_uart.h"
#include <string.h>
#include "xil_printf.h"
#include "xstatus.h"
#include "xuartps_hw.h"

static XUartPs s_uart1;

int imu_uart1_init(void)
{
    XUartPs_Config *cfg;

    cfg = XUartPs_LookupConfig(IMU_UART1_DEVICE_BASE);
    if (cfg == NULL) {
        xil_printf("IMU UART1 config lookup failed\r\n");
        return XST_FAILURE;
    }

    if (XUartPs_CfgInitialize(&s_uart1, cfg, cfg->BaseAddress) != XST_SUCCESS) {
        xil_printf("IMU UART1 init failed\r\n");
        return XST_FAILURE;
    }

    XUartPs_SetOperMode(&s_uart1, XUARTPS_OPER_MODE_NORMAL);
    XUartPs_SetBaudRate(&s_uart1, IMU_UART1_BAUD);
    XUartPs_SetFifoThreshold(&s_uart1, 1);
    XUartPs_SetRecvTimeout(&s_uart1, 4);
    XUartPs_WriteReg(s_uart1.Config.BaseAddress,
                     XUARTPS_IDR_OFFSET, 0xFFFFFFFFu);

    xil_printf("IMU UART1 ready (MIO48/49), baud=%lu\r\n",
               (unsigned long)IMU_UART1_BAUD);
    return XST_SUCCESS;
}

void imu_uart1_send_bytes(const uint8_t *data, uint16_t len)
{
    uint16_t i;

    if (data == NULL || len == 0)
        return;

    for (i = 0; i < len; i++) {
        while (XUartPs_IsTransmitFull(s_uart1.Config.BaseAddress)) {
            /* wait for TX FIFO space */
        }
        XUartPs_SendByte(s_uart1.Config.BaseAddress, data[i]);
    }
}

void imu_uart1_send_raw(const imu_raw_t *raw)
{
    uint8_t f[2u + 1u + IMU_RAW_PAYLOAD_LEN + 1u];
    uint8_t len = IMU_RAW_PAYLOAD_LEN;
    uint8_t xorv;
    uint8_t i;

    f[0] = IMU_HEAD0;
    f[1] = IMU_HEAD1;
    f[2] = len;
    f[3] = IMU_TYPE_RAW;
    memcpy(&f[4], raw, sizeof(*raw));

    xorv = f[0] ^ f[1] ^ f[2];
    for (i = 0; i < len; i++)
        xorv ^= f[3 + i];
    f[3 + len] = xorv;

    imu_uart1_send_bytes(f, sizeof(f));
}

void imu_uart1_send_quat(const float q[4], uint32_t ts_ms)
{
    uint8_t f[2u + 1u + IMU_QUAT_PAYLOAD_LEN + 1u];
    uint8_t len = IMU_QUAT_PAYLOAD_LEN;
    uint8_t xorv;
    uint8_t i;

    f[0] = IMU_HEAD0;
    f[1] = IMU_HEAD1;
    f[2] = len;
    f[3] = IMU_TYPE_QUAT;
    memcpy(&f[4], q, 4u * sizeof(float));
    memcpy(&f[20], &ts_ms, sizeof(ts_ms));

    xorv = f[0] ^ f[1] ^ f[2];
    for (i = 0; i < len; i++)
        xorv ^= f[3 + i];
    f[3 + len] = xorv;

    imu_uart1_send_bytes(f, sizeof(f));
}