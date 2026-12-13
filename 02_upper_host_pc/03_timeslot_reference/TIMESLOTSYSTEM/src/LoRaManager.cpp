/*
 * LoRaManager.cpp - LoRa通信管理器实现（Windows平台）
 */

#include "LoRaManager.h"
#include "UplinkFrameDecoder.h"
#include <iostream>
#include <iomanip>
#include <cstring>
#include <chrono>

const uint8_t LoRaManager::LORA_CHANNEL = 0x17;

// ================================================================
// 构造 / 析构
// ================================================================
LoRaManager::LoRaManager(const std::string& ip, uint16_t port, LoRaMode mode)
    : ip_(ip), port_(port), mode_(mode),
      socket_(INVALID_SOCKET), connected_(false), receiving_(false),
      print_packet_(true), sent_bytes_(0), received_bytes_(0), has_sent_(false)
{
    WSADATA wsaData;
    if (WSAStartup(MAKEWORD(2, 2), &wsaData) != 0)
        std::cerr << "[LoRa] WSAStartup 失败" << std::endl;
}

LoRaManager::~LoRaManager()
{
    Disconnect();
    WSACleanup();
}

// ================================================================
// 连接管理
// ================================================================
bool LoRaManager::Connect()
{
    std::lock_guard<std::mutex> lock(mutex_);

    if (connected_) {
        std::cout << "[LoRa] 已连接" << std::endl;
        return true;
    }

    if (!InitializeSocket()) return false;

    if (mode_ == LoRaMode::TCP) {
        std::cout << "[LoRa] TCP 连接 " << ip_ << ":" << port_ << " ..." << std::endl;

        struct sockaddr_in server{};
        server.sin_family = AF_INET;
        server.sin_port   = htons(port_);
        inet_pton(AF_INET, ip_.c_str(), &server.sin_addr);

        if (connect(socket_,
                    reinterpret_cast<struct sockaddr*>(&server),
                    sizeof(server)) == SOCKET_ERROR) {
            std::cerr << "[LoRa] TCP 连接失败: " << WSAGetLastError() << std::endl;
            CloseSocket();
            return false;
        }
        std::cout << "[LoRa] TCP 连接成功" << std::endl;
    } else {
        std::cout << "[LoRa] UDP 模式就绪 " << ip_ << ":" << port_ << std::endl;
    }

    connected_ = true;
    has_sent_ = false;
    return true;
}

void LoRaManager::Disconnect()
{
    std::lock_guard<std::mutex> lock(mutex_);
    if (!connected_) return;

    StopReceiving();
    CloseSocket();
    connected_ = false;
    std::cout << "[LoRa] 已断开" << std::endl;
}

bool LoRaManager::IsConnected() const
{
    return connected_;
}

// ================================================================
// 发送
// ================================================================
bool LoRaManager::SendBroadcast(const std::vector<uint8_t>& data)
{
    std::lock_guard<std::mutex> lock(mutex_);
    if (!connected_) {
        std::cerr << "[LoRa] 未连接" << std::endl;
        return false;
    }

    // LoRa透传包头：[ADDH=FF][ADDL=FF][CH]
    std::vector<uint8_t> packet;
    packet.push_back(0xFF);
    packet.push_back(0xFF);
    packet.push_back(LORA_CHANNEL);
    packet.insert(packet.end(), data.begin(), data.end());

    if (print_packet_) { std::cout << "[广播] "; PrintPacket(packet, true); }

    int sent = SendRaw(packet);
    if (sent == SOCKET_ERROR) {
        std::cerr << "[LoRa] 发送失败: " << WSAGetLastError() << std::endl;
        return false;
    }
    sent_bytes_ += sent;
    return true;
}

bool LoRaManager::SendUnicast16(uint16_t device_addr,
                                 const std::vector<uint8_t>& data)
{
    std::lock_guard<std::mutex> lock(mutex_);
    if (!connected_) {
        std::cerr << "[LoRa] 未连接" << std::endl;
        return false;
    }

    // LoRa透传包头：[ADDH][ADDL][CH]，地址高字节在前
    std::vector<uint8_t> packet;
    packet.push_back((device_addr >> 8) & 0xFF);  // ADDH
    packet.push_back(device_addr & 0xFF);          // ADDL
    packet.push_back(LORA_CHANNEL);
    packet.insert(packet.end(), data.begin(), data.end());

    if (print_packet_) {
        std::cout << "[单播→0x" << std::hex << std::setw(4) << std::setfill('0')
                  << device_addr << std::dec << "] ";
        PrintPacket(packet, true);
    }

    int sent = SendRaw(packet);
    if (sent == SOCKET_ERROR) {
        std::cerr << "[LoRa] 发送失败: " << WSAGetLastError() << std::endl;
        return false;
    }
    sent_bytes_ += sent;
    return true;
}

// ================================================================
// 接收管理
// ================================================================
void LoRaManager::SetReceiveCallback(LoRaReceiveCallback callback)
{
    receive_callback_ = callback;
}

void LoRaManager::StartReceiving()
{
    if (receiving_) return;
    receiving_ = true;
    receive_thread_ = std::thread(&LoRaManager::ReceiveLoop, this);
    std::cout << "[LoRa] 开始接收" << std::endl;
}

void LoRaManager::StopReceiving()
{
    if (!receiving_) return;
    receiving_ = false;
    if (receive_thread_.joinable())
        receive_thread_.join();
    std::cout << "[LoRa] 停止接收" << std::endl;
}

// ================================================================
// 配置 / 统计
// ================================================================
void LoRaManager::SetPrintPacket(bool enable)
{
    print_packet_ = enable;
}

uint64_t LoRaManager::GetSentBytes() const     { return sent_bytes_; }
uint64_t LoRaManager::GetReceivedBytes() const { return received_bytes_; }

// ================================================================
// 内部实现
// ================================================================
bool LoRaManager::InitializeSocket()
{
    if (mode_ == LoRaMode::TCP)
        socket_ = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    else
        socket_ = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);

    if (socket_ == INVALID_SOCKET) {
        std::cerr << "[LoRa] 创建 Socket 失败: " << WSAGetLastError() << std::endl;
        return false;
    }

    // 接收超时 1 秒，供接收线程退出检测
    DWORD timeout = 1000;
    setsockopt(socket_, SOL_SOCKET, SO_RCVTIMEO,
               reinterpret_cast<const char*>(&timeout), sizeof(timeout));
    return true;
}

void LoRaManager::CloseSocket()
{
    if (socket_ != INVALID_SOCKET) {
        closesocket(socket_);
        socket_ = INVALID_SOCKET;
    }
}

int LoRaManager::SendRaw(const std::vector<uint8_t>& packet)
{
    // Both unicast and broadcast hold mutex_ while calling SendRaw.
    // Enforce the measured LoRa module gap across every downlink source.
    if (has_sent_)
        std::this_thread::sleep_until(last_send_time_ +
                                      std::chrono::milliseconds(4300));

    int sent = SOCKET_ERROR;
    if (mode_ == LoRaMode::TCP) {
        size_t total = 0;
        while (total < packet.size()) {
            int chunk = send(socket_,
                             reinterpret_cast<const char*>(packet.data() + total),
                             static_cast<int>(packet.size() - total), 0);
            if (chunk == SOCKET_ERROR || chunk == 0) {
                sent = SOCKET_ERROR;
                break;
            }
            total += static_cast<size_t>(chunk);
            sent = static_cast<int>(total);
        }
    } else {
        struct sockaddr_in dest{};
        dest.sin_family = AF_INET;
        dest.sin_port   = htons(port_);
        inet_pton(AF_INET, ip_.c_str(), &dest.sin_addr);
        sent = sendto(socket_,
                      reinterpret_cast<const char*>(packet.data()),
                      static_cast<int>(packet.size()),
                      0, reinterpret_cast<struct sockaddr*>(&dest),
                      sizeof(dest));
    }
    has_sent_ = true;
    last_send_time_ = std::chrono::steady_clock::now();
    return sent;
}

void LoRaManager::ReceiveLoop()
{
    char buffer[1024];
    UplinkFrameDecoder decoder;

    while (receiving_) {
        int received = 0;

        if (mode_ == LoRaMode::TCP) {
            received = recv(socket_, buffer, sizeof(buffer), 0);
        } else {
            struct sockaddr_in from{};
            int from_len = sizeof(from);
            received = recvfrom(socket_, buffer, sizeof(buffer), 0,
                                reinterpret_cast<struct sockaddr*>(&from),
                                &from_len);
        }

        if (received > 0) {
            received_bytes_ += received;
            auto frames = decoder.Feed(
                reinterpret_cast<const uint8_t*>(buffer),
                static_cast<size_t>(received));
            for (const auto& frame : frames) {
                if (print_packet_) PrintPacket(frame, false);
                if (receive_callback_) receive_callback_(frame);
            }

        } else if (received == SOCKET_ERROR) {
            int err = WSAGetLastError();
            if (err != WSAETIMEDOUT && err != WSAEWOULDBLOCK) {
                std::cerr << "[LoRa] 接收错误: " << err << std::endl;
                break;
            }
        }
    }
}

void LoRaManager::PrintPacket(const std::vector<uint8_t>& data,
                               bool is_send) const
{
    std::cout << (is_send ? "[发送] " : "[接收] ");
    for (auto b : data)
        std::cout << std::hex << std::setw(2) << std::setfill('0')
                  << static_cast<int>(b) << " ";
    std::cout << std::dec << "(len=" << data.size() << ")" << std::endl;
}
