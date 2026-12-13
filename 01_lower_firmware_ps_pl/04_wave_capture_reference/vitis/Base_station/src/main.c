#include "stdio.h"
#include "../inc/axi_timer.h"
#include "../inc/rtc_compensation.h"
#include "../inc/uart.h"
#include "../inc/lora_control.h"
#include "../inc/protocol.h"
#include "../inc/lora_send.h"
#include "../inc/lora_msg.h"
#include "../inc/join_fsm.h"
#include "../inc/slot_ctrl.h"
#include "../inc/gpio_emio.h"
#include "../inc/sound_measure.h"
#include "../inc/uartlite_pl_intr.h"
#include "../inc/distance_calculator.h"
#include "../inc/bram.h"


//全局外设实例
XGpioPs xgpio_ps;       //gpio
XScuGic intc;           //gic
XUartPs uart0_ps;       //uart
XTmrCtr Timer;          //定时器
ConfigParams params;    //超声参数

//lora参数配置,部署时修改 address 字段
LoraConfig lora_config = {
    .address        = 0x0004,
    .netid          = 0x00,
    .channel        = 0x17,

    .uart_baudrate = SPED_Baudrate_115200,
    .uart_parity   = SPED_Parity_8N1,
    .air_rate      = SPED_AirRate_62_5k,

    .pkt_len       = PKT_Len_240,
    .rssi_noise    = RSSI_Noise_Off,
    .tx_power      = OPTION_dBm_22,

    .rssi_en       = RSSI_Data_Off,
    .fixed_tx      = OPTION_FixedSend_on,
    .router        = OPTION_Router_off,
    .lbt           = OPTION_LBT_off,
    .wor_role      = WOR_Role_Receiver,
    .wor_period    = WOR_Period_2000ms
};

//外部变量
extern volatile unsigned char flag_rece;
extern unsigned char  uart0_receive[];
extern int            uart0_totalnum;
extern volatile uint8_t  flag_print;

double time;

//
static void lora_config_test();
static uint32_t get_now_ms(void);


int main()
{
    //GIC初始化
    gic_init(&intc);
    //uart初始化
    uart0_init(&uart0_ps);
    uart0_intr_init(&intc,&uart0_ps);

    //LORA 初始化
    Lora_init(&xgpio_ps);
    // lora_config_test();
    Lora_SetWorkMode(LORA_MODE_NORMAL,&xgpio_ps);

    //EMIO初始化
    gpio_emio_init(&xgpio_ps);
    
    //pl串口初始化
    // pl_uart_init(&intc);

    //超声测距参数初始化
    init_default_params(&params);

    //bram中断初始化
    bram_intr_init(&intc);

    //定时器初始化
    xTmrCtr_Init(&Timer);
    timer_intr_Init(&intc, &Timer);
    apply_unix_us(1766043855734802);
    // 打印：RTC 初始时间标签
    xil_printf("RTC Initial Time: ");
    rtc_print();

    //应用层模块初始化
    slot_ctrl_bs_init();
    sound_measure_init();
    lora_msg_init();
    join_fsm_init();

    // 打印：启动信息分隔线
    xil_printf("\r\n========================================\r\n");
    // 打印：基站启动和本机地址
    xil_printf("bs start addr=0x%04X\r\n", lora_config.address);
    // 打印：启动信息分隔线
    xil_printf("========================================\r\n");

    //发起入网
    join_fsm_start(00000005, get_now_ms());

    //start定时器
    XTmrCtr_Start(&Timer,0); //start定时器   
    
    while(1)
    {

        //超声测距
        bram_read_process(&params);
        
        // lora数据接收
        if (flag_rece == 1) 
        {
            int total = uart0_totalnum;
            for (int i = 0; i < total; i++) 
            {
                lora_msg_feed_byte(uart0_receive[i]);
            }
            flag_rece      = 0;
            uart0_totalnum = 0;
        }
        //入网状态机超时处理
        join_fsm_tick(get_now_ms());
        
        
        


        //周期性打印 RTC 时间
        // if(flag_print == 1)
        // {
        //     flag_print = 0;
        //     rtc_print();  
        //     xil_printf("[状态] addr=0x%04X  入网: %s", lora_config.address, join_fsm_is_joined() ? "JOINED" : "等待入网");
 
        // }
    }
}


static void lora_config_test()
{
    Lora_SetConfig(&lora_config, &xgpio_ps, &uart0_ps, HEAD_Save , REG_ADDR_H , 7);
    while (flag_rece == 0);
    // 打印：LoRa 配置回读数据标签
    xil_printf("Lora Config Receive: ");
    for (int i = 0; i < uart0_totalnum; i++)
    {
        // 打印：按十六进制输出字节
        xil_printf("%02X ", uart0_receive[i]);
    }
    // 打印：换行
    xil_printf("\r\n");
    flag_rece = 0;
    uart0_totalnum = 0;
}

//
static uint32_t get_now_ms(void)
{
    extern utc_time_t g_utc;
    return (uint32_t)(g_utc.second * 1000u + g_utc.ms);
}
