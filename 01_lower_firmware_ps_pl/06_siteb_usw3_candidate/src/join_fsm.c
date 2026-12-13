/*
 * join_fsm.c - 入网状态机实现(节点)
 */

#include "../inc/join_fsm.h"
#include "../inc/lora_send.h"
#include "../inc/bs_group.h"
#include "../inc/slot_ctrl.h"
#include "../inc/axi_timer.h"
#include "../inc/rtc_compensation.h"
#include "../inc/protocol.h"
#include "../inc/lora_control.h"
#include "../inc/us_locator.h"
#include <xtmrctr.h>
#include "../inc/img_opt.h"
#include "../inc/wave_stream.h" /* NEW */


extern LoraConfig          lora_config;  /* 本机地址:lora_config.address */
extern utc_time_t          g_utc;
extern CrystalCompensation g_comp;
extern XTmrCtr Timer;          
/* ================================================================
 * 状态定义
 * ================================================================ */
typedef enum {
    STATE_IDLE           = 0,
    STATE_WAIT_JOIN_RESP = 1,
    STATE_WAIT_TIME_SYNC = 2,
    STATE_WAIT_BS_GROUP  = 3,
    STATE_JOINED         = 4
} JoinState;

static uint8_t s_post_join_sync_done = 0;

/* ================================================================
 * 内部状态
 * ================================================================ */
static JoinState s_state            = STATE_IDLE;
static uint32_t  s_state_enter_ms   = 0;  /* 进入当前state的时刻(ms) */
static uint8_t   s_retry_count      = 0;  /* 当前连续重试次数       */
static uint32_t  s_backoff_until_ms = 0;  /* 长等待结束时刻(ms),0=无 */
static uint32_t  s_device_id        = 0;  /* 入网请求携带的设备 ID  */

/* ================================================================
 * 内部辅助
 * ================================================================ */

static void enter_state(JoinState new_state, uint32_t now_ms)
{
    s_state          = new_state;
    s_state_enter_ms = now_ms;
    // 打印：状态机切换到新状态
    xil_printf("[join_fsm/node] -> state %d\r\n", (int)new_state);
}

static void send_join_request(uint32_t now_ms)
{
    lora_send_join_request(lora_config.address, s_device_id, DEVICE_TYPE_NODE);
    enter_state(STATE_WAIT_JOIN_RESP, now_ms);
    // 打印：发送入网请求
    xil_printf("[join_fsm/node] send JOIN_REQUEST  retry=%d\r\n", s_retry_count);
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
    s_post_join_sync_done = 0;
    // 打印：模块初始化完成
    xil_printf("[join_fsm/node] init done\r\n");
}

void join_fsm_start(uint32_t device_id , uint32_t now_ms)
{
    s_device_id   = device_id;
    s_retry_count = 0;
    send_join_request(now_ms);
}

void join_fsm_tick(uint32_t now_ms)
{
    /* ── 长等待(退避)阶段 ──────────────────────────── */
    if (s_backoff_until_ms != 0) {
        if (now_ms < s_backoff_until_ms) return;
        s_backoff_until_ms = 0;
        s_retry_count      = 0;
        // 打印：退避结束，重新入网
        xil_printf("[join_fsm/node] backoff done, rejoin\r\n");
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
        case STATE_WAIT_BS_GROUP:
            if (now_ms - s_state_enter_ms < JOIN_STATE_TIMEOUT_MS) break;

            s_retry_count++;
            // 打印：等待状态超时
            xil_printf("[join_fsm/node] state %d timeout, retry=%d\r\n", (int)s_state, s_retry_count);

            if (s_retry_count >= JOIN_MAX_RETRIES) 
            {
                // 打印：达到最大重试次数，进入退避
                xil_printf("[join_fsm/node] max retries, backoff %u ms\r\n", (unsigned)JOIN_BACKOFF_MS);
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

    if (pl->result == 0x00) {
        // 打印：入网请求被接受
        xil_printf("[join_fsm/node] join accepted\r\n");
        s_retry_count = 0;
        enter_state(STATE_WAIT_TIME_SYNC, get_now_ms());
    } else {
        // 打印：入网请求被拒绝
        xil_printf("[join_fsm/node] join rejected result=0x%02X\r\n", pl->result);
        s_retry_count++;
        if (s_retry_count >= JOIN_MAX_RETRIES) {
            // 打印：达到最大重试次数，进入退避
            xil_printf("[join_fsm/node] max retries, backoff\r\n");
            s_backoff_until_ms = 1;  /* tick 里用真实 now_ms 修正 */
            enter_state(STATE_IDLE, get_now_ms());
        } else {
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


    //XTmrCtr_Stop(&Timer,0);
    /* 校时前读取本地时间,用于漂移补偿 */
    uint64_t local_us = utc_to_unix_us(&g_utc);
    apply_unix_us(remote_us);
    //rtc_compensation_update(&g_comp, remote_us, local_us);
    slot_ctrl_node_sync_with_rtc();
    //XTmrCtr_Reset(&Timer,0);
    //XTmrCtr_Start(&Timer,0);

    if (s_state == STATE_JOINED && !s_post_join_sync_done)
    {
        s_post_join_sync_done = 1;

        /* NEW: create the boot/session ID only after the first post-join
         * synchronized timestamp.  Measurements are gated until this point. */
        /* MODIFIED: 64-bit synchronized UTC boot identity is fixed once.
         * Composite identity is (node_addr, boot_id); later resync/reconnect
         * cannot silently create a new boot. */
        if (!wave_stream_begin_boot(remote_us)) {
            xil_printf("[join_fsm/node] invalid zero boot timestamp\r\n");
            return;
        }
        img_opt_enable();

        xil_printf("[join_fsm/node] graph optimization enabled after post-join time sync\r\n");
    }

    // 打印：收到时间同步
    xil_printf("[join_fsm/node] time sync utc_sec=%lu\r\n", (unsigned long)pl->utc_sec);
    
    /* 仅在 WAIT_TIME_SYNC 时推进状态 */
    if (s_state == STATE_WAIT_TIME_SYNC) 
    {
        // lora_send_coord_report(lora_config.address, 1.0, 1.0, 0.0, 0x01);
        enter_state(STATE_WAIT_BS_GROUP, get_now_ms());
    }
}

void join_fsm_on_bs_group(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < 1) return;
    if (s_state != STATE_WAIT_BS_GROUP) return;

    /* 解析bs服务组 */
    bs_group_parse(payload, len);
    bs_group_apply();
    if (bs_group_get_count() == 0)
    {
        // 打印：服务组解析为空，等待重发
        xil_printf("[join_fsm/node] BS_SERVICE_GROUP parsed empty, wait resend\r\n");
        return;
    }

    /* 服务组生效后立刻把基站坐标写入图优化 RTL，不依赖超声 */
    us_locator_sync_anchors();

    /* start时隙控制 */
    slot_ctrl_init();

    s_post_join_sync_done = 0;

    enter_state(STATE_JOINED, get_now_ms());
    // 打印：入网完成
    xil_printf("[join_fsm/node] join done,bs_count=%d\r\n", bs_group_get_count());
}

uint8_t join_fsm_is_joined(void)
{
    return (s_state == STATE_JOINED) ? 1u : 0u;
}
