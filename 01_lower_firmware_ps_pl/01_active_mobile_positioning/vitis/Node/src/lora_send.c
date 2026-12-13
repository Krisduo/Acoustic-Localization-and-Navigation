/*
 * lora_发送.c - LoRa 帧组装与发送实现
 *
 *
 * 所有函数均按以下步骤执行:
 *   1. 在栈上分配缓冲区
 *   2. lora_build_hdr 写入帧头(5B)
 *   3. memcpy 载荷 结构体到后续字节
 *   4. 调用 Lora_SendData 发出整帧
 *
 */

#include "../inc/lora_send.h"
#include "../inc/lora_control.h"
#include "../inc/protocol.h"

extern XUartPs uart0_ps;
extern XGpioPs xgpio_ps;
extern LoraConfig lora_config;

//
#define LORA_PREFIX_LEN  3u
// 最大单帧缓冲区
#define SEND_BUF_SIZE  64u

/*
 * do_发送
 * 统一发送出口:打印调试信息并调用 Lora_SendData。
 */
static int do_send_to(uint16_t dst, uint8_t *buf, uint8_t frame_len, uint8_t msg_type)
{
    /* 填写路由前缀(目标:网关 0x0000,信道来自配置) */
    buf[0] = (dst >> 8) & 0xFF;
    buf[1] =  dst & 0xFF;
    buf[2] =  17;                           /* 0x17 */
 
    uint8_t total = LORA_PREFIX_LEN + frame_len;
    int sent = Lora_SendData(&uart0_ps, &xgpio_ps, buf, total);
 
    // 打印：LoRa 消息发送结果
    // xil_printf("[lora_send] msg_type=0x%02X  sent=%d/%d\r\n", msg_type, sent, total);
    return sent;

}

static int do_send(uint8_t *buf, uint8_t frame_len, uint8_t msg_type)
{
    return do_send_to(ADDR_GATEWAY, buf, frame_len, msg_type);
}

//固定头字节
uint8_t lora_build_hdr(uint8_t *buf,
                       uint16_t dst,
                       uint16_t src,
                       uint8_t msg_type)
{
    memcpy(buf + 0, &dst, 2);
    memcpy(buf + 2, &src, 2);
    buf[4] = msg_type;

    return LORA_HDR_LEN;
}
/*  入网请求
 * 帧布局(前缀3 + 帧头5 + 载荷5 = 13B 发送总长):
 *   [前缀 3B][dst=ADDR_GATEWAY 2B][src=self_addr 2B][0x01 1B]
 *   [device_id 4B][device_type 1B]
 */
int lora_send_join_request(uint16_t self_addr, uint32_t device_id, uint8_t device_type)
{
    uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_JOIN_REQUEST);

    JoinRequestPayload payload;
    payload.device_id   = device_id;
    payload.device_type = device_type;
    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);

    return do_send(buf, offset, MSG_JOIN_REQUEST);
}

/*  心跳包
 * 帧布局(前缀3 + 帧头5 + 载荷1 = 9B 发送总长):
 *   [前缀 3B][dst=ADDR_GATEWAY 2B][src=self_addr 2B][0x08 1B]
 *   [status 1B]
 */
int lora_send_heartbeat(uint16_t self_addr, uint8_t status)
{
     uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t  offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_HEARTBEAT);
 
    HeartbeatPayload payload;
    payload.status = status;
    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);
 
    return do_send(buf, offset, MSG_HEARTBEAT);
}

/*  离网请求
 * 帧布局(前缀3 + 帧头5 + 载荷1 = 9B 发送总长):
 *   [前缀 3B][dst=ADDR_GATEWAY 2B][src=self_addr 2B][0x09 1B]
 *   [reason 1B]
 */
int lora_send_leave(uint16_t self_addr, uint8_t reason)
{
     uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t  offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_LEAVE_REQUEST);
 
    LeaveRequestPayload payload;
    payload.reason = reason;
    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);
 
    return do_send(buf, offset, MSG_LEAVE_REQUEST);
}

/*  节点坐标上传
  * 帧布局(前缀3 + 帧头5 + 载荷13 = 21B 发送总长):
 *   [前缀 3B][dst=ADDR_GATEWAY 2B][src=self_addr 2B][0x07 1B]
 *   [x 4B][y 4B][z 4B][method 1B]
 */
int lora_send_coord_report(uint16_t self_addr, float x, float y, float z, uint8_t method)
{
    uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t  offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_COORD_REPORT);
 
    CoordReportPayload payload;
    payload.x      = x;
    payload.y      = y;
    payload.z      = z;
    payload.method = method;
    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);
 
    return do_send(buf, offset, MSG_COORD_REPORT);
}

/* ── lora_发送_sound_measure ─────────────────────────────────── */
/*
 * 帧布局(前缀3 + 帧头5 + 1 + count×6 字节):
 *   [前缀 3B][dst=ADDR_GATEWAY 2B][src=self_addr 2B][0x0C 1B]
 *   [neighbor_count 1B]
 *   [addr 2B LE][tof_us 4B] × count
 *
 * 最大 count=4:总帧长 = 3+5+1+4×6 = 33B,在 SEND_BUF_SIZE(32) 内需扩展
 */
int lora_send_sound_measure(uint16_t self_addr, const uint16_t *neighbor_addrs, const uint32_t *tof_us, uint8_t count)
{
    /* 最大载荷:1 + BS_NEIGHBOR_MAX×SOUND_MEASURE_ENTRY_SIZE = 1+4×6 = 25B */
    uint8_t buf[LORA_PREFIX_LEN + LORA_HDR_LEN + 1u +BS_NEIGHBOR_MAX * SOUND_MEASURE_ENTRY_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t  offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_SOUND_MEASURE);

    if (count > BS_NEIGHBOR_MAX) 
    {
        count = BS_NEIGHBOR_MAX;        
    }
        
    frame[offset++] = count;

    for (uint8_t i = 0; i < count; i++) {
        /* addr 2B LE */
        frame[offset++] = neighbor_addrs[i] & 0xFF;
        frame[offset++] = (neighbor_addrs[i] >> 8) & 0xFF;
        /* tof_us 4B LE */
        uint32_t t = tof_us[i];
        frame[offset++] = t & 0xFF;
        frame[offset++] = (t >>  8) & 0xFF;
        frame[offset++] = (t >> 16) & 0xFF;
        frame[offset++] = (t >> 24) & 0xFF;
    }

    return do_send(buf, offset, MSG_SOUND_MEASURE);
}

int lora_send_raw_tof(uint16_t self_addr, uint16_t bs_addr, float tof_ms,
                      uint8_t found_idx, uint8_t valid_mask)
{
    uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t offset = lora_build_hdr(frame, ADDR_GATEWAY, self_addr, MSG_RAW_TOF);

    RawTofPayload payload;
    payload.bs_addr    = bs_addr;
    payload.tof_ms     = tof_ms;
    payload.found_idx  = found_idx;
    payload.valid_mask = valid_mask;
    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);

    return do_send(buf, offset, MSG_RAW_TOF);
}

int lora_send_imu_report(uint16_t self_addr, const ImuReportPayload *imu)
{
    if (!imu) return 0;

    uint8_t buf[SEND_BUF_SIZE];
    uint8_t *frame  = buf + LORA_PREFIX_LEN;
    uint8_t offset = lora_build_hdr(frame, ADDR_BROADCAST, self_addr, MSG_IMU_REPORT);

    ImuReportPayload payload;
    payload.ts_ms = imu->ts_ms;
    payload.ax    = imu->ax;
    payload.ay    = imu->ay;
    payload.az    = imu->az;
    payload.gx    = imu->gx;
    payload.gy    = imu->gy;
    payload.gz    = imu->gz;
    payload.vx    = imu->vx;
    payload.vy    = imu->vy;

    memcpy(frame + offset, &payload, sizeof(payload));
    offset += sizeof(payload);

    return do_send_to(ADDR_BROADCAST, buf, offset, MSG_IMU_REPORT);
}
