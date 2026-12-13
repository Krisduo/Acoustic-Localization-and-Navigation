#ifndef RTC_COMPENSATION_H
#define RTC_COMPENSATION_H

#include <stdint.h>
#include <math.h>

// 结构体

#define SYNC_HISTORY_SIZE 10  // 保存最近10次同步数据
#define DRIFT_ALPHA        0.1
#define MAX_DRIFT_PPM      1000.0
#define MIN_VALID_SYNC_US  100000ULL
// typedef struct {
//     // 滑动窗口历史数据
//     uint64_t remote_times[SYNC_HISTORY_SIZE];   // 远程时间历史
//     uint64_t 定位al_times[SYNC_HISTORY_SIZE];    // 本地时间历史
//     uint32_t history_count;                     // 当前保存的历史数量（0-10）
//     uint32_t history_index;                     // 循环队列写入位置
    
//     // 补偿参数
//     double accumulated_error;
//     double drift_rate;
//     uint32_t sync_count;
//     uint8_t is_initialized;
// } CrystalCompensation;

typedef struct {

    /* 上次同步后的参考点 */
    uint64_t last_remote_us;
    uint64_t last_local_us;
    uint8_t  has_last;
    /* 当前漂移率 */
    double   drift_rate;
    /* 分数补偿累计 */
    double   accumulated_error;
    uint32_t sync_count;

} CrystalCompensation;


// 
void rtc_compensation_init(CrystalCompensation* comp);
void rtc_compensation_update(CrystalCompensation* comp, uint64_t remote_time, uint64_t local_time);
uint32_t rtc_compensation_apply(CrystalCompensation* comp, uint32_t base_ticks);
float rtc_compensation_get_drift_rate(CrystalCompensation* comp);

#endif // RTC_COMPENSATION_H
