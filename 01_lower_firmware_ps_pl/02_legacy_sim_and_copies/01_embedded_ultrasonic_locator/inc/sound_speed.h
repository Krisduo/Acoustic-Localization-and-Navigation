/*
 * sound_speed.h - 按基站 LoRa 地址管理等效声速
 *
 * 等效声速单位固定为 m/s。它可能包含通道固定时延等标定效应，不应在没有
 * 独立标定证据时直接解释为真实空气声速。
 */

#ifndef SOUND_SPEED_H
#define SOUND_SPEED_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SOUND_SPEED_DEFAULT_MPS 340.0f

void sound_speed_init(float default_speed_mps);
int sound_speed_set(uint16_t anchor_addr, float speed_mps);
float sound_speed_get(uint16_t anchor_addr);

/**
 * @brief 查询声速并同时返回是否使用默认回退值。
 *
 * @param anchor_addr          基站地址。
 * @param speed_mps            输出声速，单位 m/s。
 * @param used_default_fallback 输出 1 表示地址没有标定项，使用了默认声速。
 *
 * @return 参数有效时返回 1。
 */
int sound_speed_get_with_status(
    uint16_t anchor_addr,
    float *speed_mps,
    uint8_t *used_default_fallback);
int sound_speed_is_configured(uint16_t anchor_addr);

#ifdef __cplusplus
}
#endif

#endif
