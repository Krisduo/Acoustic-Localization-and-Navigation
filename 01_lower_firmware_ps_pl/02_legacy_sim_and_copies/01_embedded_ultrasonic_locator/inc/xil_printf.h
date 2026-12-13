/*
 * xil_printf.h - Xilinx xil_printf 的主机编译兼容声明
 *
 * 该兼容层只用于当前仓库的本地算法验证。真实 Xilinx 工程应优先使用 BSP
 * 提供的 xil_printf，避免把主机 stdio 实现带入资源受限固件。
 */

#ifndef XIL_PRINTF_COMPAT_H
#define XIL_PRINTF_COMPAT_H

#ifdef __cplusplus
extern "C" {
#endif

int xil_printf(const char *format, ...);

#ifdef __cplusplus
}
#endif

#endif
