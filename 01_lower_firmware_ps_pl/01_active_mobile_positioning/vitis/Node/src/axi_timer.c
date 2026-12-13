#include "../inc/axi_timer.h"
#include "../inc/rtc_compensation.h"
#include "../inc/protocol.h"
#include "../inc/slot_ctrl.h"
#include "xil_exception.h"
#include "../inc/exp_irq.h"

utc_time_t g_utc;
CrystalCompensation g_comp;

//10us中断处理
volatile uint8_t flag_print = 0;

volatile uint64_t g_monotonic_us = 0;

u32 xTmr_US_To_RegValue(u32 US)
{
	u32 Value;

	Value = 50*US;

	return 0xFFFFFFFF - Value;
}

void xTmrCtr_Int_Handler(void *CallBackRef, u8 TmrCtrNumber)
{
    update_time_and_compensate();

    g_monotonic_us += AXI_TIMER_PERIOD_US;

    // static uint16_t s_tick_cnt = 0;
    // if (++s_tick_cnt >= UWB_SLOT_DURATION_MS * 1000 /100 ) 
    // {
    //     s_tick_cnt    = 0;
    //     slot_ctrl_tick();
    // }

}


int xTmrCtr_Init(XTmrCtr *xTmrCtr_Ptr)
{
	int Status;

	//初始化AXI_TIMER 0
	Status = XTmrCtr_Initialize(xTmrCtr_Ptr, AXI_TIMER_DEVICE_ID);
	if(Status != XST_SUCCESS)
	{
		return XST_FAILURE;
	}

	//设置中断回调函数
	XTmrCtr_SetHandler(xTmrCtr_Ptr,xTmrCtr_Int_Handler,xTmrCtr_Ptr);

	//定时器1中断计数
	XTmrCtr_SetResetValue(xTmrCtr_Ptr,AXI_TIMER_CHANNEL_1,xTmr_US_To_RegValue(AXI_TIMER_PERIOD_US));
	
	//定时器中断打开
	XTmrCtr_SetOptions(xTmrCtr_Ptr, AXI_TIMER_CHANNEL_1, XTC_INT_MODE_OPTION | XTC_AUTO_RELOAD_OPTION);


	return XST_SUCCESS;
}

//通用中断初始化
int timer_intr_Init(XScuGic *ScuGic_Ptr,XTmrCtr *xTmrCtr_Ptr)
{
    XScuGic_SetPriorityTriggerType(ScuGic_Ptr, AXI_TIMER_IRPT_INTR, 0x80, 0x03);
	//设置定时器中断
	XScuGic_Connect(ScuGic_Ptr, AXI_TIMER_IRPT_INTR,(Xil_ExceptionHandler)XTmrCtr_InterruptHandler, (void *)xTmrCtr_Ptr);
	//使能 GIC中的定时器中断
	XScuGic_Enable(ScuGic_Ptr, AXI_TIMER_IRPT_INTR);
    
	return XST_SUCCESS;

}

//月份天数判断
uint32_t get_days_in_month(uint32_t year, uint32_t month)
{
    static const uint32_t days_per_month[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    
    if (month == 2) 
    {
        // 闰年判断
        if ((year % 4 == 0 && year % 100 != 0) || (year % 400 == 0)) 
        {
            return 29;
        }
        return 28;
    }
    
    if (month >= 1 && month <= 12) 
    {
        return days_per_month[month - 1];
    }
    return 31; 
}

//UNIX us -> UTC 
void apply_unix_us(uint64_t unix_us)
{
    uint32_t unix_sec = unix_us / 1000000;
    uint32_t us = unix_us % 1000000;
    uint32_t ms = us / 1000;  // 计算毫秒部分
    us = us % 1000;           // 保留微秒部分

    uint32_t t = unix_sec;
    //时间(秒 -> 分 -> 时)
    uint32_t sec  = t % 60; t /= 60;
    uint32_t min  = t % 60; t /= 60;
    uint32_t hour = t % 24; t /= 24;

    //天数 年/月/日
    uint32_t days = t + 719468; 
    uint32_t era = days / 146097;
    uint32_t doe = days - era * 146097;
    uint32_t yoe = (doe - doe/1460 + doe/36524 - doe/146096) / 365;
    uint32_t y = yoe + era * 400;
    uint32_t doy = doe - (365 * yoe + yoe/4 - yoe/100);
    uint32_t mp = (5 * doy + 2) / 153;
    uint32_t d = doy - (153 * mp + 2) / 5 + 1;
    uint32_t m = mp + (mp < 10 ? 3 : -9);

    y += (m <= 2);

    // 写入 RTC
    g_utc.year   = y;
    g_utc.month  = m;
    g_utc.day    = d;
    g_utc.hour   = hour;
    g_utc.minute = min;
    g_utc.second = sec;
    g_utc.ms     = ms;
    g_utc.us     = us;
}

// 打印 RTC
void rtc_print()
{
    // 打印：RTC 当前时间
    xil_printf("%04u-%02u-%02u %02u:%02u:%02u.%03u%03u\r\n",
           g_utc.year, g_utc.month, g_utc.day,
           g_utc.hour, g_utc.minute, g_utc.second,
           g_utc.ms, g_utc.us);
}

//UTC->UNIX时间戳
uint64_t utc_to_unix_us(const utc_time_t* utc) 
{
    uint64_t unix_us = 0;
    
    // 
    for (uint32_t y = 1970; y < utc->year; y++) {
        unix_us += ((y % 4 == 0 && y % 100 != 0) || (y % 400 == 0)) ? 366 : 365;
    }
    unix_us *= 24 * 3600 * 1000000ULL;
    
    // 计算当年天数
    for (uint32_t m = 1; m < utc->month; m++) 
    {
        unix_us += get_days_in_month(utc->year, m) * 24 * 3600 * 1000000ULL;
    }
    
    // 添加当月天数和时间
    unix_us += (utc->day - 1) * 24 * 3600 * 1000000ULL;
    unix_us += utc->hour * 3600 * 1000000ULL;
    unix_us += utc->minute * 60 * 1000000ULL;
    unix_us += utc->second * 1000000ULL;
    unix_us += utc->ms * 1000ULL;
    unix_us += utc->us;
    
    return unix_us;
}

//时间计数和补偿函数
void update_time_and_compensate()
{
    // 微秒计数(应用补偿)
    //uint32_t compensated_us = rtc_compensation_apply(&g_comp, 100);
    //g_utc.us += compensated_us;
    g_utc.us += 100;

    if (g_utc.us >= 1000) 
    {
        g_utc.us -= 1000;
        // 毫秒计数
        if (++g_utc.ms >= 1000) 
        {
            g_utc.ms = 0;
            // 秒计数
            if (++g_utc.second >= 60) 
            {
                g_utc.second = 0;
                // 分钟计数
                if (++g_utc.minute >= 60) 
                {
                    g_utc.minute = 0;
                    // 小时计数
                    if (++g_utc.hour >= 24)
                     {
                        g_utc.hour = 0;
                        g_utc.day++;
                        // 日期处理
                        uint32_t days_in_month = get_days_in_month(g_utc.year, g_utc.month);
                        if (g_utc.day > days_in_month) 
                        {
                            g_utc.day = 1;
                            if (++g_utc.month > 12) 
                            {
                                g_utc.month = 1;
                                g_utc.year++;
                            }
                        }
                    }
                }
                //flag_print = 1;
            }
            
            //rtc_print();
        }
        if ((g_utc.ms % UWB_SLOT_DURATION_MS) == 0) 
        {
        slot_ctrl_tick();
        }        
    }
}
uint64_t timestamp_now_us(void)
{
    uint32_t irq = exp_irq_save();
    uint64_t t = g_monotonic_us;
    exp_irq_restore(irq);
    return t;
}
