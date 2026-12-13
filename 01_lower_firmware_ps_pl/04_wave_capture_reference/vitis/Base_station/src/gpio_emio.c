#include "../inc/gpio_emio.h"
#include <xstatus.h>

int gpio_emio_init(XGpioPs *xgpio_ps)
{
    int status;
    XGpioPs_Config *cfg = XGpioPs_LookupConfig(GPIO_DEVICE_ID);
    status = XGpioPs_CfgInitialize(xgpio_ps, cfg, cfg->BaseAddr);
    if (status != XST_SUCCESS)
    {
        return XST_FAILURE;
    }
    
    //uwb发送控制信号
    XGpioPs_SetDirectionPin(xgpio_ps, sonic_start_signal, 1);
    XGpioPs_SetOutputEnablePin(xgpio_ps, sonic_start_signal, 1);
    XGpioPs_WritePin(xgpio_ps, sonic_start_signal, 0);

    return XST_SUCCESS;
}