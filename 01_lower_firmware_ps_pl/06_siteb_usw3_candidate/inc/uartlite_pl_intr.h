#ifndef UARTLITE_PL_INTR_H
#define UARTLITE_PL_INTR_H

#include <stdint.h>
#include <stdbool.h>
#include "xscugic.h"
#include "xuartlite.h"
#include <stdint.h>
#include <stdbool.h>
#include "xuartlite_l.h"
#include "xil_exception.h"
#include "xparameters.h"

#define U0_BASE XPAR_AXI_UARTLITE_0_BASEADDR
#define U1_BASE XPAR_AXI_UARTLITE_1_BASEADDR
#define UART0_INT_ID    XPS_FPGA1_INT_ID
#define UART1_INT_ID    XPS_FPGA2_INT_ID


/* 初始化 UARTLite（裸 ISR 模式：不使用驱动回调/RecvBuffer） */
int UartLite_InitBare(XUartLite *InstPtr, uint32_t BaseAddr);

/* 连接并使能 UART0 RX ISR、UART1 TX ISR */
int Uart0_SetupIsr(XScuGic *Intc, u16 IntrId, u8 priority);
int Uart1_SetupIsr(XScuGic *Intc, u16 IntrId, u8 priority);

/* distance 输出与调试输出：入队后会在行边界插入，不打断转发行 */
void uart1_enqueue_pri_str(const char *s);
void uart1_print_distance_enqueue(double d);

/* NEW: atomic binary packets.  A low-priority packet is never interleaved;
 * a newly queued priority packet waits at most for the current low packet. */
int uart1_enqueue_pri_packet(const uint8_t *data, uint16_t len);
int uart1_enqueue_wave_packet(const uint8_t *data, uint16_t len);
uint16_t uart1_wave_queue_free(void);

void uart1_print_read_data_enqueue(int32_t read_data);

/* 当队列从空->非空时调用，启动 UART1 发送（UART0 ISR/main 会用到） */
void uart1_tx_kick(void);

void uart_bridge_init(void);

/* 统计：TX 队列满导致的丢字节 */
extern volatile uint32_t fwd_drop_cnt;
extern volatile uint32_t pri_drop_cnt;
extern volatile uint32_t wave_drop_cnt; /* NEW */


int pl_uart_init(XScuGic *intc);

#endif
