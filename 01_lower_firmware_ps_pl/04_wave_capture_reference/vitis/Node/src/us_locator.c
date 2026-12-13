/*
 * us_定位ator.c - 超声定位模块(节点)
 * 负责收集各bsTOF,凑满一组后调用最小二乘解算
 *
 * 定位策略(滑动更新):
 *   - 每个bs占固定槽位(anchor_id 对应下标),新数据直接覆盖旧值
 *   - 首次需要4个bs全部到齐才触发定位
 *   - 此后每收到任意一个bs的新数据立即用当前最新的全部有效数据触发定位
 */

#include "../inc/us_locator.h"
#include "../inc/bs_group.h"
#include "../inc/us_ls_core.h"
#include "../inc/lora_control.h"
#include "../inc/lora_send.h"
#include "../inc/us_ls_core.h"

#include "xil_printf.h"
#include <string.h>
#include <stdio.h>

/* ================================================================
 * 内部状态
 * ================================================================ */
static UltrasonicSample s_slots[US_GROUP_SIZE];  // 每个bs固定槽位,按 anchor_id-1 索引
static uint8_t          s_valid_mask = 0;         // bit i=1 表示槽位 i 有有效数据
static uint8_t          s_all_valid  = 0;         // 首次4个全到齐后置1,之后保持

static float     s_x_last = -4.955f;   // loc初值,取场地中心
static float     s_y_last = 3.365f;
static Position2D s_last_pos = {0};

static UsLsStat  s_stat = {0};

extern LoraConfig lora_config;
/* ================================================================
 * 内部:从 bs_group 更新 us_ls_core 里的bs坐标
 * ================================================================ */
static void sync_anchors_from_bs_group(void)
{
    uint8_t cnt = bs_group_get_count();
    for (uint8_t i = 0; i < cnt && i < US_ANCHOR_NUM; i++)
    {
        const BsEntry *bs = bs_group_get(i);
        if (!bs) continue;
        us_ls_set_anchor_full(i, bs->x, bs->y, bs->z, bs->addr);
        //us_ls_set_anchor(i, bs->x, bs->y, bs->z);
    }
}

/* ================================================================
 * 接口实现
 * ================================================================ */

void us_locator_init(void)
{
    memset(s_slots, 0, sizeof(s_slots));
    s_valid_mask = 0;
    s_all_valid  = 0;
    s_x_last = -4.96f;
    s_y_last = 3.36f;
    memset(&s_last_pos, 0, sizeof(s_last_pos));
    memset(&s_stat, 0, sizeof(s_stat));
    // 打印：模块初始化完成
    xil_printf("[us_locator] init done\r\n");
}

/*
 * us_定位ator_on_tof
 * 每收到一个bs的TOF就调用一次
 *
 * bs_addr  : bsLoRa地址(用于查找在bs_group中的编号)
 * tof_ms   : 飞行时间,单位ms
 * timestamp: 当前时间戳(秒内ms,用于记录本组时间)
 */
void us_locator_on_tof(uint16_t bs_addr, float tof_ms, float timestamp)
{
    // 查找该bs在 bs_group 中的编号(0~3)
    uint8_t cnt = bs_group_get_count();
    uint8_t found_idx = 0xFF;

    for (uint8_t i = 0; i < cnt; i++)
    {
        const BsEntry *bs = bs_group_get(i);
        if (bs && bs->addr == bs_addr)
        {
            found_idx = i;
            break;
        }
    }

    if (found_idx == 0xFF)
    {
        // 打印：未知基站，忽略
        xil_printf("[us_locator] unknown bs 0x%04X, ignore\r\n", bs_addr);
        lora_send_raw_tof(lora_config.address, bs_addr, tof_ms,
                          0xFF, s_valid_mask); 
        return;
    }

    // 直接覆盖该bs的固定槽位
    s_slots[found_idx].anchor_id = found_idx + 1;  // anchor_id 从1开始
    s_slots[found_idx].tof_ms    = tof_ms;
    s_slots[found_idx].time      = timestamp;
    s_valid_mask |= (1u << found_idx);

    lora_send_raw_tof(lora_config.address, bs_addr, tof_ms, found_idx, s_valid_mask);

    //printf("[us_定位ator] bs %d 更新 tof=%.3f ms,valid_mask=0x%X\r\n", bs_addr, tof_ms, s_valid_mask);

    // 检查是否首次全部到齐
    uint8_t full_mask = (1u << US_GROUP_SIZE) - 1u;  // 0x0F for 4 anchors
    if (!s_all_valid && s_valid_mask == full_mask)
    {
        s_all_valid = 1;
        // 打印：首次收齐所有基站数据
        xil_printf("[us_locator] first full set ready, start tracking\r\n");
    }

    // 未首次全齐前不触发定位
    if (!s_all_valid) return;

    // 每次新数据到来立即触发定位
    s_stat.cnt_group_total++;
    sync_anchors_from_bs_group();

    // 将有效槽位打包成连续数组传给解算核
    UltrasonicSample group[US_GROUP_SIZE];
    uint8_t group_cnt = 0;
    for (uint8_t i = 0; i < US_GROUP_SIZE; i++)
    {
        if (s_valid_mask & (1u << i))
            group[group_cnt++] = s_slots[i];
    }

    Position2D pos = {0};
    int ok = us_process_one_group(group, &s_x_last, &s_y_last, &pos);

    if (ok && pos.valid)
    {
        /* */
        if ( pos.x >= FIELD_X_MIN && pos.x <= FIELD_X_MAX &&
             pos.y >= FIELD_Y_MIN && pos.y <= FIELD_Y_MAX )
        {
            s_x_last   = pos.x;
            s_y_last   = pos.y;
            s_last_pos = pos;
            s_stat.cnt_solve_ok++;

            if (pos.used_num == 4) s_stat.cnt_solve_4valid++;
            else                   s_stat.cnt_solve_3valid++;

            lora_send_coord_report(lora_config.address, pos.x, pos.y, 0.0f, 0x01);
            // 打印：定位结果和使用基站数
            printf("[loc] x=%.3f y=%.3f used_bs=%d\r\n", pos.x, pos.y, pos.used_num);
        }
        else
        {
            s_stat.cnt_drop++;
            // 打印：定位结果异常
            xil_printf("[loc][WARN] abnormal result x=%.3f y=%.3f,drop\r\n", pos.x, pos.y);
        }
    }
    else
    {
        s_stat.cnt_drop++;
    }
}

const Position2D *us_locator_get_pos(void)
{
    return &s_last_pos;
}

const UsLsStat *us_locator_get_stat(void)
{
    return &s_stat;
}
