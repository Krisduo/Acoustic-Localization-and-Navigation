#include "../inc/rtc_compensation.h"

void rtc_compensation_init(CrystalCompensation* comp)
{
    comp->last_remote_us    = 0;
    comp->has_last          = 0;
    comp->drift_rate        = 0.0;
    comp->accumulated_error = 0.0;
    comp->sync_count        = 0;
}

void rtc_compensation_update(CrystalCompensation* comp,
                             uint64_t remote_time,
                             uint64_t local_time)
{
    comp->sync_count++;

    /* 第一次有效同步只记录参考点。 */
    if (!comp->has_last) {
        comp->last_remote_us = remote_time;
        comp->last_local_us  = local_time;
        if(comp->sync_count == 2)
        {
            comp->has_last = 1;
        }
        return;
    }

    uint64_t remote_span = remote_time - comp->last_remote_us;
    int64_t local_span =(int64_t)local_time - (int64_t)comp->last_local_us;

    /* 过滤过短同步周期。 */
    if (remote_span >= MIN_VALID_SYNC_US) {

        double this_drift =(double)(local_span - (int64_t)remote_span) / (double)remote_span;

        /* EMA 更新漂移率。 */
        if (comp->sync_count <= 3) {

            comp->drift_rate = this_drift;
        }
        else {
            comp->drift_rate = (1.0 - DRIFT_ALPHA) * comp->drift_rate + DRIFT_ALPHA * this_drift;
        }
        /* 更新参考点。 */
        comp->last_remote_us = remote_time;
        comp->last_local_us  = local_time;
    }
}

uint32_t rtc_compensation_apply(CrystalCompensation* comp, uint32_t base_ticks)
{
    /* 至少完成一次有效漂移测量后才补偿。 */
    if (!comp->has_last || comp->sync_count < 3)
    {
        return base_ticks;
    }

    /* 累计误差，单位 us。 */
    comp->accumulated_error += base_ticks * comp->drift_rate;

    if (comp->accumulated_error >= 1.0) {
        // RTC 偏快，减少本次增量。
        uint32_t correction = (uint32_t)(comp->accumulated_error);
        comp->accumulated_error -= correction;
        return (base_ticks > correction) ? base_ticks - correction : 0;
    }
    else if (comp->accumulated_error <= -1.0) {
        // RTC 偏慢，增加本次增量。
        uint32_t correction = (uint32_t)(-comp->accumulated_error);
        comp->accumulated_error += correction;
        return base_ticks + correction;
    }

    return base_ticks;
}

float rtc_compensation_get_drift_rate(CrystalCompensation* comp)
{
    return comp->drift_rate;
}
