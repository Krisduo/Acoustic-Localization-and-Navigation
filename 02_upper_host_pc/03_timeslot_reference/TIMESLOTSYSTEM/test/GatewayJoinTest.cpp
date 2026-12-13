#include "../inc/GatewayServer.h"

#include <chrono>
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>

using namespace std::chrono;

int main(int argc, char** argv)
{
    const bool repeat = argc > 1 && std::string(argv[1]) == "repeat";
    const bool station = argc > 1 && std::string(argv[1]) == "station";
    const bool two_nodes = argc > 1 && std::string(argv[1]) == "two_nodes";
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
    auto* resources = gateway.GetResourceManager();
    resources->PreConfigBaseStation(0x0001, 0, 0.0f, 0.0f, 0.0f);
    if (!station) {
        resources->RegisterBaseStation(0x0001, 1);
        resources->MarkBaseStationOnline(0x0001);
    }
    if (!gateway.Start()) return 2;
    SOCKET peer = accept(listener, nullptr, nullptr);
    if (peer == INVALID_SOCKET) return 2;

    DWORD timeout = 500;
    setsockopt(peer, SOL_SOCKET, SO_RCVTIMEO,
               reinterpret_cast<const char*>(&timeout), sizeof(timeout));
    // Uplink application frame: gateway <- node 0x1000, JOIN_REQUEST.
    const uint8_t request[] = {0x00, 0x00, uint8_t(station ? 0x01 : 0x00),
                               uint8_t(station ? 0x00 : 0x10), 0x01,
                               0x01, 0x00, 0x00, 0x00, uint8_t(station ? 0x01 : 0x02)};
    send(peer, reinterpret_cast<const char*>(request), sizeof(request), 0);
    if (repeat) {
        Sleep(1000);
        send(peer, reinterpret_cast<const char*>(request), sizeof(request), 0);
    } else if (two_nodes) {
        Sleep(1000);
        uint8_t second_request[sizeof(request)];
        std::copy(std::begin(request), std::end(request), second_request);
        second_request[2] = 0x01;
        send(peer, reinterpret_cast<const char*>(second_request), sizeof(second_request), 0);
    }

    std::vector<uint8_t> received;
    std::vector<uint8_t> types;
    std::vector<uint16_t> destinations;
    uint8_t group_count = 0;
    uint8_t group_step = 0;
    const auto deadline = steady_clock::now() + seconds(station ? 17 : repeat ? 11 : 12);
    while (steady_clock::now() < deadline && types.size() < (station ? 4u : repeat ? 2u : 3u)) {
        char chunk[256];
        int count = recv(peer, chunk, sizeof(chunk), 0);
        if (count > 0)
            received.insert(received.end(), chunk, chunk + count);
        while (received.size() >= 8) {
            const uint8_t type = received[7]; // fixed-send prefix(3) + header type offset(4)
            size_t payload_len = 0;
            if (type == 0x02) payload_len = 2;
            else if (type == 0x03) payload_len = 8;
            else if (type == 0x04) payload_len = 1;
            else if (type == 0x0A) payload_len = 64;
            else if (type == 0x0B) {
                if (received.size() < 9) break;
                payload_len = 1 + 3 * received[8];
            }
            else break;
            const size_t full_len = 3 + 5 + payload_len;
            if (received.size() < full_len) break;
            if (type == 0x0A) {
                group_count = received[8];
                group_step = received[full_len - 2];
            }
            types.push_back(type);
            destinations.push_back(uint16_t(received[3]) | (uint16_t(received[4]) << 8));
            received.erase(received.begin(), received.begin() + full_len);
        }
    }

    gateway.Stop();
    closesocket(peer);
    closesocket(listener);
    WSACleanup();
    if (two_nodes) {
        if (types.size() >= 3 &&
            std::vector<uint16_t>(destinations.begin(), destinations.begin() + 3) ==
                std::vector<uint16_t>({0x1000, 0x1000, 0x1000}) &&
            group_step == 2) return 0;
        std::cerr << "FAIL: second node interrupted first join or left stale slot step="
                  << int(group_step) << "\n";
        return 1;
    }
    if (station) {
        if (types == std::vector<uint8_t>({0x02, 0x03, 0x04, 0x0B})) return 0;
        std::cerr << "FAIL: station did not receive a complete join sequence; got";
        for (auto type : types) std::cerr << " 0x" << std::hex << int(type);
        std::cerr << "\n";
        return 1;
    }
    if (repeat) {
        if (types == std::vector<uint8_t>({0x02, 0x02})) return 0;
        std::cerr << "FAIL: retry did not replace pending old join messages; got";
        for (auto type : types) std::cerr << " 0x" << std::hex << int(type);
        std::cerr << "\n";
        return 1;
    }
    if (types != std::vector<uint8_t>({0x02, 0x03, 0x0A}) || group_count != 1) {
        std::cerr << "FAIL: expected JOIN_RESPONSE, TIME_SYNC, one-BS group "
                  << "without a coordinate report; got";
        for (auto type : types) std::cerr << " 0x" << std::hex << int(type);
        std::cerr << "\n";
        return 1;
    }
    return 0;
}
