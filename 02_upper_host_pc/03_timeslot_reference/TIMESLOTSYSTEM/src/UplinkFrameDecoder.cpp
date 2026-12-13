#include "UplinkFrameDecoder.h"
#include "Protocol.h"

namespace {

int payload_length(const std::vector<uint8_t>& bytes)
{
    switch (static_cast<MessageType>(bytes[4])) {
        case MessageType::MSG_JOIN_REQUEST: return sizeof(JoinRequestPayload);
        case MessageType::MSG_COORD_REPORT: return sizeof(CoordReportPayload);
        case MessageType::MSG_HEARTBEAT: return sizeof(HeartbeatPayload);
        case MessageType::MSG_LEAVE_REQUEST: return sizeof(LeaveRequestPayload);
        case MessageType::MSG_RAW_TOF: return sizeof(RawTofPayload);
        case MessageType::MSG_SOUND_MEASURE:
            if (bytes.size() <= LORA_HDR_LEN) return 0;
            if (bytes[LORA_HDR_LEN] > GatewayConfig::BS_NEIGHBOR_MAX) return -1;
            return 1 + bytes[LORA_HDR_LEN] * SOUND_MEASURE_ENTRY_SIZE;
        default: return -1;
    }
}

bool valid_address(const std::vector<uint8_t>& bytes)
{
    const uint16_t dst = uint16_t(bytes[0]) | (uint16_t(bytes[1]) << 8);
    const uint16_t src = uint16_t(bytes[2]) | (uint16_t(bytes[3]) << 8);
    return (dst == GatewayConfig::ADDR_GATEWAY ||
            dst == GatewayConfig::ADDR_BROADCAST) &&
           src >= GatewayConfig::ADDR_BS_START &&
           src <= GatewayConfig::ADDR_NODE_END;
}

} // namespace

std::vector<std::vector<uint8_t>> UplinkFrameDecoder::Feed(
    const uint8_t* data, size_t size)
{
    pending_.insert(pending_.end(), data, data + size);
    std::vector<std::vector<uint8_t>> frames;

    while (pending_.size() >= LORA_HDR_LEN) {
        if (!valid_address(pending_)) {
            pending_.erase(pending_.begin());
            continue;
        }
        const int payload_len = payload_length(pending_);
        if (payload_len < 0) {
            pending_.erase(pending_.begin());
            continue;
        }
        if (payload_len == 0 ||
            pending_.size() < LORA_HDR_LEN + static_cast<size_t>(payload_len))
            break;

        const size_t frame_len = LORA_HDR_LEN + static_cast<size_t>(payload_len);
        frames.emplace_back(pending_.begin(), pending_.begin() + frame_len);
        pending_.erase(pending_.begin(), pending_.begin() + frame_len);
    }
    return frames;
}
