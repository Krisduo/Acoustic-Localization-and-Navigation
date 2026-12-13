#ifndef EXP_IRQ_H
#define EXP_IRQ_H

#include "xil_exception.h"
#include <stdint.h>

static inline uint32_t exp_irq_save(void)
{
    uint32_t state = mfcpsr();
    Xil_ExceptionDisable();
    __asm__ volatile ("" ::: "memory");
    return state;
}

static inline void exp_irq_restore(uint32_t state)
{
    __asm__ volatile ("" ::: "memory");
    if ((state & XIL_EXCEPTION_IRQ) == 0u)
        Xil_ExceptionEnable();
}

#endif
