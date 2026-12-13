#ifndef GPIO_EMIO_H
#define GPIO_EMIO_H

#include "xgpiops.h"
#include "xparameters.h"
#include "xstatus.h"

#define GPIO_DEVICE_ID      XPAR_XGPIOPS_0_BASEADDR
#define uwb_start_signal     54

int gpio_emio_init(XGpioPs *xgpio_ps);

#endif