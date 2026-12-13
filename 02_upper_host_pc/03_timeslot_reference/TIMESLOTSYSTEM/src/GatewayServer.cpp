/*
 * GatewayServer.cpp - 网关服务器类实现
 */

#include "GatewayServer.h"
#include <iostream>
#include <thread>
#include <chrono>
#include <cstring>
#include <ctime>
#include <iomanip>
#include <cmath>
#include <algorithm>
#include <iterator>

using namespace GatewayConfig;

// ================================================================
// 构造 / 析构
// ================================================================
GatewayServer::GatewayServer(const std::string& lora_ip, uint16_t lora_port)
    : running_(false)
{
    resource_manager_ = std::make_unique<GatewayResource>();
    lora_manager_     = std::make_unique<LoRaManager>(lora_ip, lora_port);
}

GatewayServer::~GatewayServer()
{
    Stop();
}

// ================================================================
// 生命周期
// ================================================================
bool GatewayServer::Start()
{
    //测试发送给前端监控
    InitMonitorServer();

    if (!lora_manager_->Connect()) {
        std::cerr << "[服务器] LoRa 连接失败" << std::endl;
        return false;
    }

    running_ = true;
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        tx_running_ = true;
    }
    transmit_thread_ = std::thread(&GatewayServer::TransmitThreadFunc, this);

    lora_manager_->SetReceiveCallback(
        [this](const std::vector<uint8_t>& data) {
            OnDataReceived(data);
        });
    lora_manager_->StartReceiving();

    scheduler_thread_ = std::thread(&GatewayServer::SchedulerThreadFunc, this);

    std::cout << "[服务器] 启动成功" << std::endl;
    return true;
}

void GatewayServer::Stop()
{
    running_ = false;
    if (scheduler_thread_.joinable())
        scheduler_thread_.join();
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        tx_running_ = false;
        tx_queue_.clear();
    }
    tx_changed_.notify_all();
    if (transmit_thread_.joinable())
        transmit_thread_.join();
    lora_manager_->Disconnect();
    std::cout << "[服务器] 已停止" << std::endl;
}

// ================================================================
// LoRa 数据接收入口
// 帧格式（小端）：[dst 2B][src 2B][msg_type 1B][payload]
// ================================================================
void GatewayServer::OnDataReceived(const std::vector<uint8_t>& data)
{
    //测试接收数据转发给前端监控
    ForwardToMonitor(data);


    if (data.size() < LORA_HDR_LEN) return;

    uint16_t dst      = static_cast<uint16_t>(data[0]) | (static_cast<uint16_t>(data[1]) << 8 );
    uint16_t src      = static_cast<uint16_t>(data[2]) | (static_cast<uint16_t>(data[3]) << 8 );
    uint8_t  msg_type = data[4];

    // 只处理发给网关或广播的帧
    if (dst != ADDR_GATEWAY && dst != ADDR_BROADCAST) return;

    std::vector<uint8_t> payload(data.begin() + LORA_HDR_LEN, data.end());

    switch (static_cast<MessageType>(msg_type)) {
        case MessageType::MSG_JOIN_REQUEST:
            HandleJoinRequest(src, payload);
            break;
        case MessageType::MSG_COORD_REPORT:
            HandleCoordReport(src, payload);
            break;
        case MessageType::MSG_HEARTBEAT:
            HandleHeartbeat(src, payload);
            break;
        case MessageType::MSG_LEAVE_REQUEST:
            HandleLeaveRequest(src, payload);
            break;
        case MessageType::MSG_SOUND_MEASURE:
            HandleSoundMeasure(src, payload);
            break;
        case MessageType::MSG_RAW_TOF:
            HandleRawTof(src, payload);
            break;
        default:
            std::cerr << "[数据接收] 未知消息类型 0x" << std::hex << (int)msg_type << std::dec << std::endl;
            break;
    }
}

// ================================================================
// 入网请求处理
// 载荷：[device_id 4B LE][device_type 1B]
// ================================================================
void GatewayServer::HandleJoinRequest(uint16_t src,
                                       const std::vector<uint8_t>& payload)
{
    if (payload.size() < sizeof(JoinRequestPayload)) return;

    uint32_t device_id =
        static_cast<uint32_t>(payload[0])        |
        (static_cast<uint32_t>(payload[1]) <<  8) |
        (static_cast<uint32_t>(payload[2]) << 16) |
        (static_cast<uint32_t>(payload[3]) << 24);
    uint8_t device_type = payload[4];

    if (device_type == DEVICE_TYPE_BS) 
    {
        // ── 基站入网 ────────────────────────────────────────
        const uint64_t generation = BeginBaseStationJoin(src);
        uint8_t acoustic_slot = resource_manager_->RegisterBaseStation(src, device_id);
        if (acoustic_slot == 0xFF) {
            SendJoinResponse(src, false);
            return;
        }
        auto neighbors = resource_manager_->GetNeighbors(src);
        QueueBaseStationJoin(src, generation, acoustic_slot, neighbors);

    } else if (device_type == DEVICE_TYPE_NODE) {
        // ── 节点入网 ────────────────────────────────────────
        const uint64_t generation = BeginNodeJoin(src);
        resource_manager_->RegisterNode(src, device_id);

        // 两种目标固件的首次坐标固定为 (1,1,0)。先安排服务组，
        // 即使这次坐标上报丢失，节点也能走完 WAIT_BS_GROUP。
        std::vector<uint16_t> bs_group;
        SlotDesc slot_desc{0, 0, 0};
        NodeInfo* node = resource_manager_->GetNode(src);
        if (node && node->uwb_slot_desc.is_valid() &&
            !node->bound_bs_list.empty()) {
            const auto online_bs = resource_manager_->GetAllOnlineBaseStationAddrs();
            bool all_online = true;
            for (uint16_t bs_addr : node->bound_bs_list) {
                if (std::find(online_bs.begin(), online_bs.end(), bs_addr) == online_bs.end()) {
                    all_online = false;
                    break;
                }
            }
            if (all_online) {
                bs_group = node->bound_bs_list;
                slot_desc = node->uwb_slot_desc;
            }
        }
        if (bs_group.empty()) {
            bs_group = resource_manager_->SelectOptimalBSGroup(1.0f, 1.0f, 0.0f);
            if (!bs_group.empty()) {
                auto competitors = resource_manager_->GetCompetingNodeAddrs(src, bs_group);
                slot_desc = resource_manager_->AllocateUWBSlots(src, bs_group);
                if (slot_desc.is_valid()) {
                    resource_manager_->BindNodeBsGroup(src, bs_group);
                    RefreshCompetitorAllocations(competitors);
                }
            }
        }
        QueueNodeJoin(src, generation, bs_group, slot_desc);
        std::cout << "[入网] 节点 0x" << std::hex << src << std::dec
                  << " 开始第 " << generation << " 轮入网"
                  << (slot_desc.is_valid() ? "，服务组已排队" : "，等待可用基站")
                  << std::endl;
    } else {
        std::cerr << "[入网] 未知设备类型 0x" << std::hex
                  << (int)device_type << std::dec << std::endl;
    }
}

// ================================================================
// 心跳处理
// ================================================================
void GatewayServer::HandleHeartbeat(uint16_t src,
                                     const std::vector<uint8_t>& /*payload*/)
{
    resource_manager_->UpdateHeartbeat(src);
}

// ================================================================
// 坐标上报处理
// 载荷：[x 4B LE][y 4B LE][z 4B LE][method 1B]（无时间戳）
//
// 策略（懒更新）：
//   初始入网：分配基站组和时隙，下发 MSG_BS_SERVICE_GROUP
//   后续上报：重算基站组，无变化则静默，有变化则重新分配并下发 MSG_UWB_ALLOC_NODE
// ================================================================
void GatewayServer::HandleCoordReport(uint16_t src,
                                       const std::vector<uint8_t>& payload)
{
    if (payload.size() < sizeof(CoordReportPayload)) return;

    float x, y, z;
    std::memcpy(&x, payload.data() + 0, 4);
    std::memcpy(&y, payload.data() + 4, 4);
    std::memcpy(&z, payload.data() + 8, 4);

    // 更新节点坐标
    NodeInfo* node = resource_manager_->GetNode(src);
    if (!node) 
    {
        std::cerr << "[坐标上报] 未知节点 0x" << std::hex << src << std::dec << std::endl;
        return;
    }
    node->x = x;
    node->y = y;
    node->z = z;

    std::cout << "[坐标上报] 节点 0x" << std::hex << src << std::dec
              << " (" << x << "," << y << "," << z << ")" << std::endl;

    // ── 初始入网阶段 ────────────────────────────────────────
    JoinPhase phase = JoinPhase::WAIT_INIT_LOC;
    uint64_t generation = 0;
    bool joining = false;
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        auto it = join_phase_map_.find(src);
        if (it != join_phase_map_.end()) {
            joining = true;
            phase = it->second;
            generation = join_generation_[src];
        }
    }
    if (joining && phase == JoinPhase::WAIT_GROUP_SENT)
        return;  // 初始服务组已排队；保存坐标即可，避免重复分配时隙
    if (joining && phase == JoinPhase::WAIT_INIT_LOC)
    {
        auto bs_group = resource_manager_->SelectOptimalBSGroup(x, y, z);
        if (bs_group.empty()) {
            std::cerr << "[入网] 节点 0x" << std::hex << src << std::dec
                      << " 无可用基站" << std::endl;
            return;
        }

        auto competitors = resource_manager_->GetCompetingNodeAddrs(src, bs_group);
        auto slot_desc = resource_manager_->AllocateUWBSlots(src, bs_group);
        if (!slot_desc.is_valid()) {
            std::cerr << "[入网] 节点 0x" << std::hex << src << std::dec
                      << " 时隙分配失败" << std::endl;
            return;
        }

        resource_manager_->BindNodeBsGroup(src, bs_group);
        RefreshCompetitorAllocations(competitors);
        QueueJoinGroup(src, generation, bs_group, slot_desc);
        return;
    }

    // ── 正常上报：更新基站组 ──────────────────────────────
    auto new_bs_group = resource_manager_->SelectOptimalBSGroup(x, y, z);
    if (new_bs_group.empty()) return;

    if (!resource_manager_->IsBsGroupChanged(src, new_bs_group)) return;

    std::cout << "[更新] 节点 0x" << std::hex << src << std::dec
              << " 基站组变化，重新分配" << std::endl;

    auto competitors = resource_manager_->GetCompetingNodeAddrs(src, new_bs_group);
    auto new_slot_desc = resource_manager_->AllocateUWBSlots(src, new_bs_group);
    if (!new_slot_desc.is_valid()) {
        std::cerr << "[更新] 节点 0x" << std::hex << src << std::dec
                  << " 时隙分配失败，保持原基站组" << std::endl;
        return;
    }

    resource_manager_->BindNodeBsGroup(src, new_bs_group);
    RefreshCompetitorAllocations(competitors);
    SendUWBAllocUpdate(src, new_bs_group, new_slot_desc);
}

// ================================================================
// 离网处理
// ================================================================
void GatewayServer::HandleLeaveRequest(uint16_t src,
                                        const std::vector<uint8_t>& /*payload*/)
{
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        ++join_generation_[src];
        join_phase_map_.erase(src);
        tx_queue_.erase(std::remove_if(tx_queue_.begin(), tx_queue_.end(),
            [src](const PendingFrame& job) { return job.dst == src; }),
            tx_queue_.end());
        if (active_join_addr_ == src) {
            active_join_addr_ = 0;
            active_join_generation_ = 0;
        }
    }
    tx_changed_.notify_one();
    resource_manager_->HandleDeviceOffline(src);
    std::cout << "[离网] 设备 0x" << std::hex << src << std::dec << std::endl;
}

// ================================================================
// 发送封装：所有下行先入队；物理发送仅由 TransmitThreadFunc 执行。
// ================================================================
void GatewayServer::SendFrame(uint16_t dst,
                                MessageType type,
                                const std::vector<uint8_t>& payload)
{
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        if (!tx_running_) return;
        // A delayed periodic broadcast carries the current timestamp when
        // transmitted. Keep only one pending broadcast instead of replaying
        // every missed 60-second tick after the sender becomes available.
        if (dst == ADDR_BROADCAST && type == MessageType::MSG_TIME_SYNC &&
            std::any_of(tx_queue_.begin(), tx_queue_.end(),
                [](const PendingFrame& job) {
                    return job.dst == ADDR_BROADCAST &&
                           job.type == MessageType::MSG_TIME_SYNC;
                }))
            return;
        tx_queue_.push_back({dst, type, payload, 0, false});
    }
    tx_changed_.notify_one();
}

void GatewayServer::TransmitThreadFunc()
{
    using namespace std::chrono;
    auto next_send = steady_clock::time_point::min();
    while (true) {
        PendingFrame job;
        {
            std::unique_lock<std::mutex> lock(tx_mutex_);
            tx_changed_.wait(lock, [this] {
                return !tx_running_ || !tx_queue_.empty();
            });
            if (!tx_running_) return;
            if (steady_clock::now() < next_send) {
                tx_changed_.wait_until(lock, next_send);
                continue; // A new join may have replaced the queued old frame.
            }
            job = std::move(tx_queue_.front());
            tx_queue_.pop_front();
            if (job.generation != 0 &&
                join_generation_[job.dst] != job.generation)
                continue;
            if (job.generation != 0 && active_join_addr_ == 0) {
                active_join_addr_ = job.dst;
                active_join_generation_ = job.generation;
            }
        }

        if (job.type == MessageType::MSG_TIME_SYNC) {
            const uint64_t us_total = static_cast<uint64_t>(
                duration_cast<microseconds>(system_clock::now().time_since_epoch()).count());
            const uint32_t sec = static_cast<uint32_t>(us_total / 1000000ULL);
            const uint16_t ms = static_cast<uint16_t>((us_total % 1000000ULL) / 1000ULL);
            const uint16_t us = static_cast<uint16_t>(us_total % 1000ULL);
            job.payload = {
                uint8_t(sec), uint8_t(sec >> 8), uint8_t(sec >> 16), uint8_t(sec >> 24),
                uint8_t(ms), uint8_t(ms >> 8), uint8_t(us), uint8_t(us >> 8)
            };
        }

        std::vector<uint8_t> frame;
        frame.reserve(LORA_HDR_LEN + job.payload.size());
        frame.push_back(uint8_t(job.dst));
        frame.push_back(uint8_t(job.dst >> 8));
        frame.push_back(uint8_t(ADDR_GATEWAY));
        frame.push_back(uint8_t(ADDR_GATEWAY >> 8));
        frame.push_back(static_cast<uint8_t>(job.type));
        frame.insert(frame.end(), job.payload.begin(), job.payload.end());

        const bool sent = job.dst == ADDR_BROADCAST
            ? lora_manager_->SendBroadcast(frame)
            : lora_manager_->SendUnicast16(job.dst, frame);
        next_send = steady_clock::now() + milliseconds(4300);
        if (!sent) {
            std::cerr << "[下发失败] 目标 0x" << std::hex << job.dst
                      << " 类型 0x" << int(job.type) << std::dec << std::endl;
            if (job.generation != 0) {
                std::lock_guard<std::mutex> lock(tx_mutex_);
                tx_queue_.erase(std::remove_if(tx_queue_.begin(), tx_queue_.end(),
                    [&job](const PendingFrame& pending) {
                        return pending.dst == job.dst &&
                               pending.generation == job.generation;
                    }), tx_queue_.end());
                if (active_join_addr_ == job.dst &&
                    active_join_generation_ == job.generation) {
                    active_join_addr_ = 0;
                    active_join_generation_ = 0;
                }
            }
            continue;
        }

        ForwardToMonitor(frame);
        if (job.completes_join) {
            std::lock_guard<std::mutex> lock(tx_mutex_);
            if (join_generation_[job.dst] == job.generation &&
                join_phase_map_[job.dst] == JoinPhase::WAIT_GROUP_SENT) {
                resource_manager_->MarkNodeOnline(job.dst);
                join_phase_map_.erase(job.dst);
                std::cout << "[入网下发完成] 节点 0x" << std::hex << job.dst
                          << std::dec << " 基站数=" << int(job.payload[0])
                          << "；未收到节点确认" << std::endl;
            }
        }
        if (job.completes_station_join) {
            std::lock_guard<std::mutex> lock(tx_mutex_);
            if (join_generation_[job.dst] == job.generation)
                resource_manager_->MarkBaseStationOnline(job.dst);
        }
        if (job.generation != 0) {
            std::lock_guard<std::mutex> lock(tx_mutex_);
            const bool more_in_batch = std::any_of(tx_queue_.begin(), tx_queue_.end(),
                [&job](const PendingFrame& pending) {
                    return pending.dst == job.dst &&
                           pending.generation == job.generation;
                });
            if (active_join_addr_ == job.dst &&
                active_join_generation_ == job.generation && !more_in_batch) {
                active_join_addr_ = 0;
                active_join_generation_ = 0;
            }
        }
    }
}

// ── 入网响应 ────────────────────────────────────────────────────
void GatewayServer::SendJoinResponse(uint16_t dst, bool accepted)
{
    std::vector<uint8_t> payload = {
        accepted ? uint8_t(0x00) : uint8_t(0x01),
        0x00  // reserved
    };
    SendFrame(dst, MessageType::MSG_JOIN_RESPONSE, payload);
}

// ── 时间同步 ────────────────────────────────────────────────────
void GatewayServer::SendTimeSync(uint16_t dst)
{
    // 时间戳由发送线程在实际发出前填写，避免在队列中等待时过期。
    SendFrame(dst, MessageType::MSG_TIME_SYNC, {});
}

// ── 声学时隙下发 ────────────────────────────────────────────────
void GatewayServer::SendAcousticSlot(uint16_t bs_addr, uint8_t slot_idx)
{
    std::vector<uint8_t> payload = { slot_idx };
    SendFrame(bs_addr, MessageType::MSG_ACOUSTIC_SLOT, payload);
}

// ================================================================
// 组装基站服务组 / UWB 时隙变更载荷
//
// 格式（固定 BS_GROUP_PAYLOAD_LEN = 52B）：
//   [bs_count 1B]
//   [addr 2B LE][x 4B][y 4B][z 4B] [acoustic_slot 1B] × BS_GROUP_SIZE  （不足补零）
//   [first_slot 1B][step 1B][count 1B]
// ================================================================
static std::vector<uint8_t> BuildBsGroupPayload(
    GatewayResource*                       res,
    const std::vector<uint16_t>&           bs_addrs,
    const GatewayConfig::SlotDesc&         slot_desc)
{
    std::vector<uint8_t> payload;
    payload.reserve(BS_GROUP_PAYLOAD_LEN);

    // bs_count
    payload.push_back(static_cast<uint8_t>(bs_addrs.size()));

    // 基站条目（固定 BS_GROUP_SIZE 条，不足补零）
    int written = 0;
    for (uint16_t bs_addr : bs_addrs) {
        BaseStationInfo* bs = res->GetBaseStation(bs_addr);
        float bx = bs ? bs->x : 0.f;
        float by = bs ? bs->y : 0.f;
        float bz = bs ? bs->z : 0.f;

        payload.push_back( bs_addr        & 0xFF);
        payload.push_back((bs_addr >> 8)  & 0xFF);

        uint8_t buf[4];
        std::memcpy(buf, &bx, 4); payload.insert(payload.end(), buf, buf+4);
        std::memcpy(buf, &by, 4); payload.insert(payload.end(), buf, buf+4);
        std::memcpy(buf, &bz, 4); payload.insert(payload.end(), buf, buf+4);
        
        uint8_t acoustic_slot = bs ? bs->acoustic_slot : 0xFF;
        payload.push_back(acoustic_slot);
        ++written;
    }
    // 补零至 BS_GROUP_SIZE 条
    while (written++ < GatewayConfig::BS_GROUP_SIZE) {
        for (int j = 0; j < BS_ENTRY_SIZE; ++j)
            payload.push_back(0);
    }

    // 时隙描述符（3B）
    payload.push_back(slot_desc.first_slot);
    payload.push_back(slot_desc.step);
    payload.push_back(slot_desc.count);

    return payload;
}

void GatewayServer::RefreshCompetitorAllocations(
    const std::vector<uint16_t>& addrs)
{
    for (uint16_t addr : addrs) {
        std::vector<uint16_t> group;
        SlotDesc slot{0, 0, 0};
        if (!resource_manager_->GetNodeAllocation(addr, group, slot) ||
            group.empty() || !slot.is_valid()) continue;
        auto payload = BuildBsGroupPayload(resource_manager_.get(), group, slot);
        bool updated_queued_frame = false;
        {
            std::lock_guard<std::mutex> lock(tx_mutex_);
            for (auto& job : tx_queue_) {
                if (job.dst == addr &&
                    (job.type == MessageType::MSG_BS_SERVICE_GROUP ||
                     job.type == MessageType::MSG_UWB_ALLOC_NODE)) {
                    job.payload = payload;
                    updated_queued_frame = true;
                }
            }
        }
        if (!updated_queued_frame) {
            // The earlier group is already in flight or has been sent.
            // Existing node firmware applies UWB_ALLOC_NODE at the next slot boundary.
            SendFrame(addr, MessageType::MSG_UWB_ALLOC_NODE, payload);
        }
    }
}

uint64_t GatewayServer::BeginNodeJoin(uint16_t node_addr)
{
    std::lock_guard<std::mutex> lock(tx_mutex_);
    const uint64_t generation = ++join_generation_[node_addr];
    join_phase_map_[node_addr] = JoinPhase::WAIT_INIT_LOC;
    tx_queue_.erase(std::remove_if(tx_queue_.begin(), tx_queue_.end(),
        [node_addr](const PendingFrame& job) {
            return job.dst == node_addr &&
                   (job.type == MessageType::MSG_JOIN_RESPONSE ||
                    job.type == MessageType::MSG_TIME_SYNC ||
                    job.type == MessageType::MSG_BS_SERVICE_GROUP ||
                    job.type == MessageType::MSG_UWB_ALLOC_NODE ||
                    job.type == MessageType::MSG_SOUND_SPEED);
        }), tx_queue_.end());
    tx_changed_.notify_one();
    return generation;
}

void GatewayServer::InsertJoinBatchLocked(
    uint16_t addr, uint64_t generation, std::vector<PendingFrame> batch)
{
    // A retry of the active device replaces its old batch. Other devices
    // wait until the active batch ends, so an 8-second wait is not broken
    // by another device's downlink inserted between sync and allocation.
    auto position = active_join_addr_ == addr
        ? tx_queue_.begin()
        : std::find_if(tx_queue_.begin(), tx_queue_.end(),
            [](const PendingFrame& job) { return job.generation == 0; });
    if (active_join_addr_ == addr)
        active_join_generation_ = generation;
    tx_queue_.insert(position,
        std::make_move_iterator(batch.begin()),
        std::make_move_iterator(batch.end()));
}

uint64_t GatewayServer::BeginBaseStationJoin(uint16_t bs_addr)
{
    std::lock_guard<std::mutex> lock(tx_mutex_);
    const uint64_t generation = ++join_generation_[bs_addr];
    tx_queue_.erase(std::remove_if(tx_queue_.begin(), tx_queue_.end(),
        [bs_addr](const PendingFrame& job) { return job.dst == bs_addr; }),
        tx_queue_.end());
    tx_changed_.notify_one();
    return generation;
}

void GatewayServer::QueueBaseStationJoin(
    uint16_t bs_addr, uint64_t generation, uint8_t acoustic_slot,
    const std::vector<uint16_t>& neighbors)
{
    std::vector<uint8_t> neighbor_payload;
    neighbor_payload.push_back(static_cast<uint8_t>(neighbors.size()));
    for (uint16_t neighbor : neighbors) {
        neighbor_payload.push_back(uint8_t(neighbor));
        neighbor_payload.push_back(uint8_t(neighbor >> 8));
        neighbor_payload.push_back(resource_manager_->GetAcousticSlotOf(neighbor));
    }
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        if (!tx_running_ || join_generation_[bs_addr] != generation) return;
        // Even count=0 is sent: the base station waits for this final message.
        std::vector<PendingFrame> batch = {
            {bs_addr, MessageType::MSG_JOIN_RESPONSE, {0x00, 0x00}, generation},
            {bs_addr, MessageType::MSG_TIME_SYNC, {}, generation},
            {bs_addr, MessageType::MSG_ACOUSTIC_SLOT, {acoustic_slot}, generation},
            {bs_addr, MessageType::MSG_BS_NEIGHBOR_LIST,
             std::move(neighbor_payload), generation, false, true}
        };
        InsertJoinBatchLocked(bs_addr, generation, std::move(batch));
    }
    tx_changed_.notify_one();
}

void GatewayServer::QueueNodeJoin(uint16_t node_addr, uint64_t generation,
                                  const std::vector<uint16_t>& bs_addrs,
                                  const SlotDesc& slot_desc)
{
    const bool has_group = !bs_addrs.empty() && slot_desc.is_valid();
    auto group_payload = has_group
        ? BuildBsGroupPayload(resource_manager_.get(), bs_addrs, slot_desc)
        : std::vector<uint8_t>{};
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        if (!tx_running_ || join_generation_[node_addr] != generation) return;
        join_phase_map_[node_addr] = has_group
            ? JoinPhase::WAIT_GROUP_SENT : JoinPhase::WAIT_INIT_LOC;
        std::vector<PendingFrame> batch = {
            {node_addr, MessageType::MSG_JOIN_RESPONSE, {0x00, 0x00}, generation},
            {node_addr, MessageType::MSG_TIME_SYNC, {}, generation}
        };
        if (has_group)
            batch.push_back({node_addr, MessageType::MSG_BS_SERVICE_GROUP,
                             std::move(group_payload), generation, true});
        InsertJoinBatchLocked(node_addr, generation, std::move(batch));
    }
    tx_changed_.notify_one();
}

void GatewayServer::QueueJoinGroup(uint16_t node_addr, uint64_t generation,
                                   const std::vector<uint16_t>& bs_addrs,
                                   const SlotDesc& slot_desc)
{
    auto payload = BuildBsGroupPayload(resource_manager_.get(), bs_addrs, slot_desc);
    {
        std::lock_guard<std::mutex> lock(tx_mutex_);
        if (!tx_running_ || join_generation_[node_addr] != generation ||
            join_phase_map_[node_addr] != JoinPhase::WAIT_INIT_LOC) return;
        join_phase_map_[node_addr] = JoinPhase::WAIT_GROUP_SENT;
        auto after_join = std::find_if(tx_queue_.begin(), tx_queue_.end(),
            [node_addr, generation](const PendingFrame& job) {
                return job.dst != node_addr || job.generation != generation;
            });
        tx_queue_.insert(after_join,
            {node_addr, MessageType::MSG_BS_SERVICE_GROUP,
             std::move(payload), generation, true});
    }
    tx_changed_.notify_one();
}

void GatewayServer::SendBsServiceGroup(uint16_t node_addr,
                                        const std::vector<uint16_t>& bs_addrs,
                                        const GatewayConfig::SlotDesc& slot_desc)
{
    auto payload = BuildBsGroupPayload(resource_manager_.get(), bs_addrs, slot_desc);
    SendFrame(node_addr, MessageType::MSG_BS_SERVICE_GROUP, payload);

    std::cout << "[下发服务组] → 节点 0x" << std::hex << node_addr << std::dec
              << " bs_count=" << bs_addrs.size()
              << " first=" << (int)slot_desc.first_slot
              << " step="  << (int)slot_desc.step
              << " count=" << (int)slot_desc.count << std::endl;
}

void GatewayServer::SendUWBAllocUpdate(uint16_t node_addr,
                                        const std::vector<uint16_t>& bs_addrs,
                                        const GatewayConfig::SlotDesc& slot_desc)
{
    auto payload = BuildBsGroupPayload(resource_manager_.get(), bs_addrs, slot_desc);
    SendFrame(node_addr, MessageType::MSG_UWB_ALLOC_NODE, payload);

    std::cout << "[更新时隙] → 节点 0x" << std::hex << node_addr << std::dec
              << " first=" << (int)slot_desc.first_slot
              << " step="  << (int)slot_desc.step
              << " count=" << (int)slot_desc.count << std::endl;
}

// ================================================================
// 调度线程（整秒触发）
//   - 重置 UWB 时隙池
//   - 每 TIME_SYNC_INTERVAL_SEC 秒广播时间同步
//   - 每 10 秒检查心跳超时
// ================================================================
void GatewayServer::SchedulerThreadFunc()
{
    using namespace std::chrono;

    auto     next_sec    = time_point_cast<seconds>(system_clock::now()) + seconds(1);
    uint64_t sec_count   = 0;

    while (running_) {
        std::this_thread::sleep_until(next_sec);
        next_sec += seconds(1);
        ++sec_count;

        // 1. 重置时隙池（下一秒开始前清空，让新分配的时隙在本秒生效）
        resource_manager_->ResetUWBSlots();

        // 2. 定期广播时间同步
        if (sec_count % static_cast<uint64_t>(TIME_SYNC_INTERVAL_SEC) == 0)
            SendTimeSync(ADDR_BROADCAST);

        // 3b. 每60秒向所有已入网节点下发声速
        if (sec_count % static_cast<uint64_t>(GatewayConfig::SOUND_SPEED_INTERVAL_SEC) == 0) {
            auto online_nodes = resource_manager_->GetAllOnlineNodeAddrs();
            for (uint16_t node_addr : online_nodes) {
                // 跳过尚在初始定位阶段的节点（还没有服务组）
                {
                    std::lock_guard<std::mutex> lock(tx_mutex_);
                    if (join_phase_map_.count(node_addr)) continue;
                }

                NodeInfo* node = resource_manager_->GetNode(node_addr);
                if (!node || node->bound_bs_list.empty()) continue;

                SendSoundSpeed(node_addr, node->bound_bs_list);
            }
        }

        // 3. 心跳超时检查（每10秒）
        // if (sec_count - last_hb_chk >= 10) {
        //     last_hb_chk = sec_count;
        //     uint32_t now = static_cast<uint32_t>(std::time(nullptr));
        //     for (uint16_t addr : resource_manager_->CheckHeartbeatTimeouts(now)) {
        //         std::cout << "[心跳超时] 设备 0x" << std::hex << addr
        //                   << std::dec << std::endl;
        //         join_phase_map_.erase(addr);
        //         resource_manager_->HandleDeviceOffline(addr);
        //     }
        // }
    }
}

// ================================================================
// 声速自校订
// ================================================================

void GatewayServer::HandleSoundMeasure(uint16_t src,
                                        const std::vector<uint8_t>& payload)
{
    if (payload.size() < 1) return;

    uint8_t count = payload[0];
    // 每条：addr(2B) + tof_us(4B) = 6B
    if (payload.size() < static_cast<size_t>(1 + count * SOUND_MEASURE_ENTRY_SIZE))
        return;

    const uint8_t *p = payload.data() + 1;
    for (uint8_t i = 0; i < count; i++) {
        uint16_t nb_addr = static_cast<uint16_t>(p[0])
                         | (static_cast<uint16_t>(p[1]) << 8);
        uint32_t tof_us  = static_cast<uint32_t>(p[2])
                         | (static_cast<uint32_t>(p[3]) <<  8)
                         | (static_cast<uint32_t>(p[4]) << 16)
                         | (static_cast<uint32_t>(p[5]) << 24);
        p += SOUND_MEASURE_ENTRY_SIZE;

        resource_manager_->UpdateSoundMeasure(src, nb_addr, tof_us);
    }
}

// ================================================================
// 原始测距上报处理（定位解算前）
// 载荷 8B：[bs_addr 2B LE][tof_ms 4B float][found_idx 1B][valid_mask 1B]
// 仅打印到终端，便于排查定位前的测距问题，不改变任何状态
// ================================================================
void GatewayServer::HandleRawTof(uint16_t src,
                                  const std::vector<uint8_t>& payload)
{
    if (payload.size() < sizeof(RawTofPayload)) {
        std::cerr << "[测距] 载荷过短，忽略" << std::endl;
        return;
    }
 
    RawTofPayload p;
    std::memcpy(&p, payload.data(), sizeof(p));
 
    // 有效掩码 bit0~bit3 -> "1234"/"-"
    char mask[5] = {0};
    for (int i = 0; i < 4; i++)
        mask[i] = (p.valid_mask & (1u << i)) ? char('1' + i) : '-';
 
    bool unknownBs = (p.found_idx == 0xFF);
    bool badTof    = !std::isfinite(p.tof_ms) || p.tof_ms <= 0.0f;
 
    std::cout << "[测距] 节点0x" << std::hex << std::setw(4) << std::setfill('0') << src
              << " <- 基站0x" << std::setw(4) << std::setfill('0') << p.bs_addr
              << std::dec << std::setfill(' ')
              << "  tof=" << std::fixed << std::setprecision(3) << p.tof_ms << "ms"
              << "  idx=" << (unknownBs ? std::string("未知") : std::to_string(p.found_idx))
              << "  有效=" << mask;
    if (unknownBs) std::cout << "  [警告:未知基站]";
    if (badTof)    std::cout << "  [警告:tof异常]";
    std::cout << std::endl;
}


void GatewayServer::SendNeighborList(uint16_t bs_addr,
                                      const std::vector<uint16_t>& neighbors)
{
    std::vector<uint8_t> payload;
    payload.push_back(static_cast<uint8_t>(neighbors.size()));
    for (uint16_t nb : neighbors) {
        payload.push_back( nb       & 0xFF);
        payload.push_back((nb >> 8) & 0xFF);

        // 声学时隙（1字节）
        uint8_t slot = resource_manager_->GetAcousticSlotOf(nb);
        payload.push_back(slot);
    }
    SendFrame(bs_addr, MessageType::MSG_BS_NEIGHBOR_LIST, payload);

    std::cout << "[邻居列表] → 基站 0x" << std::hex << bs_addr
              << std::dec << " 邻居数=" << neighbors.size() << std::endl;
}

void GatewayServer::SendSoundSpeed(uint16_t node_addr,
                                    const std::vector<uint16_t>& bs_group)
{
    std::vector<uint8_t> payload;
    payload.push_back(static_cast<uint8_t>(bs_group.size()));

    for (uint16_t bs_addr : bs_group) {
        float speed = resource_manager_->CalcBsSpeed(bs_addr, bs_group);

        payload.push_back( bs_addr        & 0xFF);
        payload.push_back((bs_addr >> 8)  & 0xFF);
        uint8_t buf[4];
        std::memcpy(buf, &speed, 4);
        payload.insert(payload.end(), buf, buf + 4);

        std::cout << "[声速] BS 0x" << std::hex << bs_addr << std::dec
                  << " → " << speed << " m/s" << std::endl;
    }

    SendFrame(node_addr, MessageType::MSG_SOUND_SPEED, payload);
}




//测试时转发给前端监控
void GatewayServer::InitMonitorServer()
{
    monitor_server_ = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    
    struct sockaddr_in addr{};
    addr.sin_family      = AF_INET;
    addr.sin_port        = htons(9000);
    addr.sin_addr.s_addr = INADDR_ANY;
    bind(monitor_server_,
         reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr));
    listen(monitor_server_, 1);

    // 非阻塞，不卡主线程
    u_long mode = 1;
    ioctlsocket(monitor_server_, FIONBIO, &mode);
    std::cout << "[监控] 上位机端口 9000 已开启" << std::endl;
}

void GatewayServer::ForwardToMonitor(const std::vector<uint8_t>& frame)
{
    std::lock_guard<std::mutex> lock(monitor_mutex_);
    if (monitor_server_ == INVALID_SOCKET) return;

    // 非阻塞 accept，有新连接就换掉旧的
    struct sockaddr_in client{};
    int len = sizeof(client);
    SOCKET nc = accept(monitor_server_,
                       reinterpret_cast<struct sockaddr*>(&client), &len);
    if (nc != INVALID_SOCKET) {
        if (monitor_client_ != INVALID_SOCKET)
            closesocket(monitor_client_);
        monitor_client_ = nc;
        std::cout << "[监控] 上位机已连接" << std::endl;
    }

    if (monitor_client_ == INVALID_SOCKET) return;

    int ret = send(monitor_client_,
                   reinterpret_cast<const char*>(frame.data()),
                   static_cast<int>(frame.size()), 0);
    if (ret == SOCKET_ERROR) {
        closesocket(monitor_client_);
        monitor_client_ = INVALID_SOCKET;
        std::cout << "[监控] 上位机断开" << std::endl;
    }
}
