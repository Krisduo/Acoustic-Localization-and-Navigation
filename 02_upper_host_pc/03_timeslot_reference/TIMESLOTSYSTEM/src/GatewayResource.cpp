/*
 * GatewayResource.cpp - 网关资源管理类实现
 */

#include "GatewayResource.h"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <ctime>

using namespace GatewayConfig;

// ================================================================
// 构造
// ================================================================
GatewayResource::GatewayResource()
{
    for (auto& e : uwb_pool_) {
        e.in_use    = false;
        e.node_addr = 0;
    }
}

// ================================================================
// 辅助：由地址范围推导设备类型
// ================================================================
DeviceType GatewayResource::GetDeviceType(uint16_t addr) const
{
    if (addr >= ADDR_BS_START   && addr <= ADDR_BS_END)   return DeviceType::BASE_STATION;
    if (addr >= ADDR_NODE_START && addr <= ADDR_NODE_END) return DeviceType::NODE;
    return DeviceType::UNKNOWN;
}

// ================================================================
// 预配置
// ================================================================
void GatewayResource::PreConfigBaseStation(uint16_t bs_addr,
                                            uint8_t  acoustic_slot,
                                            float x, float y, float z)
{
    std::lock_guard<std::mutex> lock(mutex_);
    bs_pre_config_[bs_addr] = { acoustic_slot, x, y, z };
    std::cout << "[预配置] 基站 0x" << std::hex << bs_addr << std::dec
              << " 声学时隙=" << (int)acoustic_slot
              << " 坐标=(" << x << "," << y << "," << z << ")" << std::endl;
}

// ================================================================
// 基站入网注册
// ================================================================
uint8_t GatewayResource::RegisterBaseStation(uint16_t addr, uint32_t device_id)
{
    std::lock_guard<std::mutex> lock(mutex_);

    auto it = bs_pre_config_.find(addr);
    if (it == bs_pre_config_.end()) {
        std::cerr << "[入网拒绝] 基站 0x" << std::hex << addr
                  << std::dec << " 未预配置" << std::endl;
        return 0xFF;
    }

    const BsPreConfig& cfg = it->second;

    auto bs            = std::make_shared<BaseStationInfo>();
    bs->address        = addr;
    bs->device_id      = device_id;
    bs->x              = cfg.x;
    bs->y              = cfg.y;
    bs->z              = cfg.z;
    bs->acoustic_slot  = cfg.acoustic_slot;
    bs->is_online      = false;
    bs->last_heartbeat = static_cast<uint32_t>(std::time(nullptr));
    base_stations_[addr] = bs;

    // Retrying JOIN_REQUEST must not duplicate this address in slot groups.
    for (auto& group : acoustic_slot_groups_)
        group.erase(std::remove(group.begin(), group.end(), addr), group.end());
    acoustic_slot_groups_[cfg.acoustic_slot].push_back(addr);

    std::cout << "[入网] 基站 0x" << std::hex << addr << std::dec
              << " 声学时隙=" << (int)cfg.acoustic_slot << std::endl;
    return cfg.acoustic_slot;
}

// ================================================================
// 节点入网注册
// ================================================================
void GatewayResource::RegisterNode(uint16_t addr, uint32_t device_id)
{
    std::lock_guard<std::mutex> lock(mutex_);

    if (nodes_.find(addr) == nodes_.end()) {
        auto node            = std::make_shared<NodeInfo>();
        node->address        = addr;
        node->device_id      = device_id;
        node->status         = DeviceStatus::SYNCING;
        node->last_heartbeat = static_cast<uint32_t>(std::time(nullptr));
        nodes_[addr]         = node;
    } else {
        // 重连：更新状态和心跳，保留旧时隙
        nodes_[addr]->device_id      = device_id;
        nodes_[addr]->status         = DeviceStatus::SYNCING;
        nodes_[addr]->last_heartbeat = static_cast<uint32_t>(std::time(nullptr));
    }

    std::cout << "[入网] 节点 0x" << std::hex << addr
              << std::dec << " ID=" << device_id << std::endl;
}

// ================================================================
// 声学时隙释放（内部无锁）
// ================================================================
void GatewayResource::ReleaseAcousticSlot_Unsafe(uint16_t bs_addr)
{
    auto cfg_it = bs_pre_config_.find(bs_addr);
    if (cfg_it == bs_pre_config_.end()) return;

    uint8_t slot = cfg_it->second.acoustic_slot;
    auto&   grp  = acoustic_slot_groups_[slot];
    grp.erase(std::remove(grp.begin(), grp.end(), bs_addr), grp.end());

    auto bs_it = base_stations_.find(bs_addr);
    if (bs_it != base_stations_.end())
        bs_it->second->is_online = false;
}

void GatewayResource::ReleaseAcousticSlot(uint16_t bs_addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    ReleaseAcousticSlot_Unsafe(bs_addr);
}

// ================================================================
// UWB 时隙释放（内部无锁）
// ================================================================
void GatewayResource::ReleaseNodeUWBSlots_Unsafe(uint16_t node_addr)
{
    auto it = nodes_.find(node_addr);
    if (it == nodes_.end()) return;

    const SlotDesc& d = it->second->uwb_slot_desc;
    if (d.is_valid()) {
        for (int s = d.first_slot; s < UWB_SLOT_COUNT; s += d.step) {
            uwb_pool_[s].in_use    = false;
            uwb_pool_[s].node_addr = 0;
        }
    }
    it->second->uwb_slot_desc = { 0, 0, 0 };
}

void GatewayResource::ReleaseNodeUWBSlots(uint16_t node_addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    ReleaseNodeUWBSlots_Unsafe(node_addr);
    std::cout << "[UWB释放] 节点 0x" << std::hex << node_addr
              << std::dec << std::endl;
}

// ================================================================
// 设备离线（内部无锁）
// ================================================================
void GatewayResource::HandleDeviceOffline_Unsafe(uint16_t addr)
{
    switch (GetDeviceType(addr)) {
        case DeviceType::BASE_STATION:
            ReleaseAcousticSlot_Unsafe(addr);
            break;
        case DeviceType::NODE:
            if (nodes_.count(addr)) {
                ReleaseNodeUWBSlots_Unsafe(addr);
                nodes_[addr]->status = DeviceStatus::OFFLINE;
            }
            break;
        default:
            break;
    }
}

void GatewayResource::HandleDeviceOffline(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    HandleDeviceOffline_Unsafe(addr);
    std::cout << "[离线] 设备 0x" << std::hex << addr
              << std::dec << " 资源已回收" << std::endl;
}

// ================================================================
// 交替时隙分配（内部无锁）
//
// node_addrs[i] 获得时隙：UWB_SLOT_FIRST+i, +i+N, +i+2N, ...
// ================================================================
void GatewayResource::AllocateInterleaved_Unsafe(
    const std::vector<uint16_t>& node_addrs)
{
    int N     = static_cast<int>(node_addrs.size());
    int first = UWB_SLOT_FIRST;
    int total = UWB_SLOT_COUNT;

    for (int i = 0; i < N; i++) {
        uint16_t addr = node_addrs[i];
        auto     it   = nodes_.find(addr);
        if (it == nodes_.end()) continue;

        auto& node = it->second;

        // 标记时隙池
        for (int s = first + i; s < total; s += N) {
            uwb_pool_[s].in_use    = true;
            uwb_pool_[s].node_addr = addr;
        }

        // 写描述符
        uint8_t fs    = static_cast<uint8_t>(first + i);
        uint8_t step  = static_cast<uint8_t>(N);
        uint8_t count = static_cast<uint8_t>((total - fs + N - 1) / N);
        node->uwb_slot_desc = { fs, step, count };

        std::cout << "[UWB分配] 节点 0x" << std::hex << addr << std::dec
                  << " first=" << (int)fs
                  << " step="  << (int)step
                  << " count=" << (int)count << std::endl;
    }
}

// ================================================================
// 找竞争节点（内部无锁）
// ================================================================
std::vector<uint16_t> GatewayResource::FindCompetitors_Unsafe(
    uint16_t node_addr,
    const std::vector<uint16_t>& bs_addrs)
{
    std::set<uint16_t>    bs_set(bs_addrs.begin(), bs_addrs.end());
    std::vector<uint16_t> result;

    for (auto& kv : nodes_) {
        if (kv.first == node_addr)                        continue;
        if (kv.second->status == DeviceStatus::OFFLINE)   continue;
        if (!kv.second->uwb_slot_desc.is_valid())         continue;

        for (uint16_t bs : kv.second->bound_bs_list) {
            if (bs_set.count(bs)) {
                result.push_back(kv.first);
                break;
            }
        }
    }
    return result;
}

// ================================================================
// AllocateUWBSlots
// ================================================================
GatewayConfig::SlotDesc GatewayResource::AllocateUWBSlots(
    uint16_t node_addr,
    const std::vector<uint16_t>& bs_addrs)
{
    std::lock_guard<std::mutex> lock(mutex_);

    const SlotDesc invalid = { 0, 0, 0 };

    if (!nodes_.count(node_addr)) return invalid;

    // 1. 找竞争节点
    auto competitors = FindCompetitors_Unsafe(node_addr, bs_addrs);

    // 2. 释放竞争者和自身旧时隙
    ReleaseNodeUWBSlots_Unsafe(node_addr);
    for (uint16_t comp : competitors)
        ReleaseNodeUWBSlots_Unsafe(comp);

    // 3. 组成交替列表，新节点排在末尾（编号最大，时隙起始最靠后）
    std::vector<uint16_t> all_nodes = competitors;
    all_nodes.push_back(node_addr);

    // 4. 交替分配
    AllocateInterleaved_Unsafe(all_nodes);

    // 5. 直接返回新节点的描述符（AllocateInterleaved 已写好）
    return nodes_[node_addr]->uwb_slot_desc;
}

std::vector<uint16_t> GatewayResource::GetCompetingNodeAddrs(
    uint16_t node_addr, const std::vector<uint16_t>& bs_addrs)
{
    std::lock_guard<std::mutex> lock(mutex_);
    return FindCompetitors_Unsafe(node_addr, bs_addrs);
}

bool GatewayResource::GetNodeAllocation(
    uint16_t node_addr, std::vector<uint16_t>& bs_addrs,
    GatewayConfig::SlotDesc& slot_desc) const
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = nodes_.find(node_addr);
    if (it == nodes_.end()) return false;
    bs_addrs = it->second->bound_bs_list;
    slot_desc = it->second->uwb_slot_desc;
    return true;
}

// ================================================================
// ResetUWBSlots（整秒边界调用）
// ================================================================
void GatewayResource::ResetUWBSlots()
{
    std::lock_guard<std::mutex> lock(mutex_);

    // 清空时隙池
    for (auto& e : uwb_pool_) {
        e.in_use    = false;
        e.node_addr = 0;
    }

    // 重新锁住所有在线节点的时隙
    for (auto& kv : nodes_) {
        if (kv.second->status == DeviceStatus::OFFLINE) continue;
        const SlotDesc& d = kv.second->uwb_slot_desc;
        if (!d.is_valid()) continue;
        for (int s = d.first_slot; s < UWB_SLOT_COUNT; s += d.step) {
            uwb_pool_[s].in_use    = true;
            uwb_pool_[s].node_addr = kv.first;
        }
    }
}

// ================================================================
// 心跳
// ================================================================
void GatewayResource::UpdateHeartbeat(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    uint32_t now = static_cast<uint32_t>(std::time(nullptr));

    auto bs_it = base_stations_.find(addr);
    if (bs_it != base_stations_.end()) {
        bs_it->second->last_heartbeat = now;
        return;
    }
    auto nd_it = nodes_.find(addr);
    if (nd_it != nodes_.end())
        nd_it->second->last_heartbeat = now;
}

std::vector<uint16_t> GatewayResource::CheckHeartbeatTimeouts(uint32_t now_sec)
{
    std::lock_guard<std::mutex> lock(mutex_);
    std::vector<uint16_t> timed_out;
    const uint32_t limit = static_cast<uint32_t>(HEARTBEAT_TIMEOUT_SEC);

    for (auto& kv : base_stations_) {
        if (kv.second->is_online &&
            now_sec - kv.second->last_heartbeat > limit)
            timed_out.push_back(kv.first);
    }
    for (auto& kv : nodes_) {
        if (kv.second->status != DeviceStatus::OFFLINE &&
            now_sec - kv.second->last_heartbeat > limit)
            timed_out.push_back(kv.first);
    }
    return timed_out;
}

// ================================================================
// 基站服务组
// ================================================================
std::vector<uint16_t> GatewayResource::SelectOptimalBSGroup(
    float x, float y, float z)
{
    std::lock_guard<std::mutex> lock(mutex_);

    // 按距离排序
    std::vector<std::pair<float, uint16_t>> dist_list;
    for (auto& kv : base_stations_) {
        if (!kv.second->is_online) continue;
        float dx = kv.second->x - x;
        float dy = kv.second->y - y;
        float dz = kv.second->z - z;
        dist_list.push_back({ std::sqrt(dx*dx + dy*dy + dz*dz), kv.first });
    }
    std::sort(dist_list.begin(), dist_list.end());

    // 取前 BS_GROUP_SIZE 个
    std::vector<uint16_t> selected;
    for (auto& item : dist_list) {
        if ((int)selected.size() >= BS_GROUP_SIZE) break;
        selected.push_back(item.second);
    }

    std::sort(selected.begin(), selected.end(),
        [this](uint16_t a, uint16_t b) {
            auto it_a = base_stations_.find(a);
            auto it_b = base_stations_.find(b);
            uint8_t slot_a = (it_a != base_stations_.end()) ? it_a->second->acoustic_slot : 0xFF;
            uint8_t slot_b = (it_b != base_stations_.end()) ? it_b->second->acoustic_slot : 0xFF;
            return slot_a < slot_b;
        });
        
    return selected;
}

void GatewayResource::BindNodeBsGroup(uint16_t node_addr,
                                       const std::vector<uint16_t>& bs_addrs)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = nodes_.find(node_addr);
    if (it != nodes_.end())
        it->second->bound_bs_list = bs_addrs;
}

bool GatewayResource::IsBsGroupChanged(uint16_t node_addr,
                                        const std::vector<uint16_t>& new_group)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = nodes_.find(node_addr);
    if (it == nodes_.end()) return true;

    const auto& old = it->second->bound_bs_list;
    if (old.size() != new_group.size()) return true;

    auto a = old;
    auto b = new_group;
    std::sort(a.begin(), a.end());
    std::sort(b.begin(), b.end());
    return a != b;
}

// ================================================================
// 查询
// ================================================================
BaseStationInfo* GatewayResource::GetBaseStation(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = base_stations_.find(addr);
    return it != base_stations_.end() ? it->second.get() : nullptr;
}

NodeInfo* GatewayResource::GetNode(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = nodes_.find(addr);
    return it != nodes_.end() ? it->second.get() : nullptr;
}

uint32_t GatewayResource::GetDeviceIdByAddr(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    {
        auto it = base_stations_.find(addr);
        if (it != base_stations_.end()) return it->second->device_id;
    }
    {
        auto it = nodes_.find(addr);
        if (it != nodes_.end()) return it->second->device_id;
    }
    return 0;
}

// ================================================================
// 声速自校订
// ================================================================

/*
 * CalcNeighbors
 * 在所有基站预配置完成后调用。
 * 对每台基站，在X轴（y和z相同）和Y轴（x和z相同）方向各找距离最近的一台。
 */
void GatewayResource::CalcNeighbors()
{
    std::lock_guard<std::mutex> lock(mutex_);
    neighbor_map_.clear();

    for (auto& kv_a : bs_pre_config_) {
        uint16_t  addr_a = kv_a.first;
        const BsPreConfig& a = kv_a.second;

        // 按 x / y 投影对齐分组（不再要求 z 相同）：
        //   X 方向邻居：y 投影对齐、x 不同
        //   Y 方向邻居：x 投影对齐、y 不同
        std::vector<uint16_t> x_side, y_side;
        for (auto& kv_b : bs_pre_config_) {
            uint16_t addr_b = kv_b.first;
            if (addr_b == addr_a) continue;
            const BsPreConfig& b = kv_b.second;
            bool same_x2 = std::abs(a.x - b.x) < 0.01f;
            bool same_y2 = std::abs(a.y - b.y) < 0.01f;
            if (same_y2 && !same_x2) x_side.push_back(addr_b);
            if (same_x2 && !same_y2) y_side.push_back(addr_b);
        }

        // X 方向：找正向和负向各最近一台
        uint16_t x_pos = 0, x_neg = 0;
        float min_xp = 1e9f, min_xn = 1e9f;
        for (uint16_t nb : x_side) {
            float dx = bs_pre_config_[nb].x - a.x;
            if (dx > 0 && dx < min_xp) { min_xp = dx; x_pos = nb; }
            if (dx < 0 && -dx < min_xn) { min_xn = -dx; x_neg = nb; }
        }

        // Y 方向：找正向和负向各最近一台
        uint16_t y_pos = 0, y_neg = 0;
        float min_yp = 1e9f, min_yn = 1e9f;
        for (uint16_t nb : y_side) {
            float dy = bs_pre_config_[nb].y - a.y;
            if (dy > 0 && dy < min_yp) { min_yp = dy; y_pos = nb; }
            if (dy < 0 && -dy < min_yn) { min_yn = -dy; y_neg = nb; }
        }

        std::vector<uint16_t> result;
        if (x_pos) result.push_back(x_pos);
        if (x_neg) result.push_back(x_neg);
        if (y_pos) result.push_back(y_pos);
        if (y_neg) result.push_back(y_neg);

        neighbor_map_[addr_a] = result;

        std::cout << "[邻居] 基站 0x" << std::hex << addr_a << std::dec
                  << " 邻居数=" << result.size() << "：";
        for (uint16_t nb : result)
            std::cout << " 0x" << std::hex << nb << std::dec;
        std::cout << std::endl;
    }
}

std::vector<uint16_t> GatewayResource::GetNeighbors(uint16_t bs_addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = neighbor_map_.find(bs_addr);
    if (it != neighbor_map_.end()) return it->second;
    return {};
}

void GatewayResource::UpdateSoundMeasure(uint16_t bs_addr,
                                          uint16_t neighbor_addr,
                                          uint32_t tof_us)
{
    std::lock_guard<std::mutex> lock(mutex_);
    tof_map_[{bs_addr, neighbor_addr}] = tof_us;
    std::cout << "[声速测量] BS 0x" << std::hex << bs_addr
              << " ← BS 0x" << neighbor_addr << std::dec
              << " tof=" << tof_us << " us" << std::endl;
}

float GatewayResource::CalcBsSpeed(uint16_t bs_addr,
                                    const std::vector<uint16_t>& bs_group)
{
    // 不加锁，由调用方（GatewayServer）在适当时机调用
    // 实际使用时应在持锁或单线程环境下调用
    std::lock_guard<std::mutex> lock(mutex_);

    auto bs_it = bs_pre_config_.find(bs_addr);
    if (bs_it == bs_pre_config_.end())
        return GatewayConfig::SOUND_SPEED_DEFAULT;

    const BsPreConfig& a = bs_it->second;

    // 找出服务组内与 bs_addr 相邻的基站
    auto nb_it = neighbor_map_.find(bs_addr);
    if (nb_it == neighbor_map_.end())
        return GatewayConfig::SOUND_SPEED_DEFAULT;

    std::set<uint16_t> group_set(bs_group.begin(), bs_group.end());

    float speed_sum = 0.f;
    int   speed_cnt = 0;

    for (uint16_t nb : nb_it->second) {
        // 只取服务组内的邻居
        if (!group_set.count(nb)) continue;

        // 查飞行时间（bs_addr 收到 nb 发送的信号）
        auto tof_it = tof_map_.find({bs_addr, nb});
        if (tof_it == tof_map_.end()) continue;

        uint32_t tof_us = tof_it->second;
        if (tof_us == 0) continue;

        // 计算距离
        auto nb_cfg_it = bs_pre_config_.find(nb);
        if (nb_cfg_it == bs_pre_config_.end()) continue;
        const BsPreConfig& b = nb_cfg_it->second;

        float dx   = a.x - b.x;
        float dy   = a.y - b.y;
        float dz   = a.z - b.z;
        float dist = std::sqrt(dx*dx + dy*dy + dz*dz);

        if (dist < 0.01f) continue;

        float speed = dist / (static_cast<float>(tof_us) * 1e-6f);

        // 单样本保护：超出合法范围的异常值直接丢弃，避免污染均值
        if (speed < GatewayConfig::SOUND_SPEED_MIN ||
            speed > GatewayConfig::SOUND_SPEED_MAX) {
            std::cout << "[声速][WARN] BS 0x" << std::hex << bs_addr
                      << " 邻居 0x" << nb << std::dec
                      << " 异常声速 " << speed << " m/s，丢弃" << std::endl;
            continue;
        }

        speed_sum += speed;
        speed_cnt++;
    }

    if (speed_cnt == 0)
        return GatewayConfig::SOUND_SPEED_DEFAULT;

    float avg = speed_sum / static_cast<float>(speed_cnt);

    // 均值兜底保护：理论上单样本已过滤，此处再确认一次
    if (avg < GatewayConfig::SOUND_SPEED_MIN ||
        avg > GatewayConfig::SOUND_SPEED_MAX) {
        std::cout << "[声速][WARN] BS 0x" << std::hex << bs_addr << std::dec
                  << " 均值 " << avg << " m/s 超范围，回退默认 "
                  << GatewayConfig::SOUND_SPEED_DEFAULT << " m/s" << std::endl;
        return GatewayConfig::SOUND_SPEED_DEFAULT;
    }

    return avg;
}

std::vector<uint16_t> GatewayResource::GetAllOnlineNodeAddrs()
{
    std::lock_guard<std::mutex> lock(mutex_);
    std::vector<uint16_t> result;
    for (auto& kv : nodes_) {
        if (kv.second->status != DeviceStatus::OFFLINE)
            result.push_back(kv.first);
    }
    return result;
}

std::vector<uint16_t> GatewayResource::GetAllOnlineBaseStationAddrs() const
{
    std::lock_guard<std::mutex> lock(mutex_);
    std::vector<uint16_t> result;
    for (const auto& kv : base_stations_) {
        if (kv.second->is_online)
            result.push_back(kv.first);
    }
    return result;  
}

void GatewayResource::MarkBaseStationOnline(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = base_stations_.find(addr);
    if (it != base_stations_.end()) {
        it->second->is_online = true;
        std::cout << "[基站] 0x" << std::hex << addr << std::dec << " 已标记在线" << std::endl;
    }
}

void GatewayResource::MarkNodeOnline(uint16_t addr)
{
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = nodes_.find(addr);
    if (it != nodes_.end()) {
        it->second->status = DeviceStatus::ONLINE;
        std::cout << "[节点] 0x" << std::hex << addr << std::dec << " 已标记在线" << std::endl;
    }
}

uint8_t GatewayResource::GetAcousticSlotOf(uint16_t bs_addr) const {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = bs_pre_config_.find(bs_addr);
    if (it != bs_pre_config_.end()) {
        return it->second.acoustic_slot;
    }
    return 0xFF; // 未找到
}
