/*
 * protocol.h - 嵌入式通信协议定义和系统参数配置
 */

#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>

/* ================================================================
 * PART 1 - PROTOCOL
 * 与上位机 Protocol.h 保持一致，各端单独包含本文件。
 * ================================================================ */

/* 地址常量 */
#define ADDR_GATEWAY     ((uint16_t)0x0000)  /* 网关固定地址 */
#define ADDR_BROADCAST   ((uint16_t)0xFFFF)  /* 广播地址 */
#define ADDR_BS_START    ((uint16_t)0x0001)  /* 基站地址起始 */
#define ADDR_BS_END      ((uint16_t)0x00FF)  /* 基站地址结束 */
#define ADDR_NODE_START  ((uint16_t)0x0100)  /* 节点地址起始 */
#define ADDR_NODE_END    ((uint16_t)0xFFFE)  /* 节点地址结束 */

/* 时隙常量 */
#define ACOUSTIC_SLOT_COUNT       4     /* 超声时隙总数 */
#define ACOUSTIC_SLOT_DURATION_MS 200   /* 超声时隙粒度(ms) */
#define UWB_SLOT_COUNT            40   /* UWB 时隙总数，编号 0~99 */
#define UWB_SLOT_DURATION_MS      20    /* UWB 时隙粒度(ms) */
#define UWB_PER_ACOUSTIC          (UWB_SLOT_COUNT / ACOUSTIC_SLOT_COUNT) /* 每个超声时隙包含的 UWB 时隙数 */
#define SLOT_TIME_SYNC            0     /* 时间同步固定时隙编号 */
#define UWB_SLOT_FIRST            0     /* 可用 UWB 时隙起始编号 */
#define UWB_SLOT_USABLE           40   /* 可用 UWB 时隙数量 */

/* 系统参数 */
#define TIME_SYNC_INTERVAL_SEC  60      /* 时间同步广播间隔(s) */
#define HEARTBEAT_TIMEOUT_SEC   180     /* 心跳超时时间，3 个心跳周期 */
#define HEARTBEAT_INTERVAL_MS   60000U  /* 心跳发送间隔(ms) */
#define BS_GROUP_SIZE           4       /* 基站服务组成员数 */

/* 设备类型标识 */
#define DEVICE_TYPE_BS    ((uint8_t)0x01)
#define DEVICE_TYPE_NODE  ((uint8_t)0x02)

/* 消息类型编码 */
typedef enum {
    MSG_JOIN_REQUEST     = 0x01,  /* 入网请求：设备 -> 网关 */
    MSG_JOIN_RESPONSE    = 0x02,  /* 入网响应：网关 -> 设备 */
    MSG_TIME_SYNC        = 0x03,  /* 时间同步广播：网关 -> 全网 */
    MSG_ACOUSTIC_SLOT    = 0x04,  /* 超声时隙下发：网关 -> 基站 */
    MSG_UWB_REQUEST      = 0x05,  /* UWB 定位请求：节点 -> 网关，保留 */
    MSG_UWB_ALLOC_NODE   = 0x06,  /* UWB 时隙分配：网关 -> 节点 */
    MSG_COORD_REPORT     = 0x07,  /* 坐标上报：节点 -> 网关 */
    MSG_HEARTBEAT        = 0x08,  /* 心跳：设备 -> 网关 */
    MSG_LEAVE_REQUEST    = 0x09,  /* 离网请求：设备 -> 网关 */
    MSG_BS_SERVICE_GROUP = 0x0A,  /* 基站服务组下发：网关 -> 节点 */
    MSG_BS_NEIGHBOR_LIST = 0x0B,  /* 邻居列表下发：网关 -> 基站 */
    MSG_SOUND_MEASURE    = 0x0C,  /* 声速测量上报：基站 -> 网关 */
    MSG_SOUND_SPEED      = 0x0D,  /* 声速下发：网关 -> 节点 */
    MSG_RAW_TOF          = 0x0E,  /* 原始测距上报：节点 -> 网关 */
    MSG_IMU_REPORT       = 0x0F,  /* IMU 上报：节点 -> 广播/网关 */
} MessageType;

/* 设备类型枚举 */
typedef enum {
    DEVICE_UNKNOWN      = 0,
    DEVICE_BASE_STATION = 1,
    DEVICE_NODE         = 2
} DeviceType;

/* 设备状态枚举 */
typedef enum {
    DEV_STATUS_OFFLINE  = 0,
    DEV_STATUS_ONLINE   = 1,
    DEV_STATUS_SYNCING  = 2,  /* 入网同步阶段 */
    DEV_STATUS_LOCATING = 3   /* 定位阶段 */
} DeviceStatus;

/*
 * LoRa 帧头
 *
 * 所有帧统一格式：
 *   [dst_addr 2B LE][src_addr 2B LE][msg_type 1B][载荷 ...]
 *
 * LORA_HDR_LEN = 5
 */
#define LORA_HDR_LEN  5u

#pragma pack(push, 1)
typedef struct {
    uint16_t dst_addr;  /* 目标地址，小端 */
    uint16_t src_addr;  /* 源地址，小端 */
    uint8_t  msg_type;  /* 消息类型 */
} LoraHdr;
#pragma pack(pop)

/* 各消息载荷结构体，全部 packed，小端 */

/* 0x01 入网请求载荷：设备 -> 网关 */
#pragma pack(push, 1)
typedef struct {
    uint32_t device_id;    /* 预设设备 ID */
    uint8_t  device_type;  /* DEVICE_TYPE_BS / DEVICE_TYPE_NODE */
} JoinRequestPayload;
#pragma pack(pop)

/* 0x02 入网响应载荷：网关 -> 设备 */
#pragma pack(push, 1)
typedef struct {
    uint8_t result;    /* 0x00=成功  0x01=拒绝 */
    uint8_t reserved;  /* 保留字段，节点填 0 */
} JoinResponsePayload;
#pragma pack(pop)

/* 0x03 时间同步载荷：网关 -> 全网 */
#pragma pack(push, 1)
typedef struct {
    uint32_t utc_sec;  /* UTC 秒 */
    uint16_t utc_ms;   /* 毫秒部分，0~999 */
    uint16_t utc_us;   /* 微秒部分，0~999 */
} TimeSyncPayload;
#pragma pack(pop)

/* 0x04 超声时隙下发载荷：网关 -> 基站 */
#pragma pack(push, 1)
typedef struct {
    uint8_t slot_index;    /* 分配给基站的超声时隙编号 */
} AcousticSlotPayload;
#pragma pack(pop)

/*
 * 0x06 MSG_UWB_ALLOC_NODE / 0x0A MSG_BS_SERVICE_GROUP 载荷
 */
#define BS_ENTRY_SIZE          15u   /* 单条基站条目字节数：addr+x+y+z+acoustic_slot */
#define BS_GROUP_PAYLOAD_LEN   (1u + BS_GROUP_SIZE * BS_ENTRY_SIZE + 3u)  /* 固定 64B */

/* 0x07 坐标上报载荷：节点 -> 网关 */
#pragma pack(push, 1)
typedef struct {
    float    x;        /* X 坐标(m) */
    float    y;        /* Y 坐标(m) */
    float    z;        /* Z 坐标(m) */
    uint8_t  method;   /* 0x01=超声  0x02=UWB  0x03=融合 */
} CoordReportPayload;
#pragma pack(pop)

/* 0x08 心跳载荷：设备 -> 网关 */
#pragma pack(push, 1)
typedef struct {
    uint8_t status;    /* bit0=正常  bit1=电量低  bit2=故障 */
} HeartbeatPayload;
#pragma pack(pop)

/* 0x09 离网请求载荷：设备 -> 网关 */
#pragma pack(push, 1)
typedef struct {
    uint8_t reason;    /* 0x01=正常关机  0x02=任务完成  0x03=故障 */
} LeaveRequestPayload;
#pragma pack(pop)

/* 声速自校准相关常量 */
#define SOUND_SPEED_INTERVAL_SEC  60      /* 声速广播间隔(s) */
#define BS_NEIGHBOR_MAX           4u      /* 基站最大邻居数 */
#define SOUND_SPEED_DEFAULT       345.5f  /* 默认声速(m/s) */
#define BS_NEIGHBOR_ENTRY_SIZE    3u      /* 邻居条目：addr(2B)+slot(1B) */
#define SOUND_MEASURE_ENTRY_SIZE  6u      /* 测量条目：addr(2B)+tof(4B) */
#define SOUND_SPEED_ENTRY_SIZE    6u      /* 声速条目：addr(2B)+speed(4B) */

#pragma pack(push, 1)
typedef struct {
    uint16_t bs_addr;      /* 发送基站地址 */
    float    tof_ms;       /* 飞行时间(ms) */
    uint8_t  found_idx;    /* bs_group 编号，0xFF=未知基站 */
    uint8_t  valid_mask;   /* 当前有效基站位掩码 */
} RawTofPayload;           /* 8B */
#pragma pack(pop)
#define RAW_TOF_PAYLOAD_LEN  8u

/* 0x0F IMU report payload */
#pragma pack(push, 1)
typedef struct {
    uint32_t ts_ms;
    float    ax;
    float    ay;
    float    az;
    float    gx;
    float    gy;
    float    gz;
    float    vx;
    float    vy;
} ImuReportPayload;
#pragma pack(pop)
#define IMU_REPORT_PAYLOAD_LEN 36u

#endif
