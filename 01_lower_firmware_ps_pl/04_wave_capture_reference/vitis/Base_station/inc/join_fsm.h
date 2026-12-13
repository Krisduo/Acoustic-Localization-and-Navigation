/*
 * join_fsm.h - 入网状态机(基站)
 *
 * 状态迁移:
 *   IDLE -> WAIT_JOIN_RESP -> WAIT_TIME_SYNC -> WAIT_ACOUSTIC_SLOT -> JOINED
 *
 *   IDLE              : 初始状态,等待 join_fsm_start() 触发
 *   WAIT_JOIN_RESP    : 已发送 JOIN_REQUEST,等待网关响应
 *   WAIT_TIME_SYNC    : 入网被接受,等待下一次 TIME_SYNC 广播完成校时
 *   WAIT_ACOUSTIC_SLOT: 时间已同步,等待网关下发两个状态
 *   JOINED            : 入网完成,slot_ctrl 正常运行
 *
 * TIME_SYNC 在 JOINED 后仍持续处理,用于保持时间同步,不改变状态。
 */

#ifndef JOIN_FSM_H
#define JOIN_FSM_H

#include <stdint.h>
#include <string.h>
#include "xil_printf.h"

/* 入网参数 */
#define JOIN_MAX_RETRIES       5u       /* 连续重试上限 */
#define JOIN_STATE_TIMEOUT_MS  8000u    /* 各等待state超时(ms) */
#define JOIN_RETRY_BASE_MS     4000u    /* 重试基础等待(ms) */
#define JOIN_BACKOFF_MS        30000u   /* 超限后长等待(ms) */

void join_fsm_init(void);
void join_fsm_start(uint32_t device_id , uint32_t now_ms);
void join_fsm_tick(uint32_t now_ms);
void join_fsm_on_join_response(const uint8_t *payload, uint8_t len);
void join_fsm_on_time_sync(const uint8_t *payload, uint8_t len);
void join_fsm_on_acoustic_slot(const uint8_t *payload, uint8_t len);
uint8_t join_fsm_is_joined(void);
void join_fsm_on_neighbor_list(const uint8_t *payload, uint8_t len);

#endif /* JOIN_FSM_H */
