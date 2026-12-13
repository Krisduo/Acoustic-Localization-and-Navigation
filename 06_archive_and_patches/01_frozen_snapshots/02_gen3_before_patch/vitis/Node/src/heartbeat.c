/*
 * heartbeat.c - 心跳发送模块实现(bs/节点共用)
 */

#include "../inc/heartbeat.h"
#include "../inc/lora_send.h"
#include "../inc/join_fsm.h"
#include "../inc/protocol.h"
#include "../inc/lora_control.h"


extern LoraConfig lora_config;

/* ================================================================
 * 内部状态
 * ================================================================ */
static uint32_t s_last_send_ms = 0;

/* ================================================================
 * 接口实现
 * ================================================================ */

void heartbeat_init(void)
{
    s_last_send_ms = 0;
}

void heartbeat_tick(uint32_t now_ms)
{
    /* 未入网时不发送 */
    if (!join_fsm_is_joined()) return;

    if (now_ms - s_last_send_ms >= HEARTBEAT_INTERVAL_MS) {
        s_last_send_ms = now_ms;
        lora_send_heartbeat(lora_config.address, 0x00);
        // 打印：心跳发送完成
        xil_printf("[heartbeat] heartbeat sent addr=0x%04X\r\n", lora_config.address);
    }
}
