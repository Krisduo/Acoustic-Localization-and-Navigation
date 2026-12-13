# 01_lower_firmware_ps_pl

PS/PL、UWB 固件；完整工程是不可拆分单元。

代际：G1, G1/PARALLEL, G1→G3, G1→G3/PARALLEL, G2→G3, G3, PARALLEL。

状态：[ACTIVE 主线], [LEGACY 历史], [OUTPUT 产物]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- `01_lower_firmware_ps_pl/06_siteb_usw3_candidate/src/main.c`
- `01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/DSP/DSP_Lib_TestSuite/Common/src/main.c`
- `01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Src/main.c`
- `01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/DSP/DSP_Lib_TestSuite/Common/src/main.c`
- `01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Src/main.c`
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Base_station/src/main.c`
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Node/src/main.c`
- `01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/zynq_fsbl/main.c`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Base_station/src/main.c`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/src/main.c`
- `01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/zynq_fsbl/main.c`
- `01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Base_station/src/main.c`
- `01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Node/src/main.c`
- `01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/zynq_fsbl/main.c`

原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。
