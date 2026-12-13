/* BRAM ISR 注册接口占位；ISR 在测试中由确定性的事件显式触发。 */
#ifndef PS_TEST_XSCUGIC_H
#define PS_TEST_XSCUGIC_H
#include "xil_types.h"
#include "xil_exception.h"
typedef struct { unsigned unused; } XScuGic;
void XScuGic_SetPriorityTriggerType(XScuGic *, u32, u8, u8);
int XScuGic_Connect(XScuGic *, u32, Xil_ExceptionHandler, void *);
void XScuGic_Enable(XScuGic *, u32);
#endif
