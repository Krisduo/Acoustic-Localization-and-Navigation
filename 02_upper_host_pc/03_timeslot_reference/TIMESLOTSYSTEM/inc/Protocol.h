/*
 * Protocol.h - 协议定义头文件
 * 三端（网关/基站/节点）共用，禁止各自单独修改。
 */

#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <cstdint>
#include <vector>

// ================================================================
// 协议常量
// ================================================================
namespace GatewayConfig {

    // 地址
    constexpr uint16_t ADDR_GATEWAY    = 0x0000;
    constexpr uint16_t ADDR_BROADCAST  = 0xFFFF;
    constexpr uint16_t ADDR_BS_START   = 0x0001;
    constexpr uint16_t ADDR_BS_END     = 0x00FF;
    constexpr uint16_t ADDR_NODE_START = 0x0100;
    constexpr uint16_t ADDR_NODE_END   = 0xFFFE;

    // 时隙参数
    constexpr int ACOUSTIC_SLOT_COUNT       = 4;   // 声学时隙总数
    constexpr int ACOUSTIC_SLOT_DURATION_MS = 200;
    constexpr int UWB_SLOT_COUNT            = 40;  // UWB时隙总数
    constexpr int UWB_SLOT_DURATION_MS      = 20;
    constexpr int UWB_SLOT_FIRST            = 0;   // UWB可用起始时隙
    constexpr int SLOT_TIME_SYNC            = 0;    // 时间同步固定时隙

    // 系统参数
    constexpr int BS_GROUP_SIZE          = 4;    // 基站组成员数量（固定）
    constexpr int TIME_SYNC_INTERVAL_SEC = 60;   // 时间同步广播间隔(秒)
    constexpr int HEARTBEAT_INTERVAL_MS  = 60000;// 心跳发送间隔(ms)
    constexpr int HEARTBEAT_TIMEOUT_SEC  = 180;  // 心跳超时(秒)，3个周期
    constexpr int SOUND_SPEED_INTERVAL_SEC = 60;  // 声速广播间隔(秒)
    constexpr int BS_NEIGHBOR_MAX          = 4;   // 基站最大邻居数（上下左右）
    constexpr float SOUND_SPEED_DEFAULT    = 345.0f; // 默认声速(m/s)

    constexpr float SOUND_SPEED_MIN        = 340.0f; // 声速合法下限(m/s)，超出则回退默认值
    constexpr float SOUND_SPEED_MAX        = 360.0f; // 声速合法上限(m/s)，超出则回退默认值
    // 设备类型（入网请求 device_type 字段）
    constexpr uint8_t DEVICE_TYPE_BS   = 0x01;
    constexpr uint8_t DEVICE_TYPE_NODE = 0x02;

    /*
     * SlotDesc - 时隙分配描述符（3字节，网关下发给节点）
     *
     * 节点持有的 UWB 时隙为：
     *   first_slot, first_slot+step, first_slot+2×step, ... (共 count 个)
     *
     * 无公共基站（独占）：first_slot=UWB_SLOT_FIRST, step=1
     * 有公共基站（交替）：step = 共享节点数N，first_slot = UWB_SLOT_FIRST + 节点编号
     */
    struct SlotDesc {
        uint8_t first_slot;  // 起始时隙（>= UWB_SLOT_FIRST）
        uint8_t step;        // 步长（独占=1，共享=N）
        uint8_t count;       // 时隙总数
        bool    is_valid() const { return count > 0 && step > 0; }
    };

} // namespace GatewayConfig

// ================================================================
// 消息类型
// ================================================================
enum class MessageType : uint8_t {
    MSG_JOIN_REQUEST     = 0x01,  // 入网请求        设备 → 网关
    MSG_JOIN_RESPONSE    = 0x02,  // 入网响应        网关 → 设备
    MSG_TIME_SYNC        = 0x03,  // 时间同步广播    网关 → 全网
    MSG_ACOUSTIC_SLOT    = 0x04,  // 声学时隙下发    网关 → 基站
    MSG_UWB_REQUEST      = 0x05,  // UWB定位请求     节点 → 网关（保留）
    MSG_UWB_ALLOC_NODE   = 0x06,  // UWB时隙变更     网关 → 节点
    MSG_COORD_REPORT     = 0x07,  // 坐标上报        节点 → 网关
    MSG_HEARTBEAT        = 0x08,  // 心跳包          设备 → 网关
    MSG_LEAVE_REQUEST    = 0x09,  // 离网请求        设备 → 网关
    MSG_BS_SERVICE_GROUP = 0x0A,  // 基站服务组下发  网关 → 节点
    MSG_BS_NEIGHBOR_LIST = 0x0B,  // 邻居列表下发    网关 → 基站
    MSG_SOUND_MEASURE    = 0x0C,  // 声速测量上报    基站 → 网关
    MSG_SOUND_SPEED      = 0x0D,  // 声速下发        网关 → 节点
    MSG_RAW_TOF          = 0x0E,  // 原始测距上报    节点 → 网关（定位前）
};

// ================================================================
// 设备类型 / 状态
// ================================================================
enum class DeviceType : uint8_t {
    UNKNOWN      = 0,
    BASE_STATION = 1,
    NODE         = 2
};

enum class DeviceStatus : uint8_t {
    OFFLINE  = 0,
    ONLINE   = 1,
    SYNCING  = 2,
    LOCATING = 3
};

// ================================================================
// 设备信息结构（网关侧使用）
// ================================================================
struct BaseStationInfo {
    uint16_t address;
    uint32_t device_id;
    float    x, y, z;          // 固定坐标（由网关预配置）
    uint8_t  acoustic_slot;    // 声学时隙编号（0~9）
    bool     is_online;
    uint32_t last_heartbeat;   // 最近心跳 Unix 秒

    BaseStationInfo()
        : address(0), device_id(0), x(0.f), y(0.f), z(0.f),
          acoustic_slot(0xFF), is_online(false), last_heartbeat(0) {}
};

struct NodeInfo {
    uint16_t address;
    uint32_t device_id;
    float    x, y, z;          // 最新定位坐标
    uint8_t  acoustic_slot;     // ← 新增：该基站对应的声学时隙 (0~9)
    DeviceStatus status;
    uint32_t last_heartbeat;
    std::vector<uint16_t>      bound_bs_list;   // 当前绑定的基站服务组
    GatewayConfig::SlotDesc    uwb_slot_desc;   // 当前时隙分配描述符

    NodeInfo()
        : address(0), device_id(0), x(0.f), y(0.f), z(0.f),acoustic_slot(0xFF),
          status(DeviceStatus::OFFLINE), last_heartbeat(0),
          uwb_slot_desc{0, 0, 0} {}
};

// ================================================================
// LoRa 帧头（5字节，小端）
// ================================================================
constexpr uint8_t LORA_HDR_LEN = 5;

#pragma pack(push, 1)
struct LoraHdr {
    uint16_t dst_addr;
    uint16_t src_addr;
    uint8_t  msg_type;
};
#pragma pack(pop)

// ================================================================
// 各消息载荷结构（小端 LE）
// ================================================================

// 0x01 入网请求（5B）
#pragma pack(push, 1)
struct JoinRequestPayload {
    uint32_t device_id;
    uint8_t  device_type;  // DEVICE_TYPE_BS / DEVICE_TYPE_NODE
};
#pragma pack(pop)

// 0x02 入网响应（2B）
#pragma pack(push, 1)
struct JoinResponsePayload {
    uint8_t result;    // 0x00=成功  0x01=拒绝
    uint8_t reserved;  // 保留
};
#pragma pack(pop)

// 0x03 时间同步（8B）
#pragma pack(push, 1)
struct TimeSyncPayload {
    uint32_t utc_sec;
    uint16_t utc_ms;
    uint16_t utc_us;
};
#pragma pack(pop)

// 0x04 声学时隙下发（1B）
#pragma pack(push, 1)
struct AcousticSlotPayload {
    uint8_t slot_index;  // 0~ACOUSTIC_SLOT_COUNT-1
};
#pragma pack(pop)

/*
 * 0x06 MSG_UWB_ALLOC_NODE / 0x0A MSG_BS_SERVICE_GROUP 载荷
 * 两条消息格式相同，固定长度：
 *
 *   [bs_count   1B]
 *   [addr 2B LE][x 4B][y 4B][z 4B] × BS_GROUP_SIZE   ← 每条12B，固定BS_GROUP_SIZE条
 *   [first_slot 1B][step 1B][count 1B]                ← 时隙描述符
 *
 * 总载荷长度 = 1 + BS_GROUP_SIZE×12 + 3
 *   BS_GROUP_SIZE=4 → 1 + 48 + 3 = 52B
 *
 * 基站条目不足 BS_GROUP_SIZE 条时用零填充。
 * 节点用 bs_count 字段确定有效基站数量。
 */
constexpr uint8_t BS_ENTRY_SIZE        = 15u;  // addr(2)+x(4)+y(4)+z(4)+acoustic_slot(1)
constexpr uint8_t BS_GROUP_PAYLOAD_LEN = 1u + GatewayConfig::BS_GROUP_SIZE * BS_ENTRY_SIZE + 3u;  // 64B

// 0x07 坐标上报（13B，无时间戳）
#pragma pack(push, 1)
struct CoordReportPayload {
    float   x, y, z;  // 坐标（米）
    uint8_t method;   // 0x01=声学  0x02=UWB  0x03=融合
};
#pragma pack(pop)

// 0x08 心跳（1B）
#pragma pack(push, 1)
struct HeartbeatPayload {
    uint8_t status;  // bit0=正常 bit1=电量低 bit2=传感器故障
};
#pragma pack(pop)

// 0x09 离网请求（1B）
#pragma pack(push, 1)
struct LeaveRequestPayload {
    uint8_t reason;  // 0x01=正常关机  0x02=任务完成  0x03=故障
};
#pragma pack(pop)

//0x0B 邻居列表下发（网关 → 基站，入网时下发，可变长）
constexpr uint8_t BS_NEIGHBOR_ENTRY_SIZE = 3u;  // 每条邻居：addr(3B)

//0x0C 声速测量上报（基站 → 网关，可变长）
constexpr uint8_t SOUND_MEASURE_ENTRY_SIZE = 6u;  // 每条：addr(2B)+tof_us(4B)

//0x0D 声速下发（网关 → 节点，可变长）
constexpr uint8_t SOUND_SPEED_ENTRY_SIZE = 6u;  // 每条：addr(2B)+speed(4B)

#pragma pack(push, 1)
struct RawTofPayload {
    uint16_t bs_addr;
    float    tof_ms;
    uint8_t  found_idx;
    uint8_t  valid_mask;
};
#pragma pack(pop)
constexpr uint8_t RAW_TOF_PAYLOAD_LEN = 8u;

#endif // PROTOCOL_H
