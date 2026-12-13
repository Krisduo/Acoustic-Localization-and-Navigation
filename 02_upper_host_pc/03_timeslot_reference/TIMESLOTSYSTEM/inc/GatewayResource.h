/*
 * GatewayResource.h - 网关资源管理类
 *
 * 职责：
 *   - 基站/节点注册、离线处理
 *   - UWB 时隙交替分配（SlotDesc 描述符）
 *   - 心跳超时检测
 *   - 基站服务组选择与绑定
 *
 * 锁规范：
 *   所有 public 方法在入口持锁；
 *   _Unsafe 后缀的 private 方法不加锁，由持锁的 public 方法调用。
 */

#ifndef GATEWAY_RESOURCE_H
#define GATEWAY_RESOURCE_H

#include "Protocol.h"
#include <map>
#include <vector>
#include <set>
#include <array>
#include <mutex>
#include <memory>
#include <ctime>

// UWB 时隙池条目
struct UwbSlotEntry {
    uint16_t node_addr;
    bool     in_use;
};

// 基站预配置（main 在 Start 之前写入）
struct BsPreConfig {
    uint8_t acoustic_slot;
    float   x, y, z;
};

class GatewayResource {
public:
    GatewayResource();
    ~GatewayResource() = default;

    // ── 预配置 ────────────────────────────────────────────────
    void PreConfigBaseStation(uint16_t bs_addr, uint8_t acoustic_slot,
                              float x, float y, float z);

    // ── 设备注册 ──────────────────────────────────────────────
    // 基站入网，返回声学时隙编号；0xFF = 未预配置，拒绝
    uint8_t RegisterBaseStation(uint16_t addr, uint32_t device_id);
    void    RegisterNode(uint16_t addr, uint32_t device_id);

    // ── 设备离线 ──────────────────────────────────────────────
    void HandleDeviceOffline(uint16_t addr);
    
    // 延迟在线标记
    void MarkBaseStationOnline(uint16_t addr);
    void MarkNodeOnline(uint16_t addr);
    
    // ── 查询 ──────────────────────────────────────────────────
    BaseStationInfo* GetBaseStation(uint16_t addr);
    NodeInfo*        GetNode(uint16_t addr);
    DeviceType       GetDeviceType(uint16_t addr) const;
    uint32_t         GetDeviceIdByAddr(uint16_t addr);

    // ── UWB 时隙分配 ──────────────────────────────────────────
    /*
     * AllocateUWBSlots
     * 为节点分配 UWB 时隙，返回时隙描述符。
     *
     * 策略：
     *   1. 找出与 bs_addrs 有公共基站的所有在线节点（竞争者）
     *   2. 释放竞争者和自身旧时隙
     *   3. 将竞争者 + 新节点组成列表，交替分配：
     *      节点 i 持有时隙 UWB_SLOT_FIRST+i, +i+N, +i+2N, ...
     *   4. 返回新节点的 SlotDesc
     *
     * 返回 count=0 的描述符表示失败。
     */
    GatewayConfig::SlotDesc AllocateUWBSlots(
        uint16_t node_addr,
        const std::vector<uint16_t>& bs_addrs);
    std::vector<uint16_t> GetCompetingNodeAddrs(
        uint16_t node_addr, const std::vector<uint16_t>& bs_addrs);
    bool GetNodeAllocation(uint16_t node_addr,
                           std::vector<uint16_t>& bs_addrs,
                           GatewayConfig::SlotDesc& slot_desc) const;

    void ReleaseNodeUWBSlots(uint16_t node_addr);

    // 整秒边界调用：清空时隙池后把所有在线节点的时隙重新锁回
    void ResetUWBSlots();

    // ── 声学时隙 ──────────────────────────────────────────────
    void ReleaseAcousticSlot(uint16_t bs_addr);

    // ── 心跳 ──────────────────────────────────────────────────
    void UpdateHeartbeat(uint16_t addr);
    // 返回超时设备地址列表，调用方负责执行离线处理
    std::vector<uint16_t> CheckHeartbeatTimeouts(uint32_t now_sec);
    
    // 返回所有在线节点的地址列表（供调度线程遍历下发声速）
    std::vector<uint16_t> GetAllOnlineNodeAddrs();

    //返回所有在线基站的地址列表
    std::vector<uint16_t> GetAllOnlineBaseStationAddrs() const;

    // ── 基站服务组 ────────────────────────────────────────────
    // 按距离选出最近的 BS_GROUP_SIZE 个在线基站
    std::vector<uint16_t> SelectOptimalBSGroup(float x, float y, float z);
    void BindNodeBsGroup(uint16_t node_addr,
                         const std::vector<uint16_t>& bs_addrs);
    // 返回 true = 基站组发生变化
    bool IsBsGroupChanged(uint16_t node_addr,
                          const std::vector<uint16_t>& new_group);

    // ── 声速自校订 ─────────────────────────────────────────────
    // 计算相邻基站列表
    void CalcNeighbors();
    // 获取基站邻居列表
    std::vector<uint16_t> GetNeighbors(uint16_t bs_addr);
    // 更新时间测量
    void UpdateSoundMeasure(uint16_t bs_addr, uint16_t neighbor_addr, uint32_t tof_us);
    // 计算基站在服务组内的声速均值
    float CalcBsSpeed(uint16_t bs_addr, const std::vector<uint16_t>& bs_group);

    // 获取基站的声学时隙编号，0xFF = 未找到
    uint8_t GetAcousticSlotOf(uint16_t bs_addr) const;

private:
    // ── 内部无锁方法 ──────────────────────────────────────────
    void ReleaseAcousticSlot_Unsafe(uint16_t bs_addr);
    void HandleDeviceOffline_Unsafe(uint16_t addr);
    void ReleaseNodeUWBSlots_Unsafe(uint16_t node_addr);

    // 找出与给定基站组有公共基站的在线节点（不含 node_addr 自身）
    std::vector<uint16_t> FindCompetitors_Unsafe(
        uint16_t node_addr,
        const std::vector<uint16_t>& bs_addrs);

    // 为节点列表按交替策略分配时隙，节点 i 持有 first+i, +i+N, ...
    void AllocateInterleaved_Unsafe(const std::vector<uint16_t>& node_addrs);

    // ── 成员 ──────────────────────────────────────────────────
    mutable std::mutex mutex_;

    std::map<uint16_t, std::shared_ptr<BaseStationInfo>> base_stations_;
    std::map<uint16_t, std::shared_ptr<NodeInfo>>        nodes_;
    std::map<uint16_t, BsPreConfig>                      bs_pre_config_;

    // 声学时隙占用（时隙编号 → 基站地址列表）
    std::array<std::vector<uint16_t>,
               GatewayConfig::ACOUSTIC_SLOT_COUNT> acoustic_slot_groups_;

    // UWB 时隙池（0~99，每秒重置）
    std::array<UwbSlotEntry,
               GatewayConfig::UWB_SLOT_COUNT> uwb_pool_;
    
    //相邻基站列表（基站地址 → 邻居基站地址列表）
    std::map<uint16_t, std::vector<uint16_t>> neighbor_map_;

    //声速时间记录
    std::map<std::pair<uint16_t, uint16_t>, uint32_t> tof_map_;
};

#endif // GATEWAY_RESOURCE_H
