/*
 * sound_speed.c - 声速管理模块实现(节点)
 */

#include "../inc/sound_speed.h"
#include "../inc/bs_group.h"

/* ================================================================
 * 内部状态
 * 最多存储 BS_GROUP_SIZE 个bs的声速
 * ================================================================ */
static struct {
    uint16_t addr;
    float    speed_mps;
} s_speeds[BS_GROUP_SIZE];

static uint8_t s_count = 0;
static volatile uint32_t s_invalid_slot_count, s_unmatched_slot_count, s_duplicate_slot_count;

/* ================================================================
 * 接口实现
 * ================================================================ */

void sound_speed_init(void)
{
    s_count = 0;
    for (uint8_t i = 0; i < BS_GROUP_SIZE; i++) {
        s_speeds[i].addr      = 0;
        s_speeds[i].speed_mps = SOUND_SPEED_DEFAULT;
    }
    uint32_t default_speed_int = (uint32_t)(SOUND_SPEED_DEFAULT * 1000);
    // 打印：模块初始化完成
    xil_printf("[sound_speed] init done,default sound speed %lu.%03lu m/s\r\n", default_speed_int / 1000, default_speed_int % 1000);
}

void sound_speed_update(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < 1) return;

    uint8_t cnt = payload[0];
    if (cnt > BS_GROUP_SIZE) cnt = BS_GROUP_SIZE;

    /* 校验载荷长度:1(bs_count) + cnt×SOUND_SPEED_ENTRY_SIZE */
    if (len < 1u + cnt * SOUND_SPEED_ENTRY_SIZE) {
        // 打印：载荷长度不足
        xil_printf("[sound_speed] payload too short: %d\r\n", len);
        return;
    }

    const uint8_t *p = payload + 1;
    for (uint8_t i = 0; i < cnt; i++) {
        uint16_t addr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
        float    spd;
        memcpy(&spd, p + 2, 4);
        p += SOUND_SPEED_ENTRY_SIZE;

        /* 查找已有记录更新,或写入新槽位 */
        uint8_t found = 0;
        for (uint8_t j = 0; j < s_count; j++) {
            if (s_speeds[j].addr == addr) {
                s_speeds[j].speed_mps = spd;
                found = 1;
                break;
            }
        }
        if (!found && s_count < BS_GROUP_SIZE) {
            s_speeds[s_count].addr      = addr;
            s_speeds[s_count].speed_mps = spd;
            s_count++;
        }

        //uint32_t speed_int = (uint32_t)(spd * 1000);
        //il_printf("[sound_speed] BS 0x%04X -> %lu.%03lu m/s\r\n", addr, speed_int / 1000, speed_int % 1000);
    }
}

float sound_speed_get(uint16_t bs_addr)
{
    for (uint8_t i = 0; i < s_count; i++) 
    {
        if (s_speeds[i].addr == bs_addr)
            return s_speeds[i].speed_mps;
    }
    return SOUND_SPEED_DEFAULT;
}

uint16_t sound_measure_get_sender_by_slot(uint8_t current_acoustic_slot)
{
    if (current_acoustic_slot >= ACOUSTIC_SLOT_COUNT) {
        s_invalid_slot_count++;
        return 0;
    }

    uint16_t sender = 0;
    uint8_t matches = 0;
    uint8_t count = bs_group_get_count();
    for (uint8_t i = 0; i < count; i++) {
        const BsEntry *bs = bs_group_get(i);
        if (bs && bs->acoustic_slot == current_acoustic_slot) {
            sender = bs->addr;
            matches++;
        }
    }
    if (matches > 1) {
        s_duplicate_slot_count++;
        return 0;
    }
    if (matches == 0 || sender == 0) {
        s_unmatched_slot_count++;
        return 0;
    }
    return sender;
}

void sound_measure_get_map_counts(uint32_t *invalid, uint32_t *unmatched,
                                  uint32_t *duplicate)
{
    *invalid = s_invalid_slot_count;
    *unmatched = s_unmatched_slot_count;
    *duplicate = s_duplicate_slot_count;
}
