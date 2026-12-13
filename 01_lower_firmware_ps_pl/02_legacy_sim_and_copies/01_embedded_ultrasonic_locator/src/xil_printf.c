/*
 * xil_printf.c - Xilinx 日志接口的主机 stdio 兼容实现
 *
 * 主机测试使用 vprintf，因此支持当前源码中的浮点格式。真实 Xilinx BSP 的
 * xil_printf 对浮点格式的支持可能不同，固件移植时必须单独核对日志格式。
 */

#include "../inc/xil_printf.h"

#include <stdarg.h>
#include <stdio.h>

int xil_printf(const char *format, ...)
{
    va_list arguments;
    va_start(arguments, format);
    int written = vprintf(format, arguments);
    va_end(arguments);

    return written;
}
