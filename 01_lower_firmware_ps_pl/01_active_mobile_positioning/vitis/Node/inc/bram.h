#ifndef BRAM_H
#define BRAM_H

#include "xbram.h"
#include "xscugic.h"
#include "../inc/distance_calculator.h"

#define START_ADDR              0
#define BRAM_DATA_BYTE          4
#define DATA_NUM                15625
#define XPAR_BRAM_0_BASEADDR    0x40000000
#define BRAM_INTR_ID            XPS_FPGA0_INT_ID


int bram_intr_init(XScuGic *intc);
double bram_read_process(ConfigParams *params);


#endif