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
#include "../inc/img_opt.h"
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

float   g_us_latest_tof_ms[4] = {0.0f, 0.0f, 0.0f, 0.0f};
uint8_t g_us_latest_valid[4]  = {0, 0, 0, 0};

extern LoraConfig lora_config;
/* ================================================================
 * 内部:从 bs_group 更新 us_ls_core 里的bs坐标
 * ================================================================ */
static void sync_anchors_from_bs_group(void)
{
    uint8_t cnt = bs_group_get_count();
    float bs_us[8]  = {0};/* img_opt 超声基站坐标表: x0,y0,x1,y1,... */
    float bs_uwb[8] = {0};/* img_opt UWB 基站坐标表 */
    for (uint8_t i = 0; i < cnt && i < US_ANCHOR_NUM; i++)
    {
        const BsEntry *bs = bs_group_get(i);
        if (!bs) continue;
        /* 更新 us_ls_core 内部解算用的 3D 坐标 */
        us_ls_set_anchor_full(i, bs->x, bs->y, bs->z, bs->addr);

        /* 同步给 img_opt RTL 的 REG_BS_US / REG_BS_UWB */
        bs_us[i * 2]      = bs->x;
        bs_us[i * 2 + 1]  = bs->y;
        bs_uwb[i * 2]     = bs->x;
        bs_uwb[i * 2 + 1] = bs->y;

        //us_ls_set_anchor(i, bs->x, bs->y, bs->z);
    }

    img_opt_set_bs_us(bs_us);
    img_opt_set_bs_uwb(bs_uwb);
}


void us_locator_sync_anchors(void)
{
    sync_anchors_from_bs_group();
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
void us_locator_on_tof(uint16_t bs_addr,float tof_ms,uint64_t timestamp_us)
{
    if (!img_opt_is_enabled())
        return;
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
        // lora_send_raw_tof(lora_config.address, bs_addr, tof_ms,
        //                   0xFF, s_valid_mask); 
        return;
    }
    if (!img_opt_is_enabled())
        return;
        
    /* 先用最新 bs_group 同步基站坐标，再换算水平距离 */
    sync_anchors_from_bs_group();

    /* ToF -> 水平距离 -> 喂给图优化 */
    float hdist = us_tof_to_hdist_m(found_idx, tof_ms);
    img_opt_set_us(found_idx,
               hdist,
               timestamp_us,
               (hdist > 0.0f) ? 1u : 0u);

    if (found_idx < 4) {
    g_us_latest_tof_ms[found_idx] = tof_ms;
    g_us_latest_valid[found_idx]  = 1;
}

    // lora_send_raw_tof(lora_config.address, bs_addr, tof_ms,
    //               found_idx, (uint8_t)(1u << found_idx));
}

const Position2D *us_locator_get_pos(void)
{
    return &s_last_pos;
}

const UsLsStat *us_locator_get_stat(void)
{
    return &s_stat;
}
