/*
 * lora_msg.c - LoRa 消息接收与分发实现(节点)
 */

#include "../inc/lora_msg.h"
#include "../inc/join_fsm.h"
#include "../inc/bs_group.h"
#include "../inc/protocol.h"
#include "../inc/lora_control.h"
#include "../inc/sound_speed.h"


extern LoraConfig lora_config;


//接收缓冲区大小
#define RX_BUF_SIZE  128u

// 帧接收状态机 
typedef enum {
    RX_WAIT_HDR = 0,   /* 等待并接收5字节帧头   */
    RX_PAYLOAD  = 1,    /* 接收固定长度 payload  */
    RX_WAIT_VAR_LEN = 2,   /* 等待可变长消息的 bs_count 字节 */
    RX_VAR_PAYLOAD  = 3
} RxState;

/* ================================================================
 * 固定载荷长度表(所有消息类型均在此表中)
 * ================================================================ */
static const struct {
    uint8_t msg_type;
    uint8_t payload_len;
} s_fixed_len[] = {
    { MSG_JOIN_RESPONSE,    sizeof(JoinResponsePayload) },  /*  2B */
    { MSG_TIME_SYNC,        sizeof(TimeSyncPayload)     },  /*  8B */
    { MSG_UWB_ALLOC_NODE,   BS_GROUP_PAYLOAD_LEN        },  /* 61B */
    { MSG_BS_SERVICE_GROUP, BS_GROUP_PAYLOAD_LEN        },  /* 61B */
};
#define FIXED_TABLE_SIZE \
    (sizeof(s_fixed_len) / sizeof(s_fixed_len[0]))

/* ================================================================
 * 模块内部状态
 * ================================================================ */
static RxState  s_rx_state = RX_WAIT_HDR;
static uint8_t  s_rx_buf[RX_BUF_SIZE];
static uint8_t  s_rx_count = 0;   /* 已接收字节数   */
static uint8_t  s_rx_total = 0;   /* 本帧预期总长度 */
static uint8_t  s_var_msg_type = 0; 

/* ================================================================
 * 内部辅助函数
 * ================================================================ */

/* 查固定长度表；找不到返回 0 */
static uint8_t get_payload_len(uint8_t msg_type)
{
    for (uint8_t i = 0; i < FIXED_TABLE_SIZE; i++) 
    {
        if (s_fixed_len[i].msg_type == msg_type) 
        {
            return s_fixed_len[i].payload_len;
        }
    }
    return 0;
}

//声速接收字符串计算
static uint8_t calc_sound_speed_len(uint8_t bs_count)
{
    return 1u + bs_count * SOUND_SPEED_ENTRY_SIZE;
}

/* 重置状态机,等待下一帧 */
static void rx_reset(void)
{
    s_rx_state = RX_WAIT_HDR;
    s_rx_count = 0;
    s_rx_total = 0;
}

/* ================================================================
 * 各消息处理函数(内部 static)
 * ================================================================ */

/* 0x02 入网响应 */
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

/* 0x03 时间同步广播 */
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

/*
 * 0x06 UWB 时隙分配
 * bs组变化时网关主动下发,节点直接替换本地服务组。
 * 格式与 BS_SERVICE_GROUP 相同,复用 bs_group_parse。
 */
static void handle_uwb_alloc(const uint8_t *payload, uint8_t plen)
{
    if (plen < BS_GROUP_PAYLOAD_LEN) {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] UWB_ALLOC_NODE payload too short: %d\r\n", plen);
        return;
    }
    // 打印：消息中的基站数量
    xil_printf("[lora_msg] UWB_ALLOC_NODE bs_count=%d\r\n", payload[0]);
    bs_group_parse(payload, plen);
}

/*
 * 0x0A bs服务组下发
 * 入网流程末尾由网关下发,通知 join_fsm 完成入网并初始化 slot_ctrl。
 */
static void handle_bs_service_group(const uint8_t *payload, uint8_t plen)
{
    if (plen < BS_GROUP_PAYLOAD_LEN) 
    {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] BS_SERVICE_GROUP payload too short: %d\r\n", plen);
        return;
    }
    // 打印：消息中的基站数量
    xil_printf("[lora_msg] BS_SERVICE_GROUP bs_count=%d\r\n", payload[0]);
    join_fsm_on_bs_group(payload, plen);
}

/* 0x0D 声速下发 */
static void handle_sound_speed(const uint8_t *payload, uint8_t plen)
{
    if (plen < 1) {
        // 打印：载荷长度不足
        xil_printf("[lora_msg] SOUND_SPEED payload too short: %d\r\n", plen);
        return;
    }
    sound_speed_update(payload, plen);
}

/* ================================================================
 * 公共接口实现
 * ================================================================ */

void lora_msg_init(void)
{
    rx_reset();
    // 打印：模块初始化完成
    xil_printf("[lora_msg] init done(node)\r\n");
}

/*
 * lora_msg_feed_byte
 *
 * 状态机转移:
 *   RX_WAIT_HDR:收满5字节帧头后查表得 载荷_len
 *     - 载荷_len > 0:进入 RX_PAYLOAD
 *     - 载荷_len = 0:未知类型,丢弃
 *   RX_PAYLOAD:收满后分发,重置
 */
void lora_msg_feed_byte(uint8_t byte)
{
    if (s_rx_count >= RX_BUF_SIZE) {
        // 打印：接收缓冲区溢出，重置
        xil_printf("[lora_msg] rx buffer overflow, reset\r\n");
        rx_reset();
    }

    s_rx_buf[s_rx_count++] = byte;

    switch (s_rx_state) {

        case RX_WAIT_HDR:
            if (s_rx_count == LORA_HDR_LEN) {
                uint8_t msg_type    = s_rx_buf[4];
                uint8_t payload_len = get_payload_len(msg_type);

                if (payload_len > 0) {
                    s_rx_total = LORA_HDR_LEN + payload_len;
                    s_rx_state = RX_PAYLOAD;
                } else if (msg_type == MSG_SOUND_SPEED) {
                    /* 可变长:下一字节是 bs_count */
                    s_var_msg_type = msg_type;
                    s_rx_state     = RX_WAIT_VAR_LEN;
                } else {
                    // 打印：未知消息类型
                    xil_printf("[lora_msg] unknown msg type 0x%02X,drop\r\n", msg_type);
                    rx_reset();
                }
            }
            break;

        case RX_PAYLOAD:
            if (s_rx_count >= s_rx_total) {
                lora_msg_dispatch(s_rx_buf, s_rx_count);
                rx_reset();
            }
            break;

        case RX_WAIT_VAR_LEN: 
        {
            /* 帧头后第1字节 = bs_count,据此计算总长 */
            uint8_t bs_count = s_rx_buf[LORA_HDR_LEN];
            uint8_t total_payload = calc_sound_speed_len(bs_count);
            s_rx_total = LORA_HDR_LEN + total_payload;
            s_rx_state = RX_VAR_PAYLOAD;
            if (s_rx_count >= s_rx_total) 
            {
                lora_msg_dispatch(s_rx_buf, s_rx_count);
                rx_reset();
            }
            break;
        }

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
    if (hdr->dst_addr != lora_config.address && hdr->dst_addr != ADDR_BROADCAST) 
    {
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
        case MSG_UWB_ALLOC_NODE:
            handle_uwb_alloc(payload, plen);
            break;
        case MSG_BS_SERVICE_GROUP:
            handle_bs_service_group(payload, plen);
            break;
        case MSG_SOUND_SPEED:
            handle_sound_speed(payload, plen);
            break;
        default:
            // 打印：忽略不支持的消息类型
            xil_printf("[lora_msg] ignore unsupported msg type: 0x%02X\r\n", hdr->msg_type);
            break;
    }
}
