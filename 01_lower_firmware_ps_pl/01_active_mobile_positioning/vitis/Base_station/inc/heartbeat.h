/*
 * heartbeat.h - 心跳发送模块(bs/节点共用)
 *
 * 入网完成后每隔 HEARTBEAT_INTERVAL_MS 向网关发送一次 MSG_HEARTBEAT。
 * 由主循环调用 heartbeat_tick(now_ms),内部判断间隔是否到达。
 */

#ifndef HEARTBEAT_H
#define HEARTBEAT_H

#include <stdint.h>
#include "xil_printf.h"
/*
 * heartbeat_init
 * 清零内部计时器,在 join_fsm_init() 之后调用一次。
 */
void heartbeat_init(void);

/*
 * heartbeat_tick
 * 主循环每次调用,距上次发送超过 HEARTBEAT_INTERVAL_MS 且已入网时两个状态。
 *
 * now_ms : 当前毫秒时间戳(与 join_fsm_tick 使用同一来源)
 */
void heartbeat_tick(uint32_t now_ms);

#endif /* HEARTBEAT_H */
