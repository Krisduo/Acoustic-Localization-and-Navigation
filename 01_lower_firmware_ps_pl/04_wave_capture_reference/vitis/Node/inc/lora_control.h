#ifndef LORA_CONTROL_H
#define LORA_CONTROL_H

#include "xparameters.h"
#include "xstatus.h"
#include "xil_printf.h"
#include "xgpiops.h"
#include "sleep.h"
#include <sys/types.h>
#include <xgpiops.h>
#include <xstatus.h>
#include "xuartps_hw.h"
#include "xuartps.h"
#include <stdint.h>

#define GPIO_DEVICE_ID      XPAR_XGPIOPS_0_BASEADDR

// LoRa 工作模式
typedef enum {
    LORA_MODE_NORMAL = 0,       // 模式0:一般模式
    LORA_MODE_WOR = 1,          // 模式1:WOR 模式
    LORA_MODE_CONFIG = 2,       // 模式2:配置模式
    LORA_MODE_SLEEP = 3         // 模式3:深度休眠
} LoraWorkMode;

// 配置结构体
typedef struct {
    uint16_t address;           // 模块地址
    uint8_t netid;              // 网络 ID
    uint8_t channel;            // 工作信道

    uint8_t uart_baudrate;      // 串口波特率
    uint8_t uart_parity;        // 奇偶校验
    uint8_t air_rate;           // 空中速率

    uint8_t pkt_len;            // 分包长度
    uint8_t rssi_noise;         // 环境 RSSI
    uint8_t tx_power;           // 发射功率

    uint8_t rssi_en;            // 数据 RSSI
    uint8_t fixed_tx;           // 定点send
    uint8_t router;             // 中继
    uint8_t lbt;                // LBT 使能
    uint8_t wor_role;           // WOR 角色
    uint8_t wor_period;         // WOR 周期
} LoraConfig;

// 引脚定义
#define LORA_M0_MIO     16
#define LORA_M1_MIO     17
#define LORA_AUX_MIO    21
#define LORA_RESET_MIO  22

// 指令头部
#define HEAD_Save       0xC0     // 写寄存器(掉电保存)
#define HEAD_Read       0xC1     // 读寄存器
#define HEAD_NotSave    0xC2     // 写寄存器(掉电不保存)

// 寄存器配置起始地址
#define REG_ADDR_H      0x00
#define REG_ADDR_L      0x01
#define REG_NETID       0x02
#define REG_CONFIG      0x03
#define RED_REG1        0X04
#define REG_CHANNEL     0x05

// 串口波特率
#define SPED_Baudrate_1200      (0x00 << 5)
#define SPED_Baudrate_2400      (0x01 << 5)
#define SPED_Baudrate_4800      (0x02 << 5)
#define SPED_Baudrate_9600      (0x03 << 5)
#define SPED_Baudrate_19200     (0x04 << 5)
#define SPED_Baudrate_38400     (0x05 << 5)
#define SPED_Baudrate_57600     (0x06 << 5)
#define SPED_Baudrate_115200    (0x07 << 5)

// 奇偶校验
#define SPED_Parity_8N1         (0x00 << 3)
#define SPED_Parity_8O1         (0x01 << 3)
#define SPED_Parity_8E1         (0x02 << 3)
#define SPED_Parity_8N1_2       (0x03 << 3)

// 空中速率
#define SPED_AirRate_2_4k       0x02
#define SPED_AirRate_4_8k       0x03
#define SPED_AirRate_9_6k       0x04
#define SPED_AirRate_19_2k      0x05
#define SPED_AirRate_38_4k      0x06
#define SPED_AirRate_62_5k      0x07

// 分包长度
#define PKT_Len_240             (0x00 << 6)
#define PKT_Len_128             (0x01 << 6)
#define PKT_Len_64              (0x02 << 6)
#define PKT_Len_32              (0x03 << 6)

// 环境 RSSI
#define RSSI_Noise_Off          (0x00 << 5)
#define RSSI_Noise_On           (0x01 << 5)

// 发射功率
#define OPTION_dBm_22           0x00
#define OPTION_dBm_17           0x01
#define OPTION_dBm_13           0x02
#define OPTION_dBm_10           0x03

// 数据 RSSI
#define RSSI_Data_Off           (0x00 << 7)
#define RSSI_Data_On            (0x01 << 7)

// 定点发送
#define OPTION_FixedSend_off    (0x00 << 6)
#define OPTION_FixedSend_on     (0x01 << 6)

// 中继
#define OPTION_Router_off       (0x00 << 5)
#define OPTION_Router_on        (0x01 << 5)

// LBT 使能
#define OPTION_LBT_off          (0x00 << 4)
#define OPTION_LBT_on           (0x01 << 4)

// WOR 角色
#define WOR_Role_Receiver       (0x00 << 3)
#define WOR_Role_Sender         (0x01 << 3)

// WOR 周期
#define WOR_Period_500ms        0x00
#define WOR_Period_1000ms       0x01
#define WOR_Period_1500ms       0x02
#define WOR_Period_2000ms       0x03
#define WOR_Period_2500ms       0x04
#define WOR_Period_3000ms       0x05
#define WOR_Period_3500ms       0x06
#define WOR_Period_4000ms       0x07

int Lora_init(XGpioPs * xgpio_ps);                                                      // LoRa 初始化
int Lora_SetWorkMode(LoraWorkMode mode, XGpioPs * xgpio_ps);                            // LoRa 工作模式
int Lora_SetConfig(LoraConfig* config , XGpioPs * xgpio_ps,
    XUartPs *uart_ps, uint8_t head_type, uint8_t start_addr, uint8_t length);           // LoRa 参数配置
void WaitForAUXHigh(XGpioPs *xgpio_ps);                                                 // AUX state判断
int Lora_SendData(XUartPs *uart_ps, XGpioPs *xgpio_ps, uint8_t *data, uint16_t len);    // LoRa send

//void gpio_init_second_emio(XGpioPs *xgpio_ps);                                        // 秒脉冲初始化

#endif
