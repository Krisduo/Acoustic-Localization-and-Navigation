/*
 * lora_msg.h - LoRa 消息接收与分发模块(基站)
 *
 * 职责:
 *   接收来自 uart0_intr_handler 的原始字节流,完成帧同步,
 *   按 msg_type 路由到对应处理函数。
 *
 * 基站处理的消息类型(全部固定长度,无可变长帧):
 *   0x02 MSG_JOIN_RESPONSE    入网响应      -> join_fsm_on_join_response
 *   0x03 MSG_TIME_SYNC        时间同步广播  -> join_fsm_on_time_sync
 *   0x04 MSG_ACOUSTIC_SLOT    声学时隙下发  -> join_fsm_on_acoustic_slot
 *
 */

#ifndef LORA_MSG_H
#define LORA_MSG_H

#include <stdint.h>
#include <string.h>
#include "xil_printf.h"

/*
 * lora_msg_init
 * 清零接收状态机,在所有外设初始化完成后、join_fsm_start() 之前调用一次。
 */
void lora_msg_init(void);

/*
 * lora_msg_feed_byte
 * UART 中断收到每个字节后调用此函数。
 * 内部维护两状态接收机:
 *   RX_WAIT_HDR -> 收满5字节帧头后查 载荷 长度表
 *   RX_PAYLOAD  -> 收满 载荷 后调用 lora_msg_dispatch
 *
 * byte : 接收到的单个字节
 */
void lora_msg_feed_byte(uint8_t byte);

/*
 * lora_msg_dispatch
 * 传入完整帧(含5字节帧头),过滤地址后按 msg_type 分发。
 * 通常由 lora_msg_feed_byte 内部调用,也可外部直接传入整帧。
 *
 * buf : 完整帧数据
 * len : 帧总长度(字节)
 */
void lora_msg_dispatch(const uint8_t *buf, uint8_t len);

#endif /* LORA_MSG_H */
