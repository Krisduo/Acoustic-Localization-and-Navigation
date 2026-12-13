#include "../inc/LoRaManager.h"

#include <chrono>
#include <cstdint>
#include <iostream>
#include <vector>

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

    LoRaManager manager("127.0.0.1", ntohs(address.sin_port));
    manager.SetPrintPacket(false);
    if (!manager.Connect()) return 2;
    SOCKET peer = accept(listener, nullptr, nullptr);
    if (peer == INVALID_SOCKET) return 2;

    const std::vector<uint8_t> frame = {0x00, 0x10, 0x00, 0x00, 0x02, 0x00, 0x00};
    const auto start = std::chrono::steady_clock::now();
    const bool first = manager.SendUnicast16(0x1000, frame);
    const bool second = manager.SendUnicast16(0x1000, frame);
    const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - start).count();

    manager.Disconnect();
    closesocket(peer);
    closesocket(listener);
    WSACleanup();

    if (!first || !second || elapsed < 4200) {
        std::cerr << "FAIL: consecutive downlinks took only " << elapsed
                  << " ms; expected at least 4300 ms between transmissions\n";
        return 1;
    }
    return 0;
}
