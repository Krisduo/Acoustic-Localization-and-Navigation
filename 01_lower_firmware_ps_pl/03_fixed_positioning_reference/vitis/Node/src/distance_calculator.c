#include "../inc/distance_calculator.h"

static float x_abs[32576];       // 静态全局数组
static float envelope[32576];

// 初始化默认参数
void init_default_params(ConfigParams *params) 
{
    if (params == NULL) return; // 防止空指针
    params->fs = 156250;
    params->decay_rate = 0.995;
    params->min_peak_threshold = 100.0;  
    params->min_delay_time = 0.001;
    params->decay_check_length = 2;
    params->temperature_C = 20.0;
}

// 计算声音单程距离
float  calculate_distance(int32_t *pcm_resampled, int signal_length, ConfigParams *params) 
{
    // 检查输入合法性
    if (pcm_resampled == NULL || signal_length <= 0 || params == NULL) 
    {
        // 打印：输入参数无效
        printf("mistake1: invalid input (null pointer or zero length)\n");
        return NAN;
    }

    memset(x_abs, 0, sizeof(float) * signal_length);
    memset(envelope, 0, sizeof(float) * signal_length);

    // 1. 计算PCM信号的绝对值(转换为double避免溢出)
    for (int i = 0; i < signal_length; i++)
    {
        x_abs[i] = fabs((float)pcm_resampled[i]);
    }

    // 2. 提取音频包络(峰值保留+衰减)
    envelope[0] = x_abs[0];  // 第一个点的包络为自身绝对值
    for (int n = 1; n < signal_length; n++) 
    {
        if (x_abs[n] > envelope[n-1]) 
        {
            envelope[n] = x_abs[n];  // 若当前值更大,更新包络
        } 
        else 
        {
            envelope[n] = params->decay_rate * envelope[n-1];  // 否则衰减
        }
    }

    // 3. 检测峰值
    int start_idx = (int)round(params->min_delay_time * params->fs); // 跳过前导信号
    bool peak_found = false;
    int first_peak_index = 0;  // 峰值的采样点索引

    // 遍历信号,寻找符合条件的峰值
    int max_n = signal_length - 1;  // 避免越界
    for (int n = start_idx + params->decay_check_length; n < max_n; n++) 
    {
        // 检查窗口内是否连续下降
        bool all_decreasing = true;

        if( (float)n / params->fs < 0.01)
        {
            params->min_peak_threshold = 8000.0;
        }

        else if( (float)n / params->fs < 0.02)
        {
            params->min_peak_threshold = 4000.0;
        }
        
        else if( (float)n / params->fs < 0.03)
        {
            params->min_peak_threshold = 2000.0;
        }

        else if ( (float)n / params->fs < 0.06) {
            params->min_peak_threshold = 1000.0;
        } 
        
        else {
            params->min_peak_threshold = 500.0;
        }

        for (int i = n - params->decay_check_length; i < n; i++)
        {
            if (envelope[i+1] >= envelope[i])  // 若后一点不小于前一点,不是连续下降
            {  
                all_decreasing = false;
                break;
            }
        }

        if (all_decreasing) 
        {
            // 寻找窗口内的最大值(峰值)
            float local_max = envelope[n - params->decay_check_length];
            int local_max_idx = 0;  // 最大值在窗口内的相对索引

            for (int i = n - params->decay_check_length + 1; i <= n; i++) 
            {
                if (envelope[i] > local_max) 
                {
                    local_max = envelope[i];
                    local_max_idx = i - (n - params->decay_check_length);  // 计算相对位置
                }
            }

            // 若峰值低于阈值,记录并退出
            if (local_max > params->min_peak_threshold) 
            {
                first_peak_index = (n - params->decay_check_length) + local_max_idx;
                peak_found = true;
                break;
            }
        }
    }

    // 4. 计算距离
    //float one_way_distance = NAN;
    float time_at_point= NAN;    
    if (peak_found) 
    {
        // 计算峰值对应的时间
        time_at_point = (float)(first_peak_index + 50) / params->fs + 330e-6; 
        
        //time_at_point = time_at_point - 0.00002; //超声信号和uwb信号误差校准
        // 计算声速(331 + 0.6*温度,单位:m/s)
        //float sound_speed = 331.0 + 0.6 * params->temperature_C;
        // 距离 = 声速 * 时间
        //one_way_distance = sound_speed * time_at_point; 
        //printf("distance %.3f m\n", one_way_distance);
    } 
    else 
    {
        //xil_printf("weijiancedaofengzhi\n");
        time_at_point = 0;
    }


    //return one_way_distance;

    time_at_point *= 1e3;                       // s -> ms
    
    return time_at_point;
}
    
