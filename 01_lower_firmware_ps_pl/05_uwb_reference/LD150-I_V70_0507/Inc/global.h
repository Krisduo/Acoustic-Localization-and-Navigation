#ifndef GLOBAL_H
#define GLOBAL_H

#include "stm32f1xx_hal.h"

extern volatile uint8_t uwb_flag;//uwb on
extern uint8_t tag_count;//current ID
extern uint8_t max_anchor_num;
extern volatile uint8_t sonic_flag;
extern volatile uint8_t sonic_anchor_id;

#endif