#include <atomic>
#include <condition_variable>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include "../inc/LoRaManager.h"
#include "../inc/GatewayResource.h"
#include "../inc/Protocol.h"

// Exercise the existing scheduler entry point without changing the public API.
#define private public
#include "../inc/GatewayServer.h"
#undef private

#include <chrono>
#include <iostream>

using namespace std::chrono;

int main()
{
    WSADATA wsa{};
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return 2;
    SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = 0;
    if (bind(listener, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0 ||
        listen(listener, 1) != 0) return 2;
    int address_len = sizeof(address);
    getsockname(listener, reinterpret_cast<sockaddr*>(&address), &address_len);

    GatewayServer gateway("127.0.0.1", ntohs(address.sin_port));
    if (!gateway.Start()) return 2;
    SOCKET peer = accept(listener, nullptr, nullptr);
    if (peer == INVALID_SOCKET) return 2;
    DWORD timeout = 500;
    setsockopt(peer, SOL_SOCKET, SO_RCVTIMEO,
               reinterpret_cast<const char*>(&timeout), sizeof(timeout));

    gateway.SendTimeSync(GatewayConfig::ADDR_BROADCAST);
    char buffer[256];
    size_t first_len = 0;
    const auto first_deadline = steady_clock::now() + seconds(2);
    while (first_len < 16 && steady_clock::now() < first_deadline) {
        int count = recv(peer, buffer, sizeof(buffer), 0);
        if (count > 0) first_len += static_cast<size_t>(count);
    }
    if (first_len != 16) {
        std::cerr << "FAIL: first periodic time sync was not sent\n";
        return 1;
    }

    // Simulate several 60-second scheduler requests while the TX worker is
    // waiting for the measured 4.3-second radio interval.
    for (int i = 0; i < 5; ++i)
        gateway.SendTimeSync(GatewayConfig::ADDR_BROADCAST);

    size_t queued_broadcasts = 0;
    {
        std::lock_guard<std::mutex> lock(gateway.tx_mutex_);
        for (const auto& job : gateway.tx_queue_)
            if (job.dst == GatewayConfig::ADDR_BROADCAST &&
                job.type == MessageType::MSG_TIME_SYNC)
                ++queued_broadcasts;
    }

    const auto deadline = steady_clock::now() + seconds(10);
    size_t received_bytes = first_len;
    while (steady_clock::now() < deadline) {
        int count = recv(peer, buffer, sizeof(buffer), 0);
        if (count > 0) received_bytes += static_cast<size_t>(count);
    }

    gateway.Stop();
    closesocket(peer);
    closesocket(listener);
    WSACleanup();

    if (queued_broadcasts != 1 || received_bytes != 32) {
        std::cerr << "FAIL: queued=" << queued_broadcasts
                  << " sent_frames=" << received_bytes / 16
                  << "; expected one pending and two total broadcasts\n";
        return 1;
    }
    return 0;
}
