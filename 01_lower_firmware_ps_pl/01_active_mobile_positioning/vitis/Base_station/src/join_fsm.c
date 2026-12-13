/*
 * join_fsm.c - 入网状态机实现(基站)
 */

#include "../inc/join_fsm.h"
#include "../inc/lora_send.h"
#include "../inc/slot_ctrl.h"
#include "../inc/axi_timer.h"
#include "../inc/rtc_compensation.h"
#include "../inc/protocol.h"
#include "../inc/lora_control.h"
#include "../inc/sound_measure.h"
#include "../inc/bram.h"
#include <stdint.h>


extern LoraConfig          lora_config;  /* 本机地址:lora_config.address */
extern utc_time_t          g_utc;
extern CrystalCompensation g_comp;
extern XTmrCtr Timer; 

/* ================================================================
 * 状态定义
 * ================================================================ */
typedef enum {
    STATE_IDLE               = 0,
    STATE_WAIT_JOIN_RESP     = 1,
    STATE_WAIT_TIME_SYNC     = 2,
    STATE_WAIT_ACOUSTIC_SLOT = 3,
    STATE_WAIT_NEIGHBOR_LIST = 4,   
    STATE_JOINED             = 5
} JoinState;

/* ================================================================
 * 内部状态
 * ================================================================ */
static JoinState s_state             = STATE_IDLE;
static uint32_t  s_state_enter_ms    = 0;  /* 进入当前state的时刻(ms) */
static uint8_t   s_retry_count       = 0;  /* 当前连续重试次数        */
static uint32_t  s_backoff_until_ms  = 0;  /* 长等待结束时刻(ms),0=无 */
static uint32_t  s_device_id         = 0;  /* 入网请求携带的设备ID   */

/* ================================================================
 * 内部辅助函数
 * ================================================================ */

static void enter_state(JoinState new_state, uint32_t now_ms)
{
    s_state          = new_state;
    s_state_enter_ms = now_ms;
    // 打印：状态机切换到新状态
    xil_printf("[join_fsm/bs] -> state %d\r\n", (int)new_state);
}

static void send_join_request(uint32_t now_ms)
{
    lora_send_join_request(lora_config.address, s_device_id, DEVICE_TYPE_BS);
    enter_state(STATE_WAIT_JOIN_RESP, now_ms);
    // 打印：发送入网请求
    xil_printf("[join_fsm/bs] send JOIN_REQUEST  retry=%d\r\n", s_retry_count);
}

static uint32_t get_now_ms(void)
{
    return (uint32_t)(g_utc.second * 1000u + g_utc.ms);
}  
/* ================================================================
 * 公共接口实现
 * ================================================================ */

void join_fsm_init(void)
{
    s_state            = STATE_IDLE;
    s_state_enter_ms   = 0;
    s_retry_count      = 0;
    s_backoff_until_ms = 0;
    s_device_id        = 0;
    // 打印：模块初始化完成
    xil_printf("[join_fsm/bs] init done\r\n");
}

void join_fsm_start(uint32_t device_id , uint32_t now_ms)
{
    s_device_id   = device_id;
    s_retry_count = 0;
    send_join_request(now_ms);
}

void join_fsm_tick(uint32_t now_ms)
{
    /* ── 长等待(退避)阶段 ────────────────────────────  */
    if (s_backoff_until_ms != 0) {
        if (now_ms < s_backoff_until_ms) return;
        /* 退避结束,重新开始入网 */
        s_backoff_until_ms = 0;
        s_retry_count      = 0;
        // 打印：退避结束，重新入网
        xil_printf("[join_fsm/bs] backoff done, rejoin\r\n");
        send_join_request(now_ms);
        return;
    }

    /* ── 各等待状态超时处理 ──────────────────────────── */
    switch (s_state) {
        case STATE_IDLE:
        case STATE_JOINED:
            break;

        case STATE_WAIT_JOIN_RESP:
        case STATE_WAIT_TIME_SYNC:
        case STATE_WAIT_ACOUSTIC_SLOT:
            if (now_ms - s_state_enter_ms < JOIN_STATE_TIMEOUT_MS) break;

            s_retry_count++;
            // 打印：等待状态超时
            xil_printf("[join_fsm/bs] state %d timeout retry=%d\r\n",
                       (int)s_state, s_retry_count);

            if (s_retry_count >= JOIN_MAX_RETRIES) {
                // 打印：达到最大重试次数，进入退避
                xil_printf("[join_fsm/bs] max retries, backoff %u ms\r\n",
                           (unsigned)JOIN_BACKOFF_MS);
                s_backoff_until_ms = now_ms + JOIN_BACKOFF_MS;
                enter_state(STATE_IDLE, now_ms);
            } else {
                send_join_request(now_ms);
            }
            break;
        case STATE_WAIT_NEIGHBOR_LIST:
            if (now_ms - s_state_enter_ms < JOIN_STATE_TIMEOUT_MS) break;

            s_retry_count++;
            // 打印：等待状态超时
            xil_printf("[join_fsm/bs] wait neighbor list timeout retry=%d\r\n", s_retry_count);

            if (s_retry_count >= JOIN_MAX_RETRIES) {
                // 打印：达到最大重试次数，进入退避
                xil_printf("[join_fsm/bs] max retries, backoff\r\n");
                s_backoff_until_ms = now_ms + JOIN_BACKOFF_MS;
                enter_state(STATE_IDLE, now_ms);
            } else {
                send_join_request(now_ms);
            }
            break;
    }
}

void join_fsm_on_join_response(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < sizeof(JoinResponsePayload)) return;
    if (s_state != STATE_WAIT_JOIN_RESP) return;

    const JoinResponsePayload *pl = (const JoinResponsePayload *)payload;

    if (pl->result == 0x00) 
    {
        // 打印：入网请求被接受
        xil_printf("[join_fsm/bs] join accepted\r\n");
        s_retry_count = 0;
        enter_state(STATE_WAIT_TIME_SYNC, get_now_ms());
    } 
    else 
    {
        // 打印：入网请求被拒绝
        xil_printf("[join_fsm/bs] join rejected result=0x%02X\r\n", pl->result);
        s_retry_count++;
        if (s_retry_count >= JOIN_MAX_RETRIES) 
        {
            // 打印：达到最大重试次数，进入退避
            xil_printf("[join_fsm/bs] max retries, backoff\r\n");
            /* now_ms 在回调里无法获取,退避结束时间在 tick 里修正 */
            s_backoff_until_ms = 1;  /* 非零占位,tick 里会用真实 now_ms 更新 */
            enter_state(STATE_IDLE, get_now_ms());
        } 
        else 
        {
            send_join_request(get_now_ms());
        }
    }
}

void join_fsm_on_time_sync(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < sizeof(TimeSyncPayload)) return;

    const TimeSyncPayload *pl = (const TimeSyncPayload *)payload;

    uint64_t remote_us = (uint64_t)pl->utc_sec * 1000000ULL
                       + (uint64_t)pl->utc_ms  * 1000ULL
                       + (uint64_t)pl->utc_us;

    /* 校时前读取本地时间,用于漂移补偿 */
    uint64_t local_us = utc_to_unix_us(&g_utc);
    apply_unix_us(remote_us);
    //rtc_compensation_update(&g_comp, remote_us, local_us);
    slot_ctrl_bs_sync_with_rtc();


    
    // 打印：收到时间同步
    xil_printf("[join_fsm/bs] time sync utc_sec=%lu\r\n",
               (unsigned long)pl->utc_sec);

    /* 仅在 WAIT_TIME_SYNC 时推进状态,JOINED 后继续同步不改变状态 */
    if (s_state == STATE_WAIT_TIME_SYNC) 
    {  
        enter_state(STATE_WAIT_ACOUSTIC_SLOT, get_now_ms());
    }
    
}

void join_fsm_on_acoustic_slot(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < sizeof(AcousticSlotPayload)) return;
    if (s_state != STATE_WAIT_ACOUSTIC_SLOT) return;

    const AcousticSlotPayload *pl = (const AcousticSlotPayload *)payload;

    // 打印：收到声学时隙分配
    xil_printf("[join_fsm/bs] acoustic slot=%d\r\n", pl->slot_index);
    slot_ctrl_bs_set_acoustic_slot(pl->slot_index);
    enter_state(STATE_WAIT_NEIGHBOR_LIST, get_now_ms());
}

void join_fsm_on_neighbor_list(const uint8_t *payload, uint8_t len)
{
    if (s_state != STATE_WAIT_NEIGHBOR_LIST) {
        // 打印：非等待状态收到邻居列表，忽略
        xil_printf("[join_fsm/bs] neighbor list received in wrong state, ignore\r\n");
        return;
    }

    // 传递给声速测量模块存储
    sound_measure_set_neighbors(payload, len);

    // 打印：入网完成
    xil_printf("[join_fsm/bs] neighbor list received, join done\r\n");
    enter_state(STATE_JOINED, get_now_ms());
}

uint8_t join_fsm_is_joined(void)
{
    return (s_state == STATE_JOINED) ? 1u : 0u;
}
