/*
 * lora_msg.c - LoRa 消息接收与分发实现(基站)
 *
 * 帧格式(小端 LE):
 *   [dst_addr 2B][src_addr 2B][msg_type 1B][载荷 ...]
 *
 * 基站只接收固定长度消息,接收状态机只有两个状态:
 *   RX_WAIT_HDR:等待并接收5字节帧头
 *   RX_PAYLOAD :按 msg_type 查表接收固定长度 载荷
 *
 */

#include "../inc/lora_msg.h"
#include "../inc/join_fsm.h"
#include "../inc/protocol.h"
#include "../inc/lora_control.h"
#include "../inc/sound_measure.h"


extern LoraConfig lora_config;   /* 本机地址从 lora_config.address 读取 */

/* ================================================================
 * 内部常量
 * ================================================================ */

/* 接收缓冲区:最大帧长 = 帧头(5) + TimeSyncPayload(8) = 13B,取64留余量 */
#define RX_BUF_SIZE  64u

/* 帧接收状态机 */
typedef enum {
    RX_WAIT_HDR = 0,   /* 等待/接收5字节帧头 */
    RX_PAYLOAD  = 1,    /* 接收固定长度 payload */
    RX_WAIT_VAR_LEN = 2,   /* 等待可变长消息的 bs_count 字节 */
    RX_VAR_PAYLOAD  = 3     /* 接收可变长度剩余 payload  */
} RxState;

/* ================================================================
 * 固定载荷长度表
 * 基站收到的全部为固定长度消息
 * ================================================================ */
static const struct {
    uint8_t msg_type;
    uint8_t payload_len;
} s_payload_len[] = {
    { MSG_JOIN_RESPONSE, sizeof(JoinResponsePayload) },  /* 2B */
    { MSG_TIME_SYNC,     sizeof(TimeSyncPayload)     },  /* 8B */
    { MSG_ACOUSTIC_SLOT, sizeof(AcousticSlotPayload) },  /* 1B */
};
#define PAYLOAD_TABLE_SIZE \
    (sizeof(s_payload_len) / sizeof(s_payload_len[0]))

/* ================================================================
 * 模块内部状态
 * ================================================================ */
static RxState  s_rx_state = RX_WAIT_HDR;
static uint8_t  s_rx_buf[RX_BUF_SIZE];
static uint8_t  s_rx_count = 0;   /* 已接收字节数 */
static uint8_t  s_rx_total = 0;   /* 本帧预期总长度 */
static uint8_t  s_var_msg_type = 0; /* 可变长消息类型   */

/* ================================================================
 * 内部辅助函数
 * ================================================================ */

/* 根据 msg_type 查 载荷 长度,找不到返回 0 */
static uint8_t get_payload_len(uint8_t msg_type)
{
    for (uint8_t i = 0; i < PAYLOAD_TABLE_SIZE; i++) {
        if (s_payload_len[i].msg_type == msg_type) {
            return s_payload_len[i].payload_len;
        }
    }
    return 0;
}

/* 重置状态机,等待下一帧 */
static void rx_reset(void)
{
    s_rx_state = RX_WAIT_HDR;
    s_rx_count = 0;
    s_rx_total = 0;
    s_var_msg_type = 0;
}

/* ================================================================
 * 各消息处理函数(内部 static)
 * ================================================================ */

/* 0x02 入网响应:网关批准/拒绝入网 */
static void handle_join_response(const uint8_t *payload, uint8_t plen)
{
    if (plen < sizeof(JoinResponsePayload)) 
    {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] JOIN_RESPONSE payload too short: %d\r\n", plen);
        return;
    }
    join_fsm_on_join_response(payload, plen);
}

/* 0x03 时间同步广播:校正本地 RTC */
static void handle_time_sync(const uint8_t *payload, uint8_t plen)
{
    if (plen < sizeof(TimeSyncPayload)) 
    {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] TIME_SYNC payload too short: %d\r\n", plen);
        return;
    }
    join_fsm_on_time_sync(payload, plen);
}

/* 0x04 声学时隙下发:保存网关分配的两个状态编号 */
static void handle_acoustic_slot(const uint8_t *payload, uint8_t plen)
{
    if (plen < sizeof(AcousticSlotPayload)) 
    {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] ACOUSTIC_SLOT payload too short: %d\r\n", plen);
        return;
    }
    const AcousticSlotPayload *pl = (const AcousticSlotPayload *)payload;
    if (pl->slot_index >= ACOUSTIC_SLOT_COUNT) 
    {
        // 打印：调试信息
        xil_printf("[lora_msg] ACOUSTIC_SLOT slot out of range: %d\r\n", pl->slot_index);
        return;
    }
    join_fsm_on_acoustic_slot(payload, plen);
}

/* 0x0B 邻居列表下发 */
static void handle_neighbor_list(const uint8_t *payload, uint8_t plen)
{
    if (plen < 1) {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] BS_NEIGHBOR_LIST payload too short: %d\r\n", plen);
        return;
    }
    join_fsm_on_neighbor_list(payload, plen);
}

/* ================================================================
 * 公共接口实现
 * ================================================================ */

void lora_msg_init(void)
{
    rx_reset();
    // 打印：模块初始化完成
    xil_printf("[lora_msg] init done(bs)\r\n");
}

/*
 * lora_msg_feed_byte
 *
 * 状态机逻辑:
 *   RX_WAIT_HDR:收满5字节后读 msg_type,查表得 载荷_len。
 *               - 载荷_len == 0:未知类型,丢弃当前帧
 *               - 载荷_len  > 0:进入 RX_PAYLOAD 继续接收
 *   RX_PAYLOAD :收满 载荷 后分发,然后重置
 *   
 *   RX_WAIT_VAR_LEN:收到帧头后第1字节(neighbor_count)
 *     -> 计算总长 = HDR + 1 + count × BS_NEIGHBOR_ENTRY_SIZE
 *     -> 进入 RX_VAR_PAYLOAD
 *
 *   RX_VAR_PAYLOAD:收满后分发,重置
 */
void lora_msg_feed_byte(uint8_t byte)
{
    if (s_rx_count >= RX_BUF_SIZE) {
        // 打印：接收缓冲区溢出，重置
        xil_printf("[lora_msg] rx buffer overflow, reset state machine\r\n");
        rx_reset();
    }
 
    s_rx_buf[s_rx_count++] = byte;
 
    switch (s_rx_state) {
 
        /* ── 阶段1:接收5字节帧头 ─────────────────────────── */
        case RX_WAIT_HDR:
            if (s_rx_count == LORA_HDR_LEN) {
                uint8_t msg_type    = s_rx_buf[4];
                uint8_t payload_len = get_payload_len(msg_type);
 
                if (payload_len > 0) {
                    /* 固定长度消息 */
                    s_rx_total = LORA_HDR_LEN + payload_len;
                    s_rx_state = RX_PAYLOAD;
                } else if (msg_type == MSG_BS_NEIGHBOR_LIST) {
                    /* 可变长:下一字节是 neighbor_count */
                    s_var_msg_type = msg_type;
                    s_rx_state     = RX_WAIT_VAR_LEN;
                } else {
                    // 打印：未知或不支持的消息类型
                    xil_printf("[lora_msg] unknown/unsupported msg type 0x%02X,drop\r\n",
                               msg_type);
                    rx_reset();
                }
            }
            break;
 
        /* ── 阶段2:接收固定长度 载荷 ─────────────────── */
        case RX_PAYLOAD:
            if (s_rx_count >= s_rx_total) {
                lora_msg_dispatch(s_rx_buf, s_rx_count);
                rx_reset();
            }
            break;
 
        /* ── 阶段3:等待可变长消息的 count 字节 ──────────── */
        case RX_WAIT_VAR_LEN: {
            /* 帧头后第1字节即 neighbor_count */
            uint8_t count      = s_rx_buf[LORA_HDR_LEN];
            uint8_t entry_size = (s_var_msg_type == MSG_BS_NEIGHBOR_LIST)
                                  ? BS_NEIGHBOR_ENTRY_SIZE : 0u;
            uint8_t total_payload = 1u + count * entry_size;
            s_rx_total = LORA_HDR_LEN + total_payload;
            s_rx_state = RX_VAR_PAYLOAD;
 
            /* count=0 的极端情况,帧已完整 */
            if (s_rx_count >= s_rx_total) {
                lora_msg_dispatch(s_rx_buf, s_rx_count);
                rx_reset();
            }
            break;
        }
 
        /* ── 阶段4:接收可变长度剩余 载荷 ─────────────── */
        case RX_VAR_PAYLOAD:
            if (s_rx_count >= s_rx_total) {
                lora_msg_dispatch(s_rx_buf, s_rx_count);
                rx_reset();
            }
            break;
    }
}

void lora_msg_dispatch(const uint8_t *buf, uint8_t len)
{
    if (!buf || len < LORA_HDR_LEN) return;

    const LoraHdr *hdr = (const LoraHdr *)buf;

    /* 只处理发给本机或广播的帧,其余静默丢弃 */
    if (hdr->dst_addr != lora_config.address &&
        hdr->dst_addr != ADDR_BROADCAST) {
        return;
    }

    const uint8_t *payload = buf + LORA_HDR_LEN;
    uint8_t        plen    = len - LORA_HDR_LEN;

    // 打印：收到 LoRa 消息
    xil_printf("[lora_msg] msg received type=0x%02X src=0x%04X len=%d\r\n",
               hdr->msg_type, hdr->src_addr, len);

    switch (hdr->msg_type) {
        case MSG_JOIN_RESPONSE:
            handle_join_response(payload, plen);
            break;
        case MSG_TIME_SYNC:
            handle_time_sync(payload, plen);
            break;
        case MSG_ACOUSTIC_SLOT:
            handle_acoustic_slot(payload, plen);
            break;
        case MSG_BS_NEIGHBOR_LIST:
            handle_neighbor_list(payload, plen);
            break;
        default:
            // 打印：忽略不支持的消息类型
            xil_printf("[lora_msg] ignore unsupported msg type: 0x%02X\r\n", hdr->msg_type);
            break;
    }
}
