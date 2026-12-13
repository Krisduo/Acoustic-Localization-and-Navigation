/*
 * LoRaManager.h - LoRa通信管理器（Windows平台，TCP/UDP）
 * 负责底层socket连接、帧收发、接收回调。
 * 消息类型定义统一使用 Protocol.h 中的 MessageType，本文件不重复定义。
 */

#ifndef LORA_MANAGER_H
#define LORA_MANAGER_H

#include <string>
#include <vector>
#include <functional>
#include <thread>
#include <atomic>
#include <mutex>
#include <chrono>
#include <winsock2.h>
#include <ws2tcpip.h>

// LoRa通信模式
enum class LoRaMode {
    TCP,
    UDP
};

// 接收回调函数类型
using LoRaReceiveCallback = std::function<void(const std::vector<uint8_t>&)>;

class LoRaManager {
public:
    LoRaManager(const std::string& ip, uint16_t port,
                LoRaMode mode = LoRaMode::TCP);
    ~LoRaManager();

    // ── 连接管理 ──────────────────────────────────────────────
    bool Connect();
    void Disconnect();
    bool IsConnected() const;

    // ── 发送 ──────────────────────────────────────────────────
    bool SendBroadcast(const std::vector<uint8_t>& data);
    bool SendUnicast16(uint16_t device_addr, const std::vector<uint8_t>& data);

    // ── 接收 ──────────────────────────────────────────────────
    void SetReceiveCallback(LoRaReceiveCallback callback);
    void StartReceiving();
    void StopReceiving();

    // ── 配置 ──────────────────────────────────────────────────
    void SetPrintPacket(bool enable);

    // ── 统计 ──────────────────────────────────────────────────
    uint64_t GetSentBytes()     const;
    uint64_t GetReceivedBytes() const;

private:
    bool InitializeSocket();
    void CloseSocket();
    void ReceiveLoop();
    void PrintPacket(const std::vector<uint8_t>& data, bool is_send) const;
    int  SendRaw(const std::vector<uint8_t>& packet);

    std::string ip_;
    uint16_t    port_;
    LoRaMode    mode_;

    SOCKET      socket_;
    bool        connected_;
    std::atomic<bool> receiving_;

    std::thread           receive_thread_;
    LoRaReceiveCallback   receive_callback_;

    mutable std::mutex mutex_;
    bool               print_packet_;

    uint64_t sent_bytes_;
    uint64_t received_bytes_;
    bool has_sent_;
    std::chrono::steady_clock::time_point last_send_time_;

    // LoRa透传信道号（根据模块配置决定）
    static const uint8_t LORA_CHANNEL;
};

#endif // LORA_MANAGER_H
