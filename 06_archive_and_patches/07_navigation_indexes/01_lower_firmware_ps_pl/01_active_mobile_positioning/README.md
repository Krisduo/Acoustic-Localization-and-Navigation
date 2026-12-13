# 01_lower_firmware_ps_pl/01_active_mobile_positioning

PS/PL、UWB 固件；完整工程是不可拆分单元。

代际：G1→G3, G3。

状态：[ACTIVE 主线], [OUTPUT 产物]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Base_station/src/main.c`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/src/main.c`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/zynq_fsbl/main.c`

原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。
