/*
 * join_fsm.h - 入网状态机(节点)
 *
 * 状态迁移:
 *   IDLE -> WAIT_JOIN_RESP -> WAIT_TIME_SYNC -> WAIT_BS_GROUP -> JOINED
 *
 *   IDLE           : 初始状态,等待 join_fsm_start() 触发
 *   WAIT_JOIN_RESP : 已发送 JOIN_REQUEST,等待网关响应
 *   WAIT_TIME_SYNC : 入网被接受,等待下一次 TIME_SYNC 广播完成校时
 *   WAIT_BS_GROUP  : 时间已同步,等待网关下发bs服务组
 *   JOINED         : 入网完成,slot_ctrl 和定位模块正常运行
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
void join_fsm_start(uint32_t device_id,uint32_t now_ms);
void join_fsm_tick(uint32_t now_ms);
void join_fsm_on_join_response(const uint8_t *payload, uint8_t len);
void join_fsm_on_time_sync(const uint8_t *payload, uint8_t len);
void join_fsm_on_bs_group(const uint8_t *payload, uint8_t len);
uint8_t join_fsm_is_joined(void);
/* True after a second time sync received while already joined, plus one
 * 200 ms acoustic slot so a frame started before that sync cannot be stored. */
uint8_t join_fsm_capture_ready(void);

#endif /* JOIN_FSM_H */
