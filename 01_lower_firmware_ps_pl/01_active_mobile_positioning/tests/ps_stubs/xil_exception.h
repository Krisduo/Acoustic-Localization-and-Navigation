/* 仅替代 CPSR/平台指令；exp_irq_save/restore 仍使用生产头文件。 */
#ifndef PS_TEST_XIL_EXCEPTION_H
#define PS_TEST_XIL_EXCEPTION_H
#include "xil_types.h"
#define XIL_EXCEPTION_IRQ 0x80u
typedef void (*Xil_ExceptionHandler)(void *);
u32 mfcpsr(void);
void Xil_ExceptionDisable(void);
void Xil_ExceptionEnable(void);
#endif
