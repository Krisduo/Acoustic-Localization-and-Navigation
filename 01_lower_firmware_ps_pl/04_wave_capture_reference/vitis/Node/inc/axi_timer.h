#ifndef AXI_TIMER_H
#define AXI_TIMER_H

#include "xparameters.h"
#include "xtmrctr.h"
#include "xscugic.h"
#include "xgpiops.h"
#include <stdio.h>

#define AXI_TIMER_DEVICE_ID     XPAR_AXI_TIMER_0_BASEADDR   // AXI Timer 设备基地址
#define AXI_TIMER_IRPT_INTR     XPS_FPGA3_INT_ID             // AXI Timer 中断号

#define AXI_TIMER_CHANNEL_1     0
#define AXI_TIMER_PERIOD_US     100

/* Monotonic 100 us ticks, independent of network time corrections. */
extern volatile uint32_t g_uptime_100us;

// RTC 时间结构体
typedef struct {
    uint32_t year;
    uint32_t month;
    uint32_t day;
    uint32_t hour;
    uint32_t minute;
    uint32_t second;
    uint32_t ms;
    uint32_t us;
} utc_time_t;

void xTmrCtr_Int_Handler(void *CallBackRef, u8 TmrCtrNumber);
int xTmrCtr_Init(XTmrCtr *xTmrCtr_Ptr);
int timer_intr_Init(XScuGic *ScuGic_Ptr,XTmrCtr *xTmrCtr_Ptr);

void apply_unix_us(uint64_t unix_us);
//void on_lora_time_sync(const uint8_t *载荷, uint8_t plen);
void rtc_print();

uint64_t utc_to_unix_us(const utc_time_t* utc);
void pluse_s_control(XGpioPs * xgpio_ps);
void update_time_and_compensate();

#endif
