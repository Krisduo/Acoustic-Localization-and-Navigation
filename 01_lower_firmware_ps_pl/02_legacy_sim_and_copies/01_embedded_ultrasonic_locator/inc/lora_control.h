/*
 * lora_control.h - 定位节点使用的最小 LoRa 配置接口
 *
 * 当前只暴露节点地址，以满足原始 TOF 和坐标上报的来源标识需求。真实硬件
 * 工程可在保持 address 字段语义的前提下扩展该结构。
 */

#ifndef LORA_CONTROL_H
#define LORA_CONTROL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint16_t address;
} LoraConfig;

extern LoraConfig lora_config;

void lora_control_init(uint16_t node_address);

#ifdef __cplusplus
}
#endif

#endif
