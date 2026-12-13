/*
 * lora_msg.h - LoRa 消息接收与分发模块(节点)
 *
 *   接收来自 uart0_intr_handler 的原始字节流,完成帧同步,
 *   按 msg_type 路由到对应处理函数。
 *
 * 节点处理的消息类型:
 *   0x02 MSG_JOIN_RESPONSE    入网响应     固定 2B  -> join_fsm_on_join_response
 *   0x03 MSG_TIME_SYNC        时间同步广播  固定 8B  -> join_fsm_on_time_sync
 *   0x06 MSG_UWB_ALLOC_NODE   UWB时隙分配   固定 61B   -> bs_group_parse(直接替换服务组)
 *   0x0A MSG_BS_SERVICE_GROUP bs服务组    固定 61B   -> join_fsm_on_bs_group
 *
 *
 * 调用方式:
 *   uart0_intr_handler 每收到一个字节调用 lora_msg_feed_byte(),
 *   内部状态机凑满完整帧后自动调用 lora_msg_dispatch()。
 *
 * uart0_ps / xgpio_ps 使用 main.c 中定义的全局变量,无需初始化函数。
 *
 * 平台:Zynq-7000 PS(C99,GCC)
 */

#ifndef LORA_MSG_H
#define LORA_MSG_H

#include <stdint.h>
#include <string.h>
#include <xil_printf.h>

void lora_msg_init(void);
void lora_msg_feed_byte(uint8_t byte);
void lora_msg_dispatch(const uint8_t *buf, uint8_t len);

#endif 
