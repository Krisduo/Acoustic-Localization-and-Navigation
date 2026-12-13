/*
 * main.cpp - 网关主程序
 *
 */

#include "GatewayServer.h"
#include "GatewayResource.h"
#include "Protocol.h"
#include <iostream>
#include <iomanip>
#include <sstream>
#include <csignal>
#include <atomic>
#include <thread>
#include <chrono>
#include <ctime>

/* ================================================================
 * LoRa 连接参数
 * ================================================================ */
static const std::string LORA_IP   = "192.168.4.101";
static const uint16_t    LORA_PORT = 8886;

/* ================================================================
 * 基站预配置
 * ★ 根据实际部署修改地址、声学时隙、坐标
 * ================================================================ */
struct BsConfig {
    uint16_t addr;
    uint8_t  acoustic_slot;
    float    x, y, z;
};

static const BsConfig BS_CONFIG[] = {
    { 0x0001, 0,  -9.92f,  6.72f, 1.098f }, //9.92,6.72
    { 0x0002, 1, 0.0f,  6.72f, 1.087f },
    { 0x0003, 2, 0.0f, 0.0f, 1.126f },  
    { 0x0004, 3,  -9.92f, 0.0f, 1.112f }
};
static const int BS_COUNT = sizeof(BS_CONFIG) / sizeof(BS_CONFIG[0]);

/* ================================================================
 * 全局退出标志（Ctrl+C 处理）
 * ================================================================ */
static std::atomic<bool> g_running(true);

static void signal_handler(int)
{
    g_running = false;
}

/* ================================================================
 * 打印辅助
 * ================================================================ */
static std::string now_str()
{
    auto t  = std::chrono::system_clock::now();
    auto tt = std::chrono::system_clock::to_time_t(t);  
    auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                  t.time_since_epoch()).count() % 1000;
    std::tm tm_buf{};
#ifdef _WIN32
    localtime_s(&tm_buf, &tt);
#else
    localtime_r(&tt, &tm_buf);
#endif
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%02d:%02d:%02d.%03lld",
                  tm_buf.tm_hour, tm_buf.tm_min, tm_buf.tm_sec,
                  (long long)ms);
    return buf;
}

static void log(const std::string& tag, const std::string& msg)
{
    std::cout << "[" << now_str() << "] [" << tag << "] " << msg << std::endl;
}

/* ================================================================
 * GatewayServer 回调扩展
 * 通过继承覆盖打印相关接口（最小侵入，不修改 GatewayServer 内部）
 *
 * 注：GatewayServer 内部已有基础打印，这里额外提供节点消息的
 * 格式化摘要打印，方便现场调试观察。
 * ================================================================ */
class GatewayServerWithLog : public GatewayServer {
public:
    GatewayServerWithLog(const std::string& ip, uint16_t port,
                          GatewayResource* res_ref)
        : GatewayServer(ip, port), res_(res_ref) {}

private:
    GatewayResource* res_;
};

/* ================================================================
 * main
 * ================================================================ */
int main()
{
    std::signal(SIGINT,  signal_handler);
    std::signal(SIGTERM, signal_handler);

    std::cout << "========================================" << std::endl;
    std::cout << " 网关启动" << std::endl;
    std::cout << " LoRa: " << LORA_IP << ":" << LORA_PORT << std::endl;
    std::cout << " 基站数: " << BS_COUNT << std::endl;
    std::cout << "========================================" << std::endl;

    /* ── 创建服务器 ───────────────────────────────────────────  */
    GatewayServer server (LORA_IP, LORA_PORT);
    GatewayResource* res = server.GetResourceManager();

    /* ── 预配置基站 ─────────────────────────────────────────── */
    std::cout << "\n[预配置] 开始配置基站..." << std::endl;
    for (int i = 0; i < BS_COUNT; i++) {
        res->PreConfigBaseStation(BS_CONFIG[i].addr,
                                  BS_CONFIG[i].acoustic_slot,
                                  BS_CONFIG[i].x,
                                  BS_CONFIG[i].y,
                                  BS_CONFIG[i].z);
        std::cout << "  BS[" << i << "]"
                  << " addr=0x" << std::hex << std::setw(4)
                  << std::setfill('0') << BS_CONFIG[i].addr << std::dec
                  << " 声学时隙=" << (int)BS_CONFIG[i].acoustic_slot
                  << " 坐标=("
                  << BS_CONFIG[i].x << ", "
                  << BS_CONFIG[i].y << ", "
                  << BS_CONFIG[i].z << ")" << std::endl;
    }

    /* ── 计算基站邻居关系（声速自校订）────────────────────── */
    std::cout << "\n[邻居计算] 根据坐标自动计算基站邻居关系..." << std::endl;
    res->CalcNeighbors();

    /* ── 启动服务器 ─────────────────────────────────────────── */
    std::cout << "\n[启动] 连接 LoRa 服务..." << std::endl;
    if (!server.Start()) {
        std::cerr << "[错误] 服务器启动失败，检查 LoRa 连接地址: "
                  << LORA_IP << ":" << LORA_PORT << std::endl;
        return 1;
    }

    std::cout << "\n========================================" << std::endl;
    std::cout << " 网关运行中，等待设备接入..." << std::endl;
    std::cout << " 按 Ctrl+C 退出" << std::endl;
    std::cout << "========================================\n" << std::endl;

    /* ================================================================
     * 主循环：周期性打印在线设备摘要
     * 详细的消息打印由 GatewayServer 内部各 Handle* 函数负责
     * ================================================================ */
    uint32_t loop_cnt = 0;
    while (g_running) {
        std::this_thread::sleep_for(std::chrono::milliseconds(200));
        loop_cnt++;

        /* 每 30 秒打印一次在线设备摘要 */
        if (loop_cnt % 150 == 0) {
            auto online_nodes = res->GetAllOnlineNodeAddrs();
            std::cout << "\n──── 在线节点摘要 [" << now_str() << "] ────" << std::endl;
            if (online_nodes.empty()) 
            {
                std::cout << "  （暂无在线节点）" << std::endl;
            } else 
            {
                for (uint16_t addr : online_nodes) {
                    NodeInfo* n = res->GetNode(addr);
                    if (!n) continue;
                    std::cout << "  节点 0x" << std::hex << std::setw(4)
                              << std::setfill('0') << addr << std::dec
                              << "  坐标=(" << std::fixed
                              << std::setprecision(2)
                              << n->x << ", " << n->y << ", " << n->z << ")"
                              << "  基站组: [";
                    for (size_t i = 0; i < n->bound_bs_list.size(); i++) {
                        if (i) std::cout << ", ";
                        std::cout << "0x" << std::hex << n->bound_bs_list[i]
                                  << std::dec;
                    }
                    std::cout << "]" << std::endl;
                }
            }

            auto online_bs = res->GetAllOnlineBaseStationAddrs();
            if (online_bs.empty()) {
                std::cout << "  （暂无在线基站）" << std::endl;
            } else {
                for (uint16_t addr : online_bs) {
                    BaseStationInfo* bs = res->GetBaseStation(addr);
                    if (!bs) continue;
                    std::cout << "  [基站] 0x" << std::hex << std::setw(4) << std::setfill('0') << addr << std::dec
                            << "  坐标=(" << std::fixed << std::setprecision(2) << bs->x << ", " << bs->y << ", " << bs->z << ")"
                            << "  声学时隙=" << (int)bs->acoustic_slot
                            << "  在线状态=" << (bs->is_online ? "在线" : "离线")
                            << std::endl;
                }
            }
            
            std::cout << "──────────────────────────────────────\n" << std::endl;
        }
    }

    std::cout << "\n[main] 收到退出信号，停止服务器..." << std::endl;
    server.Stop();
    std::cout << "[main] 已退出。" << std::endl;
    return 0;
}