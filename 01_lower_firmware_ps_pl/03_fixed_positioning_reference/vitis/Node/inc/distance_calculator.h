#ifndef DISTANCE_CALCULATOR_H
#define DISTANCE_CALCULATOR_H

#include <stdbool.h>
#include <stdint.h>  
#include <stdio.h>
#include <stdlib.h> 
#include <math.h>
#include <xil_printf.h>

// 配置参数结构体:存储所有计算所需的参数
typedef struct {
    int fs;                  // 采样率(单位:Hz,默认96000)
    double decay_rate;       // 包络衰减系数(默认0.995)
    double min_peak_threshold; // 峰值最小阈值(默认1500,需根据实际信号调整)
    double min_delay_time;   // ignore前导时间(单位:秒,默认0.01)
    int decay_check_length;  // 连续下降检测窗口长度(默认2)
    double temperature_C;    // 环境温度(单位:℃,默认29)
} ConfigParams;

/**
 * @brief 初始化参数结构体的默认值
 * @param params 指向ConfigParams结构体的指针(需提前分配内存)
 */
void init_default_params(ConfigParams *params);

/**
 * @brief 计算声音单程距离(核心函数)
 * @param pcm_resampled 输入的32位PCM音频数据(int32_t数组)
 * @param signal_length 音频数据的长度(采样点数量)
 * @param params 配置参数结构体(包含采样率、温度等)
 * @return 计算得到的单程距离(单位:米),未检测到峰值返回NAN
 */
float calculate_distance(int32_t *pcm_resampled, int signal_length, ConfigParams *params);

#endif 