#include "../inc/lora_control.h"

int Lora_init(XGpioPs * xgpio_ps)
{
    int Status;
    XGpioPs_Config* GpioConfigPtr;
    GpioConfigPtr = XGpioPs_LookupConfig(GPIO_DEVICE_ID);
    if(GpioConfigPtr == NULL)
    {
        // 打印：配置获取失败
        xil_printf("XGpioPs_LookupConfig Error\r\n");
		return XST_FAILURE;
    }
    Status = XGpioPs_CfgInitialize(xgpio_ps, GpioConfigPtr, GpioConfigPtr->BaseAddr);
    if(Status != XST_SUCCESS)
    {
        // 打印：错误状态
        xil_printf("XGpioPs_CfgInitialize Error\r\n");
		return XST_FAILURE;
    }

    // 设置 GPIO 方向:1 为输出,0 为输入。
    XGpioPs_SetDirectionPin(xgpio_ps, LORA_M0_MIO, 1);
    XGpioPs_SetDirectionPin(xgpio_ps, LORA_M1_MIO, 1);
    XGpioPs_SetDirectionPin(xgpio_ps, LORA_AUX_MIO, 0);
    //XGpioPs_SetDirectionPin(xgpio_ps, LORA_RESET_MIO, 1);

    // 使能输出引脚。
    XGpioPs_SetOutputEnablePin(xgpio_ps, LORA_M0_MIO, 1);
    XGpioPs_SetOutputEnablePin(xgpio_ps, LORA_M1_MIO, 1);
    XGpioPs_SetOutputEnablePin(xgpio_ps, LORA_AUX_MIO, 0);
    //XGpioPs_SetOutputEnablePin(xgpio_ps, LORA_RESET_MIO, 1);

    //WaitForAUXHigh(xgpio_ps);
    //XGpioPs_WritePin(xgpio_ps, LORA_RESET_MIO, 1);
    XGpioPs_WritePin(xgpio_ps, LORA_M0_MIO, 0);
    XGpioPs_WritePin(xgpio_ps, LORA_M1_MIO, 0);
    WaitForAUXHigh(xgpio_ps);
    sleep(1);
    // 打印：LoRa 初始化成功
    xil_printf("Lora initial suessful\r\n");
    return XST_SUCCESS;
}

int Lora_SetWorkMode(LoraWorkMode mode, XGpioPs * xgpio_ps)
{
    u8 m0_state = 0, m1_state = 0;

    switch(mode)
    {
        case LORA_MODE_NORMAL:  // M1=0, M0=0
            m0_state = 0;
            m1_state = 0;
            break;
        case LORA_MODE_WOR:     // M1=0, M0=1
            m0_state = 1;
            m1_state = 0;
            break;
        case LORA_MODE_CONFIG:  // M1=1, M0=0
            m0_state = 0;
            m1_state = 1;
            break;
        case LORA_MODE_SLEEP:   // M1=1, M0=1
            m0_state = 1;
            m1_state = 1;
            break;
        default:
            return XST_FAILURE;
    }

    WaitForAUXHigh(xgpio_ps);

    // 设置模式引脚。
    XGpioPs_WritePin(xgpio_ps, LORA_M0_MIO, m0_state);
    XGpioPs_WritePin(xgpio_ps, LORA_M1_MIO, m1_state);

    WaitForAUXHigh(xgpio_ps);
    sleep(1);
    // 打印：LoRa 工作模式
    xil_printf("LoRa Work Mode -> %d\r\n", mode);

    return XST_SUCCESS;
}

int Lora_SetConfig(LoraConfig* config , XGpioPs * xgpio_ps, XUartPs *uart_ps, uint8_t head_type, uint8_t start_addr, uint8_t length)
{
    u8 cmd[20] = {0};
    int i = 0;

    cmd[i++] = head_type;    // 写指令
    cmd[i++] = start_addr;   // 起始地址
    cmd[i++] = length;       // 数据长度

    // 地址高字节 + 地址低字节
    cmd[i++] = (config->address >> 8) & 0xFF;
    cmd[i++] = config->address & 0xFF;

    // 网络 ID
    cmd[i++] = config->netid;

    // 配置寄存器
    cmd[i++] =  config->uart_baudrate | config->uart_parity | config->air_rate;

    // 选项寄存器
    cmd[i++] = config->pkt_len | config->rssi_noise | config->tx_power;

    // 信道
    cmd[i++] = config->channel;

    // 传输方式
    cmd[i++] = config->rssi_en | config->fixed_tx | config->router | config->lbt | config->wor_role | config->wor_period;

    // 打印配置指令
    for(int j = 0; j < length+3; j++)
    {
        // 打印：按十六进制输出字节
        xil_printf("%02X ", cmd[j]);
    }
    // 打印：换行
    xil_printf("\r\n");

    // 进入配置模式
    Lora_SetWorkMode(LORA_MODE_CONFIG,xgpio_ps);

    // 一次性发送所有配置
    int bytes_sent = XUartPs_Send(uart_ps, cmd, length+3);
    // 打印：串口已发送字节数
    xil_printf("send_num:%d\r\n",bytes_sent);

    WaitForAUXHigh(xgpio_ps);
    usleep(50000);

    return XST_SUCCESS;
}

void WaitForAUXHigh(XGpioPs *xgpio_ps)
{
    uint32_t timeout = 100000;  // 约 100ms
    while(XGpioPs_ReadPin(xgpio_ps, LORA_AUX_MIO) == 0 && --timeout);//
    //if (timeout == 0) xil_printf("[WARN] AUX timeout\r\n");
    usleep(5000);
}

int Lora_SendData(XUartPs *uart_ps, XGpioPs *xgpio_ps, uint8_t *data, uint16_t len)
{
    if (data == NULL || len == 0)
    {
        return XST_FAILURE;
    }

    WaitForAUXHigh(xgpio_ps);

    // 串口发送数据。
    uint32_t bytes_sent = XUartPs_Send(uart_ps, data, len);
    // 打印：LoRa 已发送字节数
    xil_printf("LoRa Send %d bytes\r\n", bytes_sent);

    //WaitForAUXHigh(xgpio_ps);
    //usleep(50000);

    return bytes_sent;
}
