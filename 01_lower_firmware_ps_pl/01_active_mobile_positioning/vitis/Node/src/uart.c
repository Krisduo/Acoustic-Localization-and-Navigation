#include "../inc/uart.h"

unsigned char uart0_receive[500] = {0};     // 串口接收数据
int uart0_totalnum = 0;                     // 串口接收数据总长度
volatile unsigned char flag_rece = 0;

int uart0_init(XUartPs* uart0_ps)
{
    int Status;
    XUartPs_Config *uart0_cfg;
    uart0_cfg =  XUartPs_LookupConfig(UART0_DEVICE_ID);
    if (NULL == uart0_cfg)
    {
        // 打印：配置获取失败
        xil_printf("Uart0 Config Error\r\n");
        return XST_FAILURE;
    }

    Status = XUartPs_CfgInitialize(uart0_ps, uart0_cfg, uart0_cfg->BaseAddress);
    if (Status != XST_SUCCESS)
    {
        // 打印：初始化失败
        xil_printf("Uart0 Init Error\r\n");
        return XST_FAILURE;
    }

    // UART 设备自检
    Status = XUartPs_SelfTest(uart0_ps);
    if (Status != XST_SUCCESS)
    {
        // 打印：错误状态
        xil_printf("Uart0 Error\r\n");
        return XST_FAILURE;
    }

    // 设置工作模式:正常模式
    XUartPs_SetOperMode(uart0_ps, XUARTPS_OPER_MODE_NORMAL);
    // 设置波特率
    XUartPs_SetBaudRate(uart0_ps,115200);
    // 设置 RxFIFO 中断触发阈值,取值范围 1~64 字节,默认 8 字节
    XUartPs_SetFifoThreshold(uart0_ps, 1);
    // 设置接收超时时间,单位为 4 个波特率周期
    XUartPs_SetRecvTimeout(uart0_ps, 4);

    return XST_SUCCESS;
}

void uart0_intr_handler(void *call_back_ref)
{
    XUartPs *uart_instance_ptr = (XUartPs *) call_back_ref;
    u32 isr_status;
    u32 receive_num = 0;
    static int flag_data_frame = 0;

    // 读取中断状态,判断触发来源
    isr_status = XUartPs_ReadReg(uart_instance_ptr->Config.BaseAddress, XUARTPS_IMR_OFFSET);
    isr_status &= XUartPs_ReadReg(uart_instance_ptr->Config.BaseAddress, XUARTPS_ISR_OFFSET);

    // 情况 1:RxFIFO 数据达到触发阈值
    if ((isr_status & XUARTPS_IXR_RXOVR) != 0)
    {
        XUartPs_WriteReg(uart_instance_ptr->Config.BaseAddress,XUARTPS_ISR_OFFSET,XUARTPS_IXR_RXOVR);
        receive_num = XUartPs_Recv(uart_instance_ptr, &uart0_receive[uart0_totalnum], 64);
        uart0_totalnum += receive_num;
        if (receive_num > 0)
        {
            flag_data_frame = 1;  // 标记当前帧已有数据
        }
    }
    // 情况 2:接收超时中断,认为一帧接收完成
    else if((isr_status & XUARTPS_IXR_TOUT) != 0)
    {
        XUartPs_WriteReg(uart_instance_ptr->Config.BaseAddress,XUARTPS_ISR_OFFSET,XUARTPS_IXR_TOUT);
        receive_num = XUartPs_Recv(uart_instance_ptr, &uart0_receive[uart0_totalnum], 64);
        uart0_totalnum += receive_num;
        // 当前帧有数据时才设置完成标志
        if (flag_data_frame || receive_num > 0)
        {
            flag_rece = 1;
        }
        // 重置帧标记
        flag_data_frame = 0;
    }
}

int uart0_intr_init(XScuGic *intc, XUartPs *uart0_ps)
{
    // 为串口中断设置处理函数
    XScuGic_Connect(intc, UART0_INT_IRQ_ID, (Xil_ExceptionHandler) uart0_intr_handler,(void *) uart0_ps);
    // 设置 UART 中断触发方式:RxFIFO 达阈值或接收超时
    XUartPs_SetInterruptMask(uart0_ps, XUARTPS_IXR_RXOVR | XUARTPS_IXR_TOUT);
    // 设置 UART 中断优先级和触发类型
    XScuGic_SetPriorityTriggerType(intc, UART0_INT_IRQ_ID, 0x98, 0x1);
    // 使能 GIC 中的串口中断
    XScuGic_Enable(intc, UART0_INT_IRQ_ID);
    return XST_SUCCESS;
}

int gic_init(XScuGic *intc)
{
    int Status;
    XScuGic_Config *intc_cfg;
    intc_cfg = XScuGic_LookupConfig(INTC_DEVICE_ID);
    if (NULL == intc_cfg)
    {
        // 打印：配置获取失败
        xil_printf("GIC Config Error\r\n");
        return XST_FAILURE;
    }

    Status = XScuGic_CfgInitialize(intc, intc_cfg, intc_cfg->CpuBaseAddress);
    if (Status != XST_SUCCESS)
    {
        // 打印：初始化失败
        xil_printf("GIC Init Error\r\n");
        return XST_FAILURE;
    }

    // 初始化并开启中断异常处理
    Xil_ExceptionInit();
    Xil_ExceptionRegisterHandler(XIL_EXCEPTION_ID_INT, (Xil_ExceptionHandler) XScuGic_InterruptHandler, (void *)intc);
    Xil_ExceptionEnable();

    return XST_SUCCESS;
}
