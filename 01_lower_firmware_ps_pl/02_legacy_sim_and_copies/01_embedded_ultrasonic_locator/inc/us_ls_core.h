/*
 * us_ls_core.h - 超声 height-aware 最小二乘定位核心公共接口
 *
 * 本接口显式区分三维传播斜距、运行时 Tag 声学中心高度和二维定位结果。Tag
 * 高度不再使用编译宏，避免更换载体或安装高度后仍沿用旧固件常量。
 */

#ifndef US_LS_CORE_H
#define US_LS_CORE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define US_ANCHOR_NUM 4u
#define US_GROUP_SIZE 4u
#define US_MIN_VALID_NUM 3u

/* 数值参数使用米制口径；阻尼用于缓解几何接近退化，不代替量测门控。 */
#define US_LS_MAX_ITER 30u
#define US_LS_DAMPING 1.0e-4f
#define US_LS_EPS 1.0e-6f
#define US_LS_GEOMETRY_REL_DET_MIN 1.0e-6f

typedef enum
{
    US_LS_STATUS_NONE = 0,
    US_LS_STATUS_OK = 1,
    US_LS_STATUS_INVALID_ARGUMENT = 2,
    US_LS_STATUS_TAG_Z_NOT_CONFIGURED = 3,
    US_LS_STATUS_NOT_ENOUGH_MEASUREMENTS = 4,
    US_LS_STATUS_DUPLICATE_ANCHOR = 5,
    US_LS_STATUS_ANCHOR_NOT_CONFIGURED = 6,
    US_LS_STATUS_INVALID_MEASUREMENT = 7,
    US_LS_STATUS_SINGULAR_GEOMETRY = 8,
    US_LS_STATUS_NONFINITE_RESULT = 9,
    US_LS_STATUS_RESIDUAL_GATE_REJECTED = 10,
    US_LS_STATUS_ANCHOR_ADDRESS_NOT_CONFIGURED = 11
} UsLsStatus;

/**
 * @brief 单条节点到基站的超声测距样本。
 *
 * anchor_id 使用外部协议的 1-based 编号；tof_ms 单位为 ms；time_s 必须是
 * 同一单调时钟下的秒数。UTC、启动后秒数均可，但同一组内不能混用时钟。
 */
typedef struct
{
    uint8_t anchor_id;
    float tof_ms;
    float time_s;
} UltrasonicSample;

/**
 * @brief 一次二维定位结果。
 *
 * time_s 是参与本次解算的最新量测时间，不再依赖数组槽位顺序。
 */
typedef struct
{
    float x;
    float y;
    float time_s;
    uint8_t valid;
    uint8_t used_num;
} Position2D;

/**
 * @brief 一次 LS 解算的逐基站残差诊断。
 *
 * 数组前 used_num 项有效，顺序与实际参与解算的样本一致。residual_m 定义为
 * predicted_slant_m - measured_slant_m；正值表示模型预测距离更长。
 */
typedef struct
{
    UsLsStatus status;
    uint8_t converged;
    uint8_t iteration_count;
    uint8_t used_num;
    float tag_z_m;
    float newest_time_s;
    float measurement_time_span_s;
    float sum_squared_residual_m2;
    float residual_rms_m;
    float max_abs_residual_m;
    float final_cost;
    float pre_gate_max_abs_residual_m;
    float huber_delta_m;
    float residual_gate_m;
    uint8_t huber_enabled;
    uint8_t residual_gate_applied;
    uint8_t rejected_anchor_id;
    uint8_t sound_speed_fallback_count;
    uint8_t sound_speed_fallback_mask;
    uint8_t anchor_id[US_ANCHOR_NUM];
    float sound_speed_mps[US_ANCHOR_NUM];
    float measured_slant_m[US_ANCHOR_NUM];
    float predicted_slant_m[US_ANCHOR_NUM];
    float residual_m[US_ANCHOR_NUM];
    float robust_weight[US_ANCHOR_NUM];
} UsLsDiagnostics;

void us_ls_core_init(void);

/**
 * @brief 配置 Tag 声学中心高度。
 *
 * @return 高度为有限值时返回 1，否则保持原配置并返回 0。
 */
int us_ls_set_tag_z(float tag_z_m);
int us_ls_get_tag_z(float *tag_z_m);

/**
 * @brief 配置稳健估计；默认全部关闭。
 *
 * enable_huber=1 时 huber_delta_m 必须大于零。residual_gate_m=0 表示关闭
 * 残差门限；大于零时，四站超限会删除一个最大残差基站并重算三站，三站仍
 * 超限则拒绝该帧。
 */
int us_ls_set_robust_options(
    uint8_t enable_huber,
    float huber_delta_m,
    float residual_gate_m);

int us_ls_set_anchor(uint8_t id, float x, float y, float z);
int us_ls_set_anchor_full(
    uint8_t id,
    float x,
    float y,
    float z,
    uint16_t addr);

/**
 * @brief 处理三至四条量测并返回位置与完整诊断。
 *
 * sample_count 是数组的实际长度，范围为 3..US_GROUP_SIZE。函数会检查重复
 * anchor_id、运行时高度、基站配置和数值有效性。
 */
int us_process_measurements(
    const UltrasonicSample *samples,
    uint8_t sample_count,
    float *x_last,
    float *y_last,
    Position2D *out_pos,
    UsLsDiagnostics *out_diagnostics);

/**
 * @brief 旧四站调用方式的兼容包装。
 *
 * 新代码应优先调用 us_process_measurements()，以便支持三基站和读取残差诊断。
 */
int us_process_one_group(
    const UltrasonicSample group_samples[US_GROUP_SIZE],
    float *x_last,
    float *y_last,
    Position2D *out_pos);

const char *us_ls_status_string(UsLsStatus status);

#ifdef __cplusplus
}
#endif

#endif
