#include "../inc/LoRaManager.h"

#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <iostream>
#include <mutex>
#include <thread>
#include <vector>

using namespace std::chrono_literals;

static std::vector<uint8_t> join_frame(uint16_t src)
{
    return {0x00, 0x00, static_cast<uint8_t>(src),
            static_cast<uint8_t>(src >> 8), 0x01,
            0x01, 0x00, 0x00, 0x00, 0x02};
}

static bool run_case(bool split)
{
    SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = 0;
    if (bind(listener, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0 ||
        listen(listener, 1) != 0) return false;

    int address_len = sizeof(address);
    getsockname(listener, reinterpret_cast<sockaddr*>(&address), &address_len);
    LoRaManager manager("127.0.0.1", ntohs(address.sin_port));
    if (!manager.Connect()) return false;
    SOCKET peer = accept(listener, nullptr, nullptr);
    if (peer == INVALID_SOCKET) return false;

    std::mutex mutex;
    std::condition_variable changed;
    std::vector<std::vector<uint8_t>> frames;
    manager.SetPrintPacket(false);
    manager.SetReceiveCallback([&](const std::vector<uint8_t>& frame) {
        std::lock_guard<std::mutex> lock(mutex);
        frames.push_back(frame);
        changed.notify_all();
    });
    manager.StartReceiving();

    auto first = join_frame(0x1000);
    auto second = join_frame(0x1001);
    if (split) {
        send(peer, reinterpret_cast<const char*>(first.data()), 3, 0);
        std::this_thread::sleep_for(100ms);
        send(peer, reinterpret_cast<const char*>(first.data() + 3),
             static_cast<int>(first.size() - 3), 0);
    } else {
        first.insert(first.end(), second.begin(), second.end());
        send(peer, reinterpret_cast<const char*>(first.data()),
             static_cast<int>(first.size()), 0);
        first = join_frame(0x1000);
    }

    {
        std::unique_lock<std::mutex> lock(mutex);
        changed.wait_for(lock, 500ms, [&] { return frames.size() >= (split ? 1u : 2u); });
    }
    manager.Disconnect();
    closesocket(peer);
    closesocket(listener);

    if (split) return frames.size() == 1 && frames[0] == first;
    return frames.size() == 2 && frames[0] == first && frames[1] == second;
}

int main()
{
    WSADATA wsa{};
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return 2;
    const bool coalesced = run_case(false);
    const bool split = run_case(true);
    WSACleanup();
    if (!coalesced) std::cerr << "FAIL: coalesced frames were not separated\n";
    if (!split) std::cerr << "FAIL: split frame was not reassembled\n";
    return coalesced && split ? 0 : 1;
}
