/* 主机测试专用 BSP 边界：不替换被测 img_opt/us_locator/sound_speed/wave_stream
 * 或 exp_irq 的实现。只略过未执行的 LoRa/UART 驱动声明和完整 BRAM 驱动，
 * 避免依赖 ARM BSP；MMIO、IRQ、串口和时钟的行为由 test_exp_ps.c 提供。
 */
#ifndef PS_TEST_HOST_PLATFORM_H
#define PS_TEST_HOST_PLATFORM_H
#include <stdint.h>
#include "xil_types.h"
#include "xil_io.h"
#include "xil_exception.h"
#include "xstatus.h"

#define LORA_CONTROL_H
#define LORA_SEND_H
#define UARTLITE_PL_INTR_H
#define XBRAM_H
/* 当前被测路径只读取 address，绝不将此简化类型传入生产 LoRa 驱动。 */
typedef struct { uint16_t address; } LoraConfig;
extern LoraConfig lora_config;
int lora_send_raw_tof(uint16_t self_addr, uint16_t bs_addr, float tof_ms,
                      uint8_t found_idx, uint8_t valid_mask);
int uart1_enqueue_pri_packet(const uint8_t *data, uint16_t len);
int uart1_enqueue_wave_packet(const uint8_t *data, uint16_t len);
#define XBram_ReadReg(base, offset) Xil_In32((UINTPTR)(base) + (offset))
#endif
