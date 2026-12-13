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
#include <math.h>
#include "../inc/sound_speed.h"
#include "../inc/axi_timer.h"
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

us_latest_measurement_t g_us_latest[4];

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
    memset(g_us_latest, 0, sizeof(g_us_latest));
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
void us_locator_on_tof(const WaveMeasurementIdentity *identity, float tof_ms,
                       uint64_t timestamp_us, exp_meas_record_t *record)
{
    memset(record, 0, sizeof(*record));
    record->boot_id = identity->boot_id;
    record->meas_id = identity->measurement_id;
    record->slot_id = identity->acoustic_slot;
    record->bs_addr = identity->bs_addr;
    record->bs_idx = -1;
    record->isr_ts_us = identity->device_tick_us;
    record->tof_ms = tof_ms;
    record->tof_valid = isfinite(tof_ms) && tof_ms > 0.0f;
    record->sound_speed_mps = record->d3d_m = record->dxy_m = NAN;
    record->z_tag_m = Z_TAG;
    record->status_code = EXP_MEAS_INVALID_SLOT_MAP;
    if (identity->bs_addr == 0) goto finished;

    record->status_code = EXP_MEAS_UNKNOWN_BS;
    uint8_t count = bs_group_get_count();
    for (uint8_t i = 0; i < count && i < 4; i++) {
        const BsEntry *bs = bs_group_get(i);
        if (bs && bs->addr == identity->bs_addr) {
            record->bs_idx = (int8_t)i;
            us_ls_set_anchor_full(i, bs->x, bs->y, bs->z, bs->addr);
            break;
        }
    }
    if (record->bs_idx < 0) goto finished;

    uint8_t index = (uint8_t)record->bs_idx;
    record->sound_speed_mps = sound_speed_get(identity->bs_addr);
    record->d3d_m = record->tof_valid ?
        record->sound_speed_mps * tof_ms / 1000.0f : NAN;
    record->dxy_m = us_tof_to_hdist_m(index, tof_ms);
    record->hdist_valid = record->dxy_m > 0.0f;
    record->status_code = !record->tof_valid ? EXP_MEAS_NO_PEAK :
        !record->hdist_valid ? EXP_MEAS_HDIST_INVALID :
        !img_opt_is_enabled() ? EXP_MEAS_OPT_DISABLED : EXP_MEAS_OK;

    us_latest_measurement_t *latest = &g_us_latest[index];
    latest->boot_id = identity->boot_id;
    latest->meas_id = identity->measurement_id;
    latest->rx_ts_us = identity->device_tick_us;
    latest->bs_addr = identity->bs_addr;
    latest->tof_ms = tof_ms;
    latest->dxy_m = record->dxy_m;
    latest->tof_valid = record->tof_valid;
    latest->hdist_valid = record->hdist_valid;
    latest->reported_flag = 0;

    if (record->tof_valid && img_opt_is_enabled()) {
        sync_anchors_from_bs_group();
        img_opt_set_us(index, record->dxy_m, timestamp_us,
                       identity->device_tick_us, identity->boot_id,
                       identity->measurement_id, record->hdist_valid);
    }
finished:
    record->proc_ts_us = timestamp_now_us();
    exp_log_meas(record);
}

const Position2D *us_locator_get_pos(void)
{
    return &s_last_pos;
}

const UsLsStat *us_locator_get_stat(void)
{
    return &s_stat;
}
