/*
 * lora_control.c - 主机测试使用的最小 LoRa 节点配置
 *
 * 这里只保存节点地址，不执行硬件初始化。真实固件应由平台通信模块接管该
 * 配置，但须保持 lora_config.address 的来源和字节序定义一致。
 */

#include "../inc/lora_control.h"

LoraConfig lora_config = {0};

void lora_control_init(uint16_t node_address)
{
    lora_config.address = node_address;
}
