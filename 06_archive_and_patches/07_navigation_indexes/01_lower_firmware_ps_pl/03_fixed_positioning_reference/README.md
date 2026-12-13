# 01_lower_firmware_ps_pl/03_fixed_positioning_reference

PS/PL、UWB 固件；完整工程是不可拆分单元。

代际：G1/PARALLEL。

状态：[LEGACY 历史], [OUTPUT 产物]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Base_station/src/main.c`
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Node/src/main.c`
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/zynq_fsbl/main.c`

原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。
