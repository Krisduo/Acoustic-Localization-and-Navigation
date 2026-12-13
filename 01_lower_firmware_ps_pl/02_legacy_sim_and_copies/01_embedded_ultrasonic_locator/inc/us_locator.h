/*
 * us_locator.h - 超声定位调度、时间一致性与降级策略公共接口
 *
 * 时间戳统一为单调秒。定位器首次仍要求四站完成冷启动；启动后允许在一站
 * 超时或时间跨度不满足时降级为三站，但绝不使用少于三站的数据。
 */

#ifndef US_LOCATOR_H
#define US_LOCATOR_H

#include <stdint.h>

#include "us_ls_core.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FIELD_X_MIN (-9.92f)
#define FIELD_X_MAX (0.00f)
#define FIELD_Y_MIN (0.00f)
#define FIELD_Y_MAX (6.72f)

/*
 * 默认值依据当前约 2 s 四站轮询周期设置。部署到其他轮询频率时应在初始化后
 * 调用 us_locator_set_timing_limits()，不能把默认值解释为固定定位延迟。
 */
#define US_LOCATOR_DEFAULT_MAX_TIME_SPAN_S 3.0f
#define US_LOCATOR_DEFAULT_STALE_TIMEOUT_S 3.0f

typedef struct
{
    uint32_t cnt_group_total;
    uint32_t cnt_solve_ok;
    uint32_t cnt_solve_4valid;
    uint32_t cnt_solve_3valid;
    uint32_t cnt_drop;
    uint32_t cnt_unknown_anchor;
    uint32_t cnt_invalid_measurement;
    uint32_t cnt_timestamp_reset;
    uint32_t cnt_stale_removed;
    uint32_t cnt_span_anchor_removed;
    uint32_t cnt_not_enough_fresh;
    uint32_t cnt_time_span_drop;
    uint32_t cnt_ls_failure;
    uint32_t cnt_boundary_drop;
    uint32_t cnt_config_error;
    uint32_t cnt_sound_speed_fallback_frames;
    uint32_t cnt_sound_speed_fallback_measurements;
    uint32_t cnt_residual_gate_rejected;
} UsLsStat;

void us_locator_init(void);

int us_locator_set_tag_z(float tag_z_m);

/**
 * @brief 配置时间一致性门限。
 *
 * max_time_span_s 是同一定位帧内最早和最晚量测的最大允许跨度；
 * stale_timeout_s 是单个槽位相对当前事件的最大保留时间。两者必须为正且有限。
 */
int us_locator_set_timing_limits(
    float max_time_span_s,
    float stale_timeout_s);
int us_locator_set_robust_options(
    uint8_t enable_huber,
    float huber_delta_m,
    float residual_gate_m);

void us_locator_on_tof(
    uint16_t bs_addr,
    float tof_ms,
    float timestamp_s);

const Position2D *us_locator_get_pos(void);
const UsLsStat *us_locator_get_stat(void);
const UsLsDiagnostics *us_locator_get_diagnostics(void);

#ifdef __cplusplus
}
#endif

#endif
