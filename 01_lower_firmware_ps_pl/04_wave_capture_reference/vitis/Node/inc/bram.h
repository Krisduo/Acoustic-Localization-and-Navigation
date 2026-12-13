#ifndef BRAM_H
#define BRAM_H

#include <stdint.h>
#include "xbram.h"
#include "xscugic.h"
#include "protocol.h"

#define START_ADDR              0
#define BRAM_DATA_BYTE          4
#define DATA_NUM                15625
#define XPAR_BRAM_0_BASEADDR    0x40000000
#define BRAM_INTR_ID            XPS_FPGA0_INT_ID

/* Count only complete cycles: four distinct BS/slots, all in the same round. */
#define WAVE_TARGET_CYCLES      60u
#define WAVE_TARGET_FRAMES      (WAVE_TARGET_CYCLES * ACOUSTIC_SLOT_COUNT)
#define WAVE_MAX_FRAMES         WAVE_TARGET_FRAMES
#define WAVE_UART_BAUD          115200u


int bram_intr_init(XScuGic *intc);
int wave_uart_init(void);
int wave_capture_start(void);
void wave_capture_poll(void);
void wave_capture_stop(void);
uint32_t wave_capture_count(void);
uint32_t wave_capture_dropped(void);
uint32_t wave_capture_discarded_cycles(void);
void wave_capture_transmit(void);


#endif
