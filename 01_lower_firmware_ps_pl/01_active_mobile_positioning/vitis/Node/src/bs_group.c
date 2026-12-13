    /*
 * bs_group.c - bs服务组管理实现(节点)
 */

#include "../inc/bs_group.h"
#include<stdio.h>
/* ================================================================
 * 内部状态(双缓冲)
 * ================================================================ */
static BsEntry  s_bs_active [BS_GROUP_SIZE];
static BsEntry  s_bs_pending[BS_GROUP_SIZE];
static uint8_t  s_count_active  = 0;
static uint8_t  s_count_pending = 0;
 
static SlotDesc s_slot_active  = {0, 1, 0};
static SlotDesc s_slot_pending = {0, 1, 0};
 
static uint8_t  s_pending = 0;
static volatile uint32_t s_duplicate_config_count;
 
/* ================================================================
 * 接口实现
 * ================================================================ */
 
void bs_group_init(void)
{
    memset(s_bs_active,  0, sizeof(s_bs_active));
    memset(s_bs_pending, 0, sizeof(s_bs_pending));
    s_count_active  = 0;
    s_count_pending = 0;
    s_slot_active   = (SlotDesc){0, 1, 0};
    s_slot_pending  = (SlotDesc){0, 1, 0};
    s_pending       = 0;
}
 
void bs_group_parse(const uint8_t *payload, uint8_t len)
{
    if (!payload || len < BS_GROUP_PAYLOAD_LEN) 
    {
        // 打印：载荷长度不足
        xil_printf("[bs_group] payload too short: %d,expect %d,drop\r\n", len, BS_GROUP_PAYLOAD_LEN);
        return;
    }
 
    const uint8_t *p = payload;
 
    /* ── bs数量 ──────────────────────────────────────────── */
    uint8_t cnt = *p++;
    if (cnt > BS_GROUP_SIZE) {
        // 打印：基站数量超过上限
        xil_printf("[bs_group] bs_count=%d exceeds BS_GROUP_SIZE=%d,truncate\r\n",
                   cnt, BS_GROUP_SIZE);
        cnt = BS_GROUP_SIZE;
    }
 
    /* ── bs条目(每条15B)────────────────────────────────── */
    for (uint8_t i = 0; i < cnt; i++) {
        s_bs_pending[i].addr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
        memcpy(&s_bs_pending[i].x, p + 2,  4);
        memcpy(&s_bs_pending[i].y, p + 6,  4);
        memcpy(&s_bs_pending[i].z, p + 10, 4);
        s_bs_pending[i].acoustic_slot = p[14];    
        p += BS_ENTRY_SIZE;
    }
    /* 跳过未使用的bs条目槽位 */
    p += (BS_GROUP_SIZE - cnt) * BS_ENTRY_SIZE;
    s_count_pending = cnt;
 
    /* ── 时隙描述符(3B)───────────────────────────────────── */
    s_slot_pending.first_slot = *p++;
    s_slot_pending.step       = *p++;
    s_slot_pending.count      = *p++;
 
    s_pending = 1;
 
    // 打印：收到新服务组
    xil_printf("[bs_group] new service group received bs_count=%d "
               "first=%d step=%d count=%d,下一秒生效\r\n",
               cnt,
               s_slot_pending.first_slot,
               s_slot_pending.step,
               s_slot_pending.count);

    for (uint8_t i = 0; i < cnt; i++) 
    {
        // 打印：基站地址、坐标和声学时隙
        printf("BS[%d] addr=0x%04X x=%.2f y=%.2f z=%.2f, acoustic_slot = %d\r\n",
                   i, s_bs_pending[i].addr,
                   s_bs_pending[i].x,
                   s_bs_pending[i].y,
                   s_bs_pending[i].z,
                   s_bs_pending[i].acoustic_slot);
    }
}
 
void bs_group_apply(void)
{
    if (!s_pending) return;
 
    memcpy(s_bs_active, s_bs_pending, sizeof(BsEntry) * s_count_pending);
    s_count_active = s_count_pending;
    s_slot_active  = s_slot_pending;
    s_pending      = 0;
 
    for (uint8_t i = 0; i < s_count_active; i++) {
        uint8_t slot = s_bs_active[i].acoustic_slot;
        uint8_t matches = 0, seen = 0;
        for (uint8_t j = 0; j < s_count_active; j++) {
            if (s_bs_active[j].acoustic_slot == slot) {
                matches++;
                if (j < i) seen = 1;
            }
        }
        if (!seen && matches > 1) {
            s_duplicate_config_count++;
            xil_printf("[bs_group] duplicate_slot=%u entries=%u config_count=%lu\r\n",
                       slot, matches, (unsigned long)s_duplicate_config_count);
        }
    }

    // 打印：新服务组已生效
    xil_printf("[bs_group] service group active bs_count=%d "
               "first=%d step=%d count=%d\r\n",
               s_count_active,
               s_slot_active.first_slot,
               s_slot_active.step,
               s_slot_active.count);
}
 
uint8_t bs_group_has_pending(void)
{
    return s_pending;
}
 
uint8_t bs_group_get_count(void)
{
    return s_count_active;
}
 
uint32_t bs_group_duplicate_config_count(void)
{
    return s_duplicate_config_count;
}

const BsEntry *bs_group_get(uint8_t index)
{
    if (index >= s_count_active) return NULL;
    return &s_bs_active[index];
}
 
const SlotDesc *bs_group_get_slot_desc(void)
{
    return &s_slot_active;
}
 
uint8_t bs_group_is_my_slot(uint8_t slot)
{
    if (s_slot_active.count == 0 || s_slot_active.step == 0) return 0;
    if (slot < s_slot_active.first_slot) return 0;
    uint8_t offset = slot - s_slot_active.first_slot;
    return (offset % s_slot_active.step == 0 &&
            offset / s_slot_active.step < s_slot_active.count) ? 1u : 0u;
}
