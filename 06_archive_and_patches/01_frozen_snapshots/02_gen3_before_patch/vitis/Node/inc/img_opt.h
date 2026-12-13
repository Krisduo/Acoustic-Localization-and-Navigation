#ifndef IMG_OPT_H
#define IMG_OPT_H

#include <stdint.h>
#include <stdbool.h>

#define IMG_OPT_BASE  0x40020000
#define IMG_WINDOW    30



void img_opt_init(void);
//新增三个接口
void img_opt_reset_window(void);
void img_opt_enable(void);
uint8_t img_opt_is_enabled(void);


void img_opt_set_initial(float x, float y);
void img_opt_set_use_uwb(uint8_t en);
void img_opt_set_v_weight(float w);
void img_opt_set_us_weight(float w);
void img_opt_set_uwb_weight(float w);

void img_opt_set_bs_us(const float bs_xy[8]);
void img_opt_set_bs_uwb(const float bs_xy[8]);

void img_opt_update_vel(uint64_t  ts_us, float vx, float vy);
void img_opt_set_us(uint8_t bs_idx,
                    float dist_m,
                    uint64_t ts_us,
                    uint8_t valid);
void img_opt_set_uwb(uint8_t bs_idx, float dist_m, uint8_t valid);

bool img_opt_submit(float *est_x, float *est_y);
uint32_t img_opt_frame_count(void);

#endif
