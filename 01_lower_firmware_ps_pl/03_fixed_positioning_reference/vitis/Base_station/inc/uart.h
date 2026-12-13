#ifndef UART_H
#define UART_H

#include "xparameters.h"
#include "xparameters_ps.h"
#include "xuartps.h"
#include "xil_printf.h"
#include "xscugic.h"
#include "stdio.h"
#include <xil_types.h>

#define UART0_DEVICE_ID  XPAR_XUARTPS_0_BASEADDR        //UART0设备ID
#define UART1_DEVICE_ID  XPAR_XUARTPS_1_BASEADDR        //UART1设备ID
#define UART0_INT_IRQ_ID XPAR_XUARTPS_0_INTR            //UART0中断ID
#define UART1_INT_IRQ_ID XPAR_XUARTPS_1_INTR            //UART1中断ID
#define INTC_DEVICE_ID   XPAR_SCUGIC_SINGLE_DEVICE_ID   //GIC中断ID
 
int uart0_init(XUartPs* uart0_ps);                      //UART0初始化
int uart0_intr_init(XScuGic *intc, XUartPs *uart0_ps);  //UART0中断初始化
void uart0_intr_handler(void *call_back_ref);           //UART0中断处理
int gic_init(XScuGic *intc);


#endif