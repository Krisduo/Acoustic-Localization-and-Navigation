/* 所有 AXI/BRAM 访问都进入可记录、可注入事件的主机 mock。 */
#ifndef PS_TEST_XIL_IO_H
#define PS_TEST_XIL_IO_H
#include "xil_types.h"
void Xil_Out32(UINTPTR address, u32 value);
u32 Xil_In32(UINTPTR address);
#endif
