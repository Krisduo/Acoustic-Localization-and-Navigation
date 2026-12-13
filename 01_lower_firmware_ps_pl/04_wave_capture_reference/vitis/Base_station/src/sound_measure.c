/*
 * sound_measure.c - 声速测量模块实现(基站)
 */

#include "../inc/sound_measure.h"
#include "../inc/lora_send.h"
#include "../inc/lora_control.h"
#include "../inc/protocol.h"
#include "../inc/axi_timer.h"
#include "../inc/slot_ctrl.h"

extern LoraConfig lora_config;
extern utc_time_t g_utc;
/* ================================================================
 * 内部状态
 * ================================================================ */

/* 邻居列表(由网关下发) */
static uint16_t s_neighbors[BS_NEIGHBOR_MAX];
static uint8_t  s_neighbor_count = 0;

/* 飞行时间记录(与邻居列表一一对应) */
static uint32_t s_tof_us[BS_NEIGHBOR_MAX];
static uint8_t  s_received[BS_NEIGHBOR_MAX];  /* 1=已收到,0=未收到 */
static uint8_t  s_received_count = 0;
// 声学时隙 -> 发送方地址映射表
static uint16_t s_slot_to_sender[ACOUSTIC_SLOT_COUNT] = {0};
// 收齐轮次计数器,每 SOUND_SPEED_REPORT_EVERY 轮上报一次 
#define SOUND_SPEED_REPORT_EVERY  33u
static uint8_t s_round_count = 0;
/* ================================================================
 * 内部辅助
 * ================================================================ */

/* 清零本轮测量数据 */
static void reset_measurements(void)
{
    memset(s_tof_us,    0, sizeof(s_tof_us));
    memset(s_received,  0, sizeof(s_received));
    s_received_count = 0;
}

/* ================================================================
 * 接口实现
 * ================================================================ */

void sound_measure_init(void)
{
    s_neighbor_count = 0;
    memset(s_neighbors, 0, sizeof(s_neighbors));
    reset_measurements();
    // 打印：模块初始化完成
    xil_printf("[sound_measure] init done\r\n");
}

void sound_measure_set_neighbors(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < 1) return;

    uint8_t cnt = payload[0];
    if (cnt > BS_NEIGHBOR_MAX) 
    {
        // 打印：邻居数量超过上限
        xil_printf("[sound_measure] neighbor count %d exceeds limit, truncate\r\n", cnt);
        cnt = BS_NEIGHBOR_MAX;
    }

    /* 校验载荷长度:1(count) + cnt×2(addr) */
    if (len < 1u + cnt * BS_NEIGHBOR_ENTRY_SIZE) 
    {
        // 打印：载荷长度不足
        xil_printf("[sound_measure] neighbor list payload too short: %d\r\n", len);
        return;
    }

    //清空旧映射表
    memset(s_slot_to_sender, 0, sizeof(s_slot_to_sender));
    
    const uint8_t *p = payload + 1;
    for (uint8_t i = 0; i < cnt; i++) 
    {
        uint16_t addr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
        uint8_t  slot = p[2];
        p += BS_NEIGHBOR_ENTRY_SIZE;

        s_neighbors[i] = addr;
        if (slot < ACOUSTIC_SLOT_COUNT) 
        {
            s_slot_to_sender[slot] = addr;
        }
    }
    s_neighbor_count = cnt;
    reset_measurements();

    // 打印：邻居列表已更新
    xil_printf("[sound_measure] neighbor list updated, total %d neighbors:\r\n", cnt);
    for (uint8_t i = 0; i < cnt; i++) 
    {
        // 打印：邻居列表单项
        xil_printf("  [%d] 0x%04X\r\n", i, s_neighbors[i]);
    }

    // 打印声学时隙 -> 发送方地址映射表
    // xil_printf("[sound_measure] 时隙->发送方映射:\r\n");
    // for (uint8_t slot = 0; slot < ACOUSTIC_SLOT_COUNT; slot++) 
    // {
    //     if (s_slot_to_发送er[slot] != 0) {
    //         uint8_t uwb_start = slot * 10;
    //         uint8_t uwb_end   = uwb_start + 9;
    //         xil_printf("  两个状态 %d (UWB %d~%d) -> 0x%04X\r\n",
    //                    slot, uwb_start, uwb_end, s_slot_to_发送er[slot]);
    //     }
    // }
}

void sound_measure_on_tof_ready(uint16_t neighbor_addr, uint32_t tof_us)
{
    if (s_neighbor_count == 0) {
        // 打印：尚未收到邻居列表，忽略测量数据
        xil_printf("[sound_measure] no neighbor list yet, ignore measure data\r\n");
        return;
    }

    /* 查找邻居编号 */
    int8_t idx = -1;
    for (uint8_t i = 0; i < s_neighbor_count; i++) 
    {
        if (s_neighbors[i] == neighbor_addr) 
        {
            idx = (int8_t)i;
            break;
        }
    }
    
    if (idx < 0) 
    {
        // 打印：收到非邻居基站数据，忽略
        xil_printf("[sound_measure] non-neighbor bs 0x%04X data, ignore\r\n", neighbor_addr);
        return;
    }

    /* 已收到过则覆盖(防止重复触发) */
    if (!s_received[idx]) {
        s_received[idx] = 1;
        s_received_count++;
    }
    s_tof_us[idx] = tof_us;

    // 打印：收到邻居基站测量数据
    xil_printf("[sound_measure] neighbor received 0x%04X tof=%lu us(%d/%d)\r\n",
               neighbor_addr, (unsigned long)tof_us,
               s_received_count, s_neighbor_count);

    /* 收齐所有邻居 -> 上报 */
    if (s_received_count >= s_neighbor_count) 
    {
        s_round_count++;
        if (s_round_count >= SOUND_SPEED_REPORT_EVERY) 
        {
            lora_send_sound_measure(lora_config.address, s_neighbors, s_tof_us, s_neighbor_count);
            s_round_count = 0;       // 重置计数
        } 
        else 
        {
            // 暂不上报
        }
        reset_measurements();        // 每轮都清空
    }
}

uint8_t sound_measure_get_neighbor_count(void)
{
    return s_neighbor_count;
}

uint16_t sound_measure_get_sender_by_slot(uint8_t acoustic_slot)
{
    if (acoustic_slot < ACOUSTIC_SLOT_COUNT) {
        return s_slot_to_sender[acoustic_slot];
    }
    return 0;
}

uint16_t sound_measure_get_sender_by_time(void)
{
    uint8_t acoustic_slot = slot_ctrl_bs_get_acoustic_slot();
    return sound_measure_get_sender_by_slot(acoustic_slot);
}
