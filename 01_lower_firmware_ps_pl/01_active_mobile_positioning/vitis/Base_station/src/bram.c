#include "../inc/bram.h"
#include "../inc/sound_measure.h"
#include "../inc/slot_ctrl.h"
#include <stdint.h>
#include <stdio.h>

static int32_t pcm_data[DATA_NUM] = {0};


static volatile int bram_pending = 0;
static volatile uint8_t bram_slot_latched = 0xFF;
static double time_at_point = 0;

void IntrHandler(void)
{
    bram_slot_latched = slot_ctrl_bs_get_acoustic_slot();
    bram_pending = 1;
}

int bram_intr_init(XScuGic *intc)
{
    int Status;
    XScuGic_SetPriorityTriggerType(intc, BRAM_INTR_ID, 0x97, 0x03);

    Status = XScuGic_Connect(intc, BRAM_INTR_ID, (Xil_ExceptionHandler)IntrHandler, NULL);

    if (Status != XST_SUCCESS)
    {
        return XST_FAILURE;
    }
    XScuGic_Enable(intc, BRAM_INTR_ID);

    return XST_SUCCESS;
}

double bram_read_process(ConfigParams *params)
{
    if (bram_pending)
    {
        int32_t read_data;
        int pcm_index = 0;
        uint8_t slot = bram_slot_latched;
        bram_pending = 0;

        uint16_t sender = sound_measure_get_sender_by_slot(slot);
        if (sender == 0)
        {
            //xil_printf("[bram] no sender mapped for irq slot %d, discard\r\n", slot);
            return -1;
        }

        for (int i = BRAM_DATA_BYTE * (START_ADDR + 1);
             i < BRAM_DATA_BYTE * (START_ADDR + DATA_NUM + 1);
             i += BRAM_DATA_BYTE)
        {
            read_data = XBram_ReadReg(XPAR_BRAM_0_BASEADDR, i);
            pcm_data[pcm_index++] = (read_data >> 8);
        }

        time_at_point = calculate_distance(pcm_data, DATA_NUM, params);

        // uint16_t result_sender = sound_measure_get_sender_by_time();
        // if (result_sender == 0 || result_sender != sender)
        // {
        //     //xil_printf("[bram] sender changed during ranging: irq=0x%04X result=0x%04X, discard\r\n",
        //     //           sender, result_sender);
        //     return -1;
        // }
        
        sound_measure_on_tof_ready(sender, time_at_point * 1000.0);

        return time_at_point;
    }
    return -1;
}
