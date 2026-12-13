/*
 * GatewayServer.h - 网关服务器类定义
 */

#ifndef GATEWAY_SERVER_H
#define GATEWAY_SERVER_H

#include "LoRaManager.h"
#include "GatewayResource.h"
#include "Protocol.h"
#include <memory>
#include <thread>
#include <atomic>
#include <map>
#include <deque>
#include <mutex>
#include <condition_variable>
#include <vector>
#include <string>

// 节点入网阶段
enum class JoinPhase : uint8_t {
    WAIT_INIT_LOC,   // 尚无可用基站，等待初始坐标或下一次请求
    WAIT_GROUP_SENT  // 基站组已排队，等待物理发送
};

class GatewayServer {
public:
    GatewayServer(const std::string& lora_ip, uint16_t lora_port);
    ~GatewayServer();

    bool Start();
    void Stop();

    GatewayResource* GetResourceManager() const {
        return resource_manager_.get();
    }

private:
    // ── 调度线程 ──────────────────────────────────────────────
    void SchedulerThreadFunc();
    void TransmitThreadFunc();
    uint64_t BeginNodeJoin(uint16_t node_addr);
    uint64_t BeginBaseStationJoin(uint16_t bs_addr);
    void QueueBaseStationJoin(uint16_t bs_addr, uint64_t generation,
                              uint8_t acoustic_slot,
                              const std::vector<uint16_t>& neighbors);
    void QueueNodeJoin(uint16_t node_addr, uint64_t generation,
                       const std::vector<uint16_t>& bs_addrs,
                       const GatewayConfig::SlotDesc& slot_desc);
    void QueueJoinGroup(uint16_t node_addr, uint64_t generation,
                        const std::vector<uint16_t>& bs_addrs,
                        const GatewayConfig::SlotDesc& slot_desc);
    void RefreshCompetitorAllocations(const std::vector<uint16_t>& addrs);

    // ── LoRa 接收入口 ─────────────────────────────────────────
    void OnDataReceived(const std::vector<uint8_t>& data);

    // ── 消息处理 ──────────────────────────────────────────────
    void HandleJoinRequest (uint16_t src, const std::vector<uint8_t>& payload);
    void HandleHeartbeat   (uint16_t src, const std::vector<uint8_t>& payload);
    void HandleCoordReport (uint16_t src, const std::vector<uint8_t>& payload);
    void HandleLeaveRequest(uint16_t src, const std::vector<uint8_t>& payload);
    void HandleSoundMeasure(uint16_t src, const std::vector<uint8_t>& payload);
    void HandleRawTof      (uint16_t src, const std::vector<uint8_t>& payload);
    
    // ── 发送封装 ──────────────────────────────────────────────
    void SendFrame(uint16_t dst, MessageType type,
                   const std::vector<uint8_t>& payload);

    void SendJoinResponse   (uint16_t dst, bool accepted);
    void SendTimeSync       (uint16_t dst);
    void SendAcousticSlot   (uint16_t bs_addr, uint8_t slot_idx);
    void SendBsServiceGroup (uint16_t node_addr,
                             const std::vector<uint16_t>& bs_addrs,
                             const GatewayConfig::SlotDesc& slot_desc);
    void SendUWBAllocUpdate (uint16_t node_addr,
                             const std::vector<uint16_t>& bs_addrs,
                             const GatewayConfig::SlotDesc& slot_desc);

    // 下发邻居列表（基站入网时调用）
    void SendNeighborList(uint16_t bs_addr,
                          const std::vector<uint16_t>& neighbors);
    // 向节点下发各服务基站对应声速
    void SendSoundSpeed(uint16_t node_addr,
                        const std::vector<uint16_t>& bs_group);
                        
    // ── 成员 ──────────────────────────────────────────────────
    std::unique_ptr<LoRaManager>     lora_manager_;
    std::unique_ptr<GatewayResource> resource_manager_;

    std::atomic<bool> running_;
    std::thread       scheduler_thread_;
    std::thread       transmit_thread_;

    struct PendingFrame {
        uint16_t dst;
        MessageType type;
        std::vector<uint8_t> payload;
        uint64_t generation = 0;  // 0 means independent of a node join
        bool completes_join = false;
        bool completes_station_join = false;
    };
    std::mutex tx_mutex_;
    std::condition_variable tx_changed_;
    std::deque<PendingFrame> tx_queue_;
    std::map<uint16_t, uint64_t> join_generation_;
    uint16_t active_join_addr_ = 0;
    uint64_t active_join_generation_ = 0;
    bool tx_running_ = false;
    void InsertJoinBatchLocked(uint16_t addr, uint64_t generation,
                               std::vector<PendingFrame> batch);

    std::map<uint16_t, JoinPhase> join_phase_map_;

    // 监控转发
    SOCKET monitor_server_ = INVALID_SOCKET;
    SOCKET monitor_client_ = INVALID_SOCKET;
    std::mutex monitor_mutex_;
    void   InitMonitorServer();
    void   ForwardToMonitor(const std::vector<uint8_t>& frame);
};

#endif // GATEWAY_SERVER_H
