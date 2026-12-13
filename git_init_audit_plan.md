# Git 初始化只读审计与跟踪方案

审计日期：2026-12-11（Asia/Shanghai）。仅访问当前工作区，未跟随链接或读取旧目录。未执行 git init/add/commit、未运行测试。唯一新增文件为本报告。

## 统计口径与建议范围

- MB = 1,000,000 字节，阈值严格为 > 2,000,000 字节。逻辑字节量不是磁盘块占用或 Git pack 体积。目录递归统计，父子目录不可相加。
- 排除根 .git/.agents/.aws/.codex 管理目录；已有 .git/ 是空的只读占位，并非已初始化仓库，第二阶段必须确认写权限，不能删除占位或绕过权限。
- 链接按链接文本计字节与 SHA256，不访问目标；空目录不能纳入 Git。
- 保留真实 RTL（含 VHDL）、PS/Qt 源码、Python 全部代码/测试/配置、XPR/BD/XCI、CMake/BSP 源码、协议与标定目录、轻量合成 fixture、核心文档和根索引清单。工具生成目录内的复制/生成源码随构建目录忽略。
- 不使用全局 build*/，避免误伤 BSP 的 build_configs；Qt build* 仅在 Qt 树中生效。现有 14 份嵌套 .gitignore 原字节保留并参与模拟。
- 冻结压缩包、历史环境、重复迁移审计镜像选择忽略；根 SHA256 清单、sidecar 和轻量导航索引入库。轻量冻结源码及 YAML 仍跟踪。忽略不删除原件，也不等于已有冷备份；后续应独立冷备份并校验摘要。
- 05 结果树只跟踪 README.md、validation_summary.json、metrics.csv；所有批量图片和数据默认忽略，避免许多小文件累积膨胀。实测超过阈值的摘要仍应精确排除。
- .a/.lib/DCP 等预编译依赖忽略，CMSIS 源码保留。硬件构建若依赖预编译库或 imported DCP，须从校验过的冷备份恢复，或另行批准依赖例外；本方案不保证单独克隆即可完成硬件构建。
- 根 WORKSPACE_HASH_MANIFEST.json 为 47.608 MB，按“根目录清单必须跟踪”保留；协议目录大 PDF/PPTX 与真实 C 源码同样保留。它们是显式例外，不是漏网。若要求所有单文件 <=2 MB，须另行确认更改跟踪范围，不能自动拆分、压缩或改写原件。

## Dry-Run 统计

使用已安装 pathspec.GitIgnoreSpec 模拟 wildmatch、父目录剪枝与嵌套规则优先级，未创建临时仓库。第二阶段应使用实际 git check-ignore/git ls-files 复核，并隔离全局 excludes。统计不包含本报告和第二阶段新增文件。

| 范围 | 跟踪数量 | 跟踪 MB | 忽略数量 | 忽略 MB |
| --- | --- | --- | --- | --- |
| 01_lower_firmware_ps_pl | 7625 | 117.793 | 9339 | 840.850 |
| 02_upper_host_pc | 74 | 0.612 | 641 | 38.638 |
| 03_algo_python | 116 | 2.179 | 15 | 0.420 |
| 04_data_and_schemas | 124 | 25.389 | 434 | 116.016 |
| 05_results_and_figures | 0 | 0.000 | 6205 | 327.775 |
| 06_archive_and_patches | 296 | 10.134 | 19431 | 1,651.265 |
| 根目录 | 5 | 47.649 | 0 | 0.000 |
| 总计 | 8240 | 203.756 | 36065 | 2,974.964 |

普通文件 44,293 个，符号链接 12 个。

## .gitignore 完整草案

```gitignore
# 确认后才写入根 .gitignore
/.agents/
/.aws/
/.codex/
# Python 与工具缓存
.venv/
venv/
__pycache__/
.pytest_cache/
.mypy_cache/
.ruff_cache/
.cache/
.playwright-browsers/
*.py[cod]
# Vivado 生成目录，保留 rtl/imports/*.srcs 真实源码
*.runs/
*.cache/
*.sim/
*.ip_user_files/
*.hw/
*.gen/
.Xil/
# 构建目录，不能使用全局 build*/ 误伤 build_configs
build/
Debug/
Release/
CMakeFiles/
CMakeCache.txt
/02_upper_host_pc/**/build*/
/04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/**/build*/
# 构建与运行产物
*.jou
*.log
*.str
*.o
*.d
*.obj
*.a
*.lib
*.so
*.dll
*.exe
*.dcp
*.rpx
*.crf
*.bit
*.elf
*.xsa
*.pdi
*.wdb
*.vcd
*.bin
*.pcm
*.wav
*.BIN
*.PCM
*.WAV
# 原始会话与固件内采集副本
/04_data_and_schemas/03_raw_sessions_*/
/04_data_and_schemas/04_raw_sessions_*/
/01_lower_firmware_ps_pl/04_wave_capture_reference/data/
# 结果树只开放轻量摘要与说明；必须重新开放父目录
/05_results_and_figures/**
!/05_results_and_figures/**/
!/05_results_and_figures/**/README.md
!/05_results_and_figures/**/validation_summary.json
!/05_results_and_figures/**/metrics.csv
# 历史环境、重复审计镜像与压缩包由哈希索引和冷备份维护
/06_archive_and_patches/05_environments_and_caches/
/06_archive_and_patches/08_migration_verification/01_phase1_audit/
/06_archive_and_patches/**/*.zip
/06_archive_and_patches/**/*.7z
/06_archive_and_patches/**/*.rar
/06_archive_and_patches/**/*.tar
/06_archive_and_patches/**/*.gz

# 实测 >2 MB 非源码产物：精确排除；Git ignore 不支持大小阈值
/01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/export/platform/hw/sdt/ps7_init.html
/01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/hw/sdt/ps7_init.html
/01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/export/platform/hw/sdt/ps7_init.html
/01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/hw/sdt/ps7_init.html
/01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/export/platform/hw/sdt/ps7_init.html
/01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/hw/sdt/ps7_init.html
/06_archive_and_patches/00_audit_evidence/migration_plan.json
/06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_1/D_逐帧消融结果.csv
/06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/E_六方法逐帧结果.csv
/06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/M5_逐站诊断.csv
/06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/结果快照/E_六方法逐帧结果.csv
/06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/结果快照/M5_逐站诊断.csv
```

## 拟跟踪 >2 MB 文件：显式例外

| 路径 | 字节 | MB |
| --- | --- | --- |
| WORKSPACE_HASH_MANIFEST.json | 47608193 | 47.608 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/01_system_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_presentation_028.pptx | 7155846 | 7.156 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/02_peer_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_presentation_028.pptx | 7155846 | 7.156 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/DSP/Examples/ARM/arm_linear_interp_example/arm_linear_interp_data.c | 4322086 | 4.322 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/DSP/Examples/ARM/arm_linear_interp_example/arm_linear_interp_data.c | 4322086 | 4.322 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/02_peer_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_document_027.pdf | 3648931 | 3.649 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/01_system_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_document_027.pdf | 3648931 | 3.649 |

## 六模块后缀完整分布（含缓存，后缀统一小写）

### 01_lower_firmware_ps_pl

16,964 项，958.643 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| .dcp | 82 | 136.622 |
| .vhd | 142 | 108.141 |
| .html | 33 | 96.322 |
| .c | 2539 | 59.576 |
| .dat | 3 | 58.497 |
| .lib | 4 | 54.733 |
| .crf | 116 | 54.442 |
| .csv | 3 | 47.401 |
| .h | 3175 | 43.776 |
| .a | 141 | 38.413 |
| .xml | 192 | 31.220 |
| .v | 354 | 28.133 |
| .rpx | 18 | 26.399 |
| .obj | 943 | 25.670 |
| .vhdl | 85 | 23.407 |
| .bit | 15 | 14.542 |
| .log | 98 | 7.670 |
| .elf | 14 | 7.435 |
| .sv | 295 | 7.058 |
| .xsa | 9 | 6.059 |
| .xci | 156 | 5.196 |
| .make | 966 | 4.528 |
| .zip | 8 | 4.108 |
| (无后缀) | 448 | 3.823 |
| .bin | 43 | 3.739 |
| .idx | 410 | 3.536 |
| .d | 1017 | 3.372 |
| .o | 148 | 3.326 |
| .txt | 770 | 3.299 |
| .rpt | 57 | 3.055 |
| .hwh | 5 | 2.978 |
| .s | 491 | 2.824 |
| .cxx | 119 | 2.773 |
| .xdc | 228 | 2.646 |
| .json | 96 | 2.622 |
| .pb | 107 | 2.381 |
| .cpp | 73 | 2.332 |
| .tcl | 90 | 1.814 |
| .cmake | 1263 | 1.789 |
| .internal | 100 | 1.607 |
| .vds | 29 | 1.523 |
| .map | 4 | 1.376 |
| .out | 41 | 1.370 |
| .hwdef | 8 | 1.275 |
| .yaml | 48 | 1.266 |
| .axf | 2 | 1.218 |
| .protoinst | 32 | 1.170 |
| .dts | 24 | 1.075 |
| .bd | 7 | 1.061 |
| .wdb | 2 | 0.990 |
| .sh | 127 | 0.928 |
| .htm | 4 | 0.525 |
| .hex | 2 | 0.503 |
| .png | 2 | 0.500 |
| .vdi | 3 | 0.464 |
| .do | 126 | 0.455 |
| .ini | 15 | 0.375 |
| .jsc | 2 | 0.364 |
| .sunhao | 2 | 0.361 |
| .lenovo | 2 | 0.354 |
| .js | 64 | 0.318 |
| .dep | 2 | 0.282 |
| .bda | 31 | 0.274 |
| .ninja | 4 | 0.231 |
| .wdf | 28 | 0.208 |
| .yuwenjie | 2 | 0.184 |
| .dtsi | 24 | 0.170 |
| .mmi | 15 | 0.159 |
| .mem | 25 | 0.147 |
| .rld | 19 | 0.144 |
| .uvprojx | 2 | 0.128 |
| .pyc | 4 | 0.125 |
| .dll | 54 | 0.121 |
| .so | 54 | 0.121 |
| .xpr | 3 | 0.121 |
| .su | 113 | 0.116 |
| .in | 36 | 0.112 |
| .mif | 66 | 0.108 |
| .py | 22 | 0.102 |
| .bak | 5 | 0.094 |
| .cc | 27 | 0.088 |
| .lst | 2 | 0.078 |
| .ld | 12 | 0.076 |
| .coe | 66 | 0.074 |
| .vho | 18 | 0.065 |
| .veo | 18 | 0.061 |
| .uvoptx | 2 | 0.061 |
| .md | 9 | 0.060 |
| .jou | 38 | 0.042 |
| .vh | 7 | 0.040 |
| .bmm | 9 | 0.032 |
| .ts | 258 | 0.030 |
| .svh | 4 | 0.029 |
| .bat | 47 | 0.025 |
| .m | 4 | 0.023 |
| .ioc | 2 | 0.022 |
| .prj | 23 | 0.021 |
| .smi | 12 | 0.019 |
| .includecache | 9 | 0.019 |
| .dbgconf | 4 | 0.019 |
| .bxml | 5 | 0.015 |
| .ui | 3 | 0.014 |
| .rst | 137 | 0.010 |
| .conf | 18 | 0.010 |
| .0 | 2 | 0.005 |
| .spfm | 3 | 0.004 |
| .opt | 9 | 0.004 |
| .lnp | 2 | 0.003 |
| .check_cache | 21 | 0.002 |
| .spec | 9 | 0.002 |
| .xpfm | 3 | 0.001 |
| .lpr | 3 | 0.001 |
| .udo | 40 | 0.001 |
| .sct | 2 | 0.001 |
| .size | 9 | 0.001 |
| .bif | 2 | 0.001 |
| .scvd | 2 | 0.001 |
| .marks | 190 | 0.001 |
| .wpc | 3 | 0.000 |
| .verify_globs | 2 | 0.000 |
| .checksum | 6 | 0.000 |
| .iex | 2 | 0.000 |
| .var | 9 | 0.000 |

### 02_upper_host_pc

715 项，39.250 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| .exe | 8 | 14.979 |
| .o | 9 | 13.453 |
| .idx | 602 | 7.027 |
| .dll | 3 | 2.645 |
| .cpp | 28 | 0.360 |
| .h | 25 | 0.196 |
| .release | 1 | 0.166 |
| .debug | 1 | 0.166 |
| .pyc | 8 | 0.065 |
| (无后缀) | 1 | 0.060 |
| .md | 8 | 0.042 |
| .py | 7 | 0.040 |
| .json | 6 | 0.029 |
| .user | 1 | 0.016 |
| .pro | 4 | 0.003 |
| .ui | 2 | 0.001 |
| .stash | 1 | 0.001 |

### 03_algo_python

131 项，2.600 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| .py | 90 | 1.550 |
| .json | 2 | 0.534 |
| .pyc | 15 | 0.420 |
| .md | 11 | 0.046 |
| .sh | 7 | 0.037 |
| .ipynb | 2 | 0.006 |
| .c | 2 | 0.005 |
| .yaml | 1 | 0.001 |
| .txt | 1 | 0.000 |

### 04_data_and_schemas

558 项，141.405 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| .csv | 482 | 117.040 |
| .pptx | 2 | 14.312 |
| .pdf | 4 | 8.925 |
| .xlsx | 15 | 0.800 |
| .pcm24le | 4 | 0.188 |
| .md | 19 | 0.113 |
| .yaml | 16 | 0.012 |
| .json | 10 | 0.008 |
| .txt | 6 | 0.008 |

### 05_results_and_figures

6,205 项，327.775 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| .png | 1905 | 182.279 |
| .csv | 3571 | 139.909 |
| .json | 477 | 1.369 |
| .pptx | 2 | 1.298 |
| .html | 2 | 0.897 |
| .md | 112 | 0.599 |
| .patch | 2 | 0.318 |
| .xml | 7 | 0.288 |
| .py | 16 | 0.241 |
| .log | 85 | 0.200 |
| .pcm24le | 3 | 0.141 |
| .cpp | 4 | 0.122 |
| .h | 6 | 0.101 |
| .yaml | 7 | 0.007 |
| .pro | 4 | 0.003 |
| .sh | 2 | 0.002 |

### 06_archive_and_patches

19,727 项，1,661.399 MB。

| 后缀 | 数量 | MB |
| --- | --- | --- |
| (无后缀) | 268 | 608.795 |
| .so | 298 | 302.624 |
| .pyc | 7734 | 162.072 |
| .json | 91 | 130.960 |
| .py | 7700 | 125.409 |
| .pak | 446 | 124.890 |
| .csv | 431 | 51.078 |
| .md | 132 | 39.394 |
| .dat | 31 | 23.616 |
| .0 | 17 | 16.361 |
| .js | 39 | 9.770 |
| .ttf | 43 | 7.751 |
| .c | 76 | 6.627 |
| .1 | 5 | 6.527 |
| .pyi | 743 | 4.618 |
| .o | 58 | 4.571 |
| .npz | 25 | 3.832 |
| .hyb | 104 | 3.525 |
| .txt | 122 | 2.163 |
| .deb | 1 | 2.126 |
| .headless_shell | 1 | 2.022 |
| .h | 202 | 1.910 |
| .ts | 4 | 1.820 |
| .7 | 1 | 1.800 |
| .bin | 2 | 1.482 |
| .6 | 1 | 1.460 |
| .afm | 61 | 1.363 |
| .wps | 1 | 1.352 |
| .pxd | 183 | 1.049 |
| .tgt | 8 | 0.888 |
| .pem | 3 | 0.845 |
| .cpp | 50 | 0.684 |
| .vpi | 7 | 0.586 |
| .4 | 1 | 0.586 |
| .pxi | 26 | 0.577 |
| .css | 14 | 0.542 |
| .18 | 1 | 0.519 |
| .npy | 17 | 0.459 |
| .gz | 17 | 0.382 |
| .pcm24le | 8 | 0.375 |
| .pyx | 23 | 0.333 |
| .a | 6 | 0.320 |
| .v | 17 | 0.272 |
| .emf | 4 | 0.268 |
| .3 | 1 | 0.266 |
| .patch | 3 | 0.249 |
| .png | 28 | 0.240 |
| .sav | 48 | 0.216 |
| .arff | 16 | 0.210 |
| .hpp | 22 | 0.156 |
| .xsl | 7 | 0.154 |
| .svg | 26 | 0.145 |
| .license | 2 | 0.129 |
| .2 | 2 | 0.105 |
| .wav | 22 | 0.072 |
| .mat | 111 | 0.071 |
| .log | 4 | 0.062 |
| .jpg | 1 | 0.061 |
| .f90 | 124 | 0.059 |
| .toml | 2 | 0.055 |
| .vpl | 1 | 0.051 |
| .pdf | 11 | 0.042 |
| .mplstyle | 31 | 0.039 |
| .pptx | 1 | 0.034 |
| .ps1 | 10 | 0.033 |
| .17 | 1 | 0.030 |
| .xml | 4 | 0.028 |
| .f | 50 | 0.024 |
| .rst | 4 | 0.022 |
| .external | 1 | 0.020 |
| .rng | 1 | 0.018 |
| .tpl | 16 | 0.018 |
| .fits | 2 | 0.017 |
| .vl | 5 | 0.015 |
| .python | 1 | 0.015 |
| .build | 9 | 0.013 |
| .html | 9 | 0.011 |
| .apache | 1 | 0.010 |
| .sh | 10 | 0.009 |
| .pb | 1 | 0.008 |
| .xlsx | 1 | 0.007 |
| .fish | 3 | 0.007 |
| .deps | 4 | 0.006 |
| .cmake | 2 | 0.006 |
| .ld | 1 | 0.006 |
| .pyf | 16 | 0.006 |
| .stash | 7 | 0.005 |
| .ani | 1 | 0.004 |
| .yaml | 4 | 0.004 |
| .template | 2 | 0.004 |
| .nc | 3 | 0.003 |
| .asm | 2 | 0.003 |
| .r | 1 | 0.003 |
| .csh | 3 | 0.003 |
| .vams | 2 | 0.003 |
| .psf | 1 | 0.002 |
| .xrc | 1 | 0.002 |
| .obj | 2 | 0.002 |
| .pkl | 2 | 0.001 |
| .conf | 16 | 0.001 |
| .bsd | 1 | 0.001 |
| .mjs | 1 | 0.001 |
| .typed | 17 | 0.001 |
| .12 | 6 | 0.001 |
| .cfg | 5 | 0.001 |
| .grd | 1 | 0.000 |
| .webmanifest | 1 | 0.000 |
| .ini | 2 | 0.000 |
| .pc | 2 | 0.000 |
| .f95 | 2 | 0.000 |
| .lua | 1 | 0.000 |
| .cmd | 1 | 0.000 |
| .sha256 | 1 | 0.000 |
| .inc | 2 | 0.000 |

## Top 20 目录：递归体积

| 目录 | 文件/链接数量 | MB |
| --- | --- | --- |
| 06_archive_and_patches | 19727 | 1,661.399 |
| 06_archive_and_patches/05_environments_and_caches | 12581 | 1,256.551 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation | 12399 | 1,243.253 |
| 01_lower_firmware_ps_pl | 16964 | 958.643 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers | 599 | 674.451 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv | 11777 | 567.977 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib | 11751 | 567.944 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12 | 11751 | 567.944 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages | 11751 | 567.944 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228 | 305 | 396.335 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64 | 303 | 396.335 |
| 05_results_and_figures | 6205 | 327.775 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference | 4638 | 311.857 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228 | 289 | 272.988 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64 | 287 | 272.988 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning | 4891 | 259.627 |
| 05_results_and_figures/00_gen1_and_transition_figures | 5223 | 252.721 |
| 05_results_and_figures/00_gen1_and_transition_figures/03_simulation_runs | 5120 | 244.712 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference | 4638 | 201.691 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado | 1367 | 200.128 |

## Top 20 高密目录：递归文件数

| 目录 | 文件/链接数量 | MB |
| --- | --- | --- |
| 06_archive_and_patches | 19727 | 1,661.399 |
| 01_lower_firmware_ps_pl | 16964 | 958.643 |
| 06_archive_and_patches/05_environments_and_caches | 12581 | 1,256.551 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation | 12399 | 1,243.253 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv | 11777 | 567.977 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib | 11751 | 567.944 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12 | 11751 | 567.944 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages | 11751 | 567.944 |
| 06_archive_and_patches/04_parallel_projects | 6381 | 178.718 |
| 05_results_and_figures | 6205 | 327.775 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch | 5353 | 151.704 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv | 5348 | 151.692 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib | 5334 | 151.676 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12 | 5334 | 151.676 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages | 5334 | 151.676 |
| 05_results_and_figures/00_gen1_and_transition_figures | 5223 | 252.721 |
| 05_results_and_figures/00_gen1_and_transition_figures/03_simulation_runs | 5120 | 244.712 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning | 4891 | 259.627 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference | 4638 | 201.691 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference | 4638 | 311.857 |

## 重点构建与环境目录

| 目录 | 数量 | MB |
| --- | --- | --- |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Base_station/build | 64 | 3.018 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/.cache | 26 | 0.064 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/build | 82 | 3.996 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/src/.cache | 24 | 0.095 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/zynq_fsbl/build | 60 | 2.049 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.cache | 80 | 11.781 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen | 349 | 86.682 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.hw | 2 | 0.013 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files | 357 | 31.802 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs | 497 | 68.109 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.sim | 28 | 0.155 |
| 01_lower_firmware_ps_pl/02_legacy_sim_and_copies/01_embedded_ultrasonic_locator/build | 6 | 0.175 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Base_station/build | 64 | 3.016 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/Node/build | 71 | 3.302 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/zynq_fsbl/build | 60 | 2.047 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.cache | 5 | 0.008 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen | 470 | 58.748 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.hw | 2 | 0.014 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files | 427 | 33.667 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/bd/system/system.gen | 64 | 1.049 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs | 151 | 45.150 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.sim | 38 | 0.666 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Base_station/.cache | 17 | 0.045 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Base_station/build | 65 | 3.025 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Base_station/src/.cache | 15 | 0.053 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Node/.cache | 20 | 0.054 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Node/build | 71 | 3.317 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/Node/src/.cache | 18 | 0.072 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/build | 0 | 0.000 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/zynq_fsbl/build | 61 | 2.050 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.cache | 5 | 0.008 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen | 470 | 58.748 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.hw | 2 | 0.014 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files | 427 | 33.667 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/bd/system/system.gen | 64 | 1.049 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs | 151 | 45.150 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.sim | 38 | 0.666 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/build | 282 | 4.749 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/build/Debug | 282 | 4.749 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/build/Debug/.cache | 133 | 1.526 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/build | 287 | 4.520 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/build/Debug | 287 | 4.520 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/build/Debug/.cache | 133 | 1.532 |
| 01_lower_firmware_ps_pl/06_siteb_usw3_candidate/src/.cache | 24 | 0.095 |
| 02_upper_host_pc/01_qt_host/slot_system_ui/build | 623 | 30.657 |
| 02_upper_host_pc/01_qt_host/slot_system_ui/build/Desktop_Qt_6_10_2_MinGW_64_bit-Debug/.qtc_clangd/.cache | 602 | 7.027 |
| 04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/build-tests-usw2 | 88 | 1.563 |
| 06_archive_and_patches/03_reports_and_reviews/04_siteb_usw3/build | 434 | 9.958 |
| 06_archive_and_patches/04_parallel_projects/01_carla_vehicle_state/.venv | 1022 | 26.954 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv | 5348 | 151.692 |
| 06_archive_and_patches/05_environments_and_caches/04_qt_builds/slot_system_ui/build-qt6 | 19 | 1.213 |
| 06_archive_and_patches/05_environments_and_caches/04_qt_builds/slot_system_ui/build-tests-usw2 | 11 | 0.818 |
| 06_archive_and_patches/05_environments_and_caches/04_qt_builds/slot_system_ui/build-wave-usw2 | 20 | 1.371 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.cache | 22 | 0.825 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers | 599 | 674.451 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv | 11777 | 567.977 |

## 全部 >2 MB 文件清单

| 路径 | 字节 | MB | 拟处理 |
| --- | --- | --- | --- |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/chrome | 278568152 | 278.568 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/chrome-headless-shell | 189181152 | 189.181 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/playwright/driver/node | 123459976 | 123.460 | 忽略 |
| WORKSPACE_HASH_MANIFEST.json | 47608193 | 47.608 | 跟踪：显式例外 |
| 06_archive_and_patches/00_audit_evidence/migration_plan.json | 45519603 | 45.520 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/migration_plan.json | 45518360 | 45.518 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/WORKSPACE_HASH_MANIFEST.json | 25210786 | 25.211 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/numpy.libs/libscipy_openblas64_-017048f4.so | 25128625 | 25.129 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages/numpy.libs/libscipy_openblas64_-017048f4.so | 25128625 | 25.129 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy.libs/libscipy_openblas-5f890258.so | 25094609 | 25.095 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/file_migration_map.csv | 24877603 | 24.878 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/WidevineCdm/_platform_specific/linux_x64/libwidevinecdm.so | 21681344 | 21.681 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/ReceivedTofile-TCPCLIENT-2026_10_12_14-20-51.DAT | 19624039 | 19.624 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/ReceivedTofile-COM3-2026_10_12_14-51-58.DAT | 19591330 | 19.591 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/workspace_audit_and_plan.md | 19418769 | 19.419 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/full_mapping_appendix.md | 19387186 | 19.387 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/ReceivedTofile-MERGED-2026_10_12-235frames.DAT | 19282072 | 19.282 | 忽略 |
| 05_results_and_figures/00_gen1_and_transition_figures/03_simulation_runs/real_data_replay/current/real_static_range_study/20260720_static_ls_stage/ls_frame_results.csv | 16299393 | 16.299 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/遮挡基站1/波形数据.csv | 16017941 | 16.018 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/02_peer_copy/E05_Waveform_Capture/BS1_Block/E05_Waveform_Capture_BS1_Occluded_Ultrasonic_UNKNOWN_DATE_BS1_Block_waveform_067.csv | 16017941 | 16.018 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/01_system_copy/E05_Waveform_Capture/BS1_Block/E05_Waveform_Capture_BS1_Occluded_Ultrasonic_UNKNOWN_DATE_BS1_Block_waveform_067.csv | 16017941 | 16.018 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/遮挡基站2/波形数据.csv | 15788773 | 15.789 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/02_peer_copy/E05_Waveform_Capture/BS2_Block/E05_Waveform_Capture_BS2_Occluded_Ultrasonic_UNKNOWN_DATE_BS2_Block_waveform_068.csv | 15788773 | 15.789 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/01_system_copy/E05_Waveform_Capture/BS2_Block/E05_Waveform_Capture_BS2_Occluded_Ultrasonic_UNKNOWN_DATE_BS2_Block_waveform_068.csv | 15788773 | 15.789 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/data/无遮挡/波形数据.csv | 15594276 | 15.594 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/02_peer_copy/E05_Waveform_Capture/Unoccluded/E05_Waveform_Capture_Unoccluded_Ultrasonic_UNKNOWN_DATE_Unoccluded_waveform_066.csv | 15594276 | 15.594 | 忽略 |
| 04_data_and_schemas/03_raw_sessions_historical/01_organized_archive/01_system_copy/E05_Waveform_Capture/Unoccluded/E05_Waveform_Capture_Unoccluded_Ultrasonic_UNKNOWN_DATE_Unoccluded_waveform_066.csv | 15594276 | 15.594 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/resources.pak | 15569996 | 15.570 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ipshared/3c0c/hdl/blk_mem_gen_v8_4_vhsyn_rfs.vhd | 14870107 | 14.870 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen/sources_1/bd/system/ipshared/3c0c/hdl/blk_mem_gen_v8_4_vhsyn_rfs.vhd | 14870107 | 14.870 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen/sources_1/bd/system/ipshared/3c0c/hdl/blk_mem_gen_v8_4_vhsyn_rfs.vhd | 14870107 | 14.870 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/impl_1/system_wrapper_routed.dcp | 14267606 | 14.268 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/Lib/ARM/arm_cortexM3b_math.lib | 13694834 | 13.695 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/Lib/ARM/arm_cortexM3b_math.lib | 13694834 | 13.695 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/Lib/ARM/arm_cortexM3l_math.lib | 13671734 | 13.672 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/Lib/ARM/arm_cortexM3l_math.lib | 13671734 | 13.672 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/01_carla_vehicle_state/.venv/lib/python3.12/site-packages/carla.cpython-312-x86_64-linux-gnu.so | 13666608 | 13.667 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/impl_1/system_wrapper_physopt.dcp | 11962311 | 11.962 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/impl_1/system_wrapper_placed.dcp | 11961933 | 11.962 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/icudtl.dat | 10876560 | 10.877 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/icudtl.dat | 10876560 | 10.877 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages/numpy/_core/_multiarray_umath.cpython-312-x86_64-linux-gnu.so | 10682329 | 10.682 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/numpy/_core/_multiarray_umath.cpython-312-x86_64-linux-gnu.so | 10682289 | 10.682 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/dependency_evidence.json | 9803907 | 9.804 | 忽略 |
| 02_upper_host_pc/01_qt_host/slot_system_ui/build/Desktop_Qt_6_10_2_MinGW_64_bit-Debug/debug/slot_system_ui.exe | 9707373 | 9.707 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_watchdog_check/health_diagnostics.csv | 9346749 | 9.347 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_img_opt_top_0_0/system_img_opt_top_0_0_sim_netlist.vhdl | 9093733 | 9.094 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical/health_diagnostics.csv | 8898377 | 8.898 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_verified/health_diagnostics.csv | 8898377 | 8.898 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/impl_1/system_wrapper_power_routed.rpx | 8200822 | 8.201 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/impl_1/system_wrapper_power_routed.rpx | 8014438 | 8.014 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/impl_1/system_wrapper_power_routed.rpx | 8014438 | 8.014 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/impl_1/system_wrapper_routed.dcp | 7940278 | 7.940 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/impl_1/system_wrapper_routed.dcp | 7940278 | 7.940 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_img_opt_top_0_0/system_img_opt_top_0_0_sim_netlist.v | 7366552 | 7.367 | 忽略 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/02_peer_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_presentation_028.pptx | 7155846 | 7.156 | 跟踪：显式例外 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/01_system_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_presentation_028.pptx | 7155846 | 7.156 | 跟踪：显式例外 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/impl_1/system_wrapper_physopt.dcp | 7104372 | 7.104 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/impl_1/system_wrapper_physopt.dcp | 7104372 | 7.104 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/impl_1/system_wrapper_placed.dcp | 7104053 | 7.104 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/impl_1/system_wrapper_placed.dcp | 7104053 | 7.104 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/impl_1/system_wrapper_opt.dcp | 6996629 | 6.997 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/optimize/_highspy/_core.cpython-312-x86_64-linux-gnu.so | 6755920 | 6.756 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/libGLESv2.so | 6476448 | 6.476 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/libGLESv2.so | 6476448 | 6.476 | 忽略 |
| 05_results_and_figures/00_gen1_and_transition_figures/03_simulation_runs/acoustic_simulation/legacy_runs/out_four_ring9_fusion_debug/03_gcc_phat_curves.png | 5966650 | 5.967 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/kiwisolver/_cext.cpython-312-x86_64-linux-gnu.so | 5739552 | 5.740 | 忽略 |
| 05_results_and_figures/00_gen1_and_transition_figures/03_simulation_runs/acoustic_simulation/legacy_runs/out_noise_fan_debug/03_gcc_phat_curves.png | 5388764 | 5.389 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/lxml/etree.cpython-312-x86_64-linux-gnu.so | 5276624 | 5.277 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/pillow.libs/libavif-a883386a.so.16.4.1 | 5183009 | 5.183 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/ffmpeg-1011/ffmpeg-linux | 5101056 | 5.101 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/impl_1/system_wrapper_opt.dcp | 5004117 | 5.004 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/impl_1/system_wrapper_opt.dcp | 5004117 | 5.004 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.runs/synth_1/system_wrapper.dcp | 4829725 | 4.830 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.runs/synth_1/system_wrapper.dcp | 4829725 | 4.830 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.srcs/utils_1/imports/synth_1/pdm_rx.dcp | 4828058 | 4.828 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.srcs/utils_1/imports/synth_1/pdm_rx.dcp | 4828058 | 4.828 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/fontTools/misc/bezierTools.cpython-312-x86_64-linux-gnu.so | 4786296 | 4.786 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/ipstatic/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/ip/fir_compiler_bandpass_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/ip/fir_compiler_comp_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/ipstatic/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen/sources_1/ip/fir_compiler_bandpass_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen/sources_1/ip/fir_compiler_comp_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/ipstatic/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen/sources_1/ip/fir_compiler_bandpass_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen/sources_1/ip/fir_compiler_comp_0/hdl/fir_compiler_v7_2_vh_rfs.vhd | 4755180 | 4.755 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium-1228/chrome-linux64/libvk_swiftshader.so | 4663480 | 4.663 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/libvk_swiftshader.so | 4663480 | 4.663 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/headless_lib_strings.pak | 4582170 | 4.582 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/sparse/_sparsetools.cpython-312-x86_64-linux-gnu.so | 4554512 | 4.555 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/DSP/Examples/ARM/arm_linear_interp_example/arm_linear_interp_data.c | 4322086 | 4.322 | 跟踪：显式例外 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/DSP/Examples/ARM/arm_linear_interp_example/arm_linear_interp_data.c | 4322086 | 4.322 | 跟踪：显式例外 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/io/_fast_matrix_market/_fmm_core.cpython-312-x86_64-linux-gnu.so | 4098088 | 4.098 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_watchdog_check/scored_frames.csv | 3942431 | 3.942 | 忽略 |
| 02_upper_host_pc/03_timeslot_reference/TIMESLOTSYSTEM/output/main.exe | 3744284 | 3.744 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.runs/system_img_opt_top_0_0_synth_1/system_img_opt_top_0_0.dcp | 3737736 | 3.738 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_img_opt_top_0_0/system_img_opt_top_0_0.dcp | 3737736 | 3.738 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical/scored_frames.csv | 3686036 | 3.686 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_verified/scored_frames.csv | 3686036 | 3.686 | 忽略 |
| 06_archive_and_patches/08_migration_verification/01_phase1_audit/06_archive_and_patches/00_audit_evidence/duplicate_content_groups.json | 3657569 | 3.658 | 忽略 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/02_peer_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_document_027.pdf | 3648931 | 3.649 | 跟踪：显式例外 |
| 04_data_and_schemas/01_schemas_and_protocols/02_historical_references/01_system_copy/Documents/E99_Project_Reference_Information_Pending_Unverified_Sensor_UNKNOWN_DATE_Documents_document_027.pdf | 3648931 | 3.649 | 跟踪：显式例外 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/matplotlib/ft2font.cpython-312-x86_64-linux-gnu.so | 3394152 | 3.394 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/PIL/_imaging.cpython-312-x86_64-linux-gnu.so | 3365761 | 3.366 | 忽略 |
| 02_upper_host_pc/01_qt_host/slot_system_ui/build/Desktop_Qt_6_10_2_MinGW_64_bit-Debug/debug/MainWindow.o | 3358937 | 3.359 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/playwright/driver/package/lib/coreBundle.js | 3352341 | 3.352 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_watchdog_check/replay_frames.csv | 3172032 | 3.172 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/playwright/driver/package/lib/utilsBundle.js | 3143574 | 3.144 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical/replay_frames.csv | 2992258 | 2.992 | 忽略 |
| 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_verified/replay_frames.csv | 2992258 | 2.992 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/lxml/objectify.cpython-312-x86_64-linux-gnu.so | 2920920 | 2.921 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/platform/export/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/mem_init_files/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/xcelium/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/questa/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/xsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/riviera/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/modelsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/activehdl/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.ip_user_files/sim_scripts/system/vcs/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vitis/platform/export/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/mem_init_files/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/xcelium/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/questa/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/xsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/riviera/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/modelsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/activehdl/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.ip_user_files/sim_scripts/system/vcs/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/platform/export/platform/hw/sdt/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/mem_init_files/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/xcelium/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/questa/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/xsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/riviera/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/modelsim/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/activehdl/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.ip_user_files/sim_scripts/system/vcs/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/ps7_init.html | 2918841 | 2.919 | 忽略 |
| 06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/结果快照/E_六方法逐帧结果.csv | 2890578 | 2.891 | 忽略 |
| 06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/E_六方法逐帧结果.csv | 2890578 | 2.891 | 忽略 |
| 05_results_and_figures/01_gen2_legacy_plots/01_rh0/v0_2/E_六方法逐帧结果.csv | 2890578 | 2.891 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/01_stage_rtl_tools/usr/lib/x86_64-linux-gnu/ivl/ivl | 2873976 | 2.874 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/numpy.libs/libgfortran-83c28eba-b4027c22.so.5.0.0 | 2862249 | 2.862 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages/numpy.libs/libgfortran-83c28eba-b4027c22.so.5.0.0 | 2862249 | 2.862 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/Lib/IAR/iar_cortexM3b_math.a | 2846972 | 2.847 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/Lib/IAR/iar_cortexM3b_math.a | 2846972 | 2.847 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/Lib/IAR/iar_cortexM3l_math.a | 2840164 | 2.840 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/Lib/IAR/iar_cortexM3l_math.a | 2840164 | 2.840 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy.libs/libgfortran-040039e1-0352e75f.so.5.0.0 | 2833617 | 2.834 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy.libs/libgfortran-83c28eba.so.5.0.0 | 2714697 | 2.715 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150-I_V70_0507/Drivers/CMSIS/Lib/GCC/libarm_cortexM3l_math.a | 2688050 | 2.688 | 忽略 |
| 01_lower_firmware_ps_pl/05_uwb_reference/LD150_V70_0507/Drivers/CMSIS/Lib/GCC/libarm_cortexM3l_math.a | 2688050 | 2.688 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/yaml/_yaml.cpython-312-x86_64-linux-gnu.so | 2679264 | 2.679 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_xbar_0/system_xbar_0.xml | 2576178 | 2.576 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/linalg/_flapack.cpython-312-x86_64-linux-gnu.so | 2568753 | 2.569 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/special/cython_special.cpython-312-x86_64-linux-gnu.so | 2446128 | 2.446 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ipshared/ac72/hdl/fifo_generator_v13_2_vhsyn_rfs.vhd | 2439939 | 2.440 | 忽略 |
| 02_upper_host_pc/03_timeslot_reference/TIMESLOTSYSTEM/output/libstdc++-6.dll | 2430546 | 2.431 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/fft/_duccfft/pyduccfft.cpython-312-x86_64-linux-gnu.so | 2389288 | 2.389 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages/pandas/_libs/hashtable.cpython-312-x86_64-linux-gnu.so | 2374448 | 2.374 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/pandas/_libs/hashtable.cpython-312-x86_64-linux-gnu.so | 2374344 | 2.374 | 忽略 |
| 06_archive_and_patches/04_parallel_projects/02_learning_scratch/.venv/lib/python3.12/site-packages/pandas/_libs/groupby.cpython-312-x86_64-linux-gnu.so | 2237848 | 2.238 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/pandas/_libs/groupby.cpython-312-x86_64-linux-gnu.so | 2237744 | 2.238 | 忽略 |
| 06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_1/D_逐帧消融结果.csv | 2229753 | 2.230 | 忽略 |
| 05_results_and_figures/01_gen2_legacy_plots/01_rh0/v0_1/D_逐帧消融结果.csv | 2229753 | 2.230 | 忽略 |
| 06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/结果快照/M5_逐站诊断.csv | 2139823 | 2.140 | 忽略 |
| 06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/M5_逐站诊断.csv | 2139823 | 2.140 | 忽略 |
| 05_results_and_figures/01_gen2_legacy_plots/01_rh0/v0_2/M5_逐站诊断.csv | 2139823 | 2.140 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/01_stage_rtl_tools/iverilog_12.0-2build2_amd64.deb | 2125764 | 2.126 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vitis/logs/ide_verbose.log | 2114213 | 2.114 | 忽略 |
| 01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/system_processing_system7_0_0.xml | 2110463 | 2.110 | 忽略 |
| 01_lower_firmware_ps_pl/03_fixed_positioning_reference/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/system_processing_system7_0_0.xml | 2102139 | 2.102 | 忽略 |
| 01_lower_firmware_ps_pl/04_wave_capture_reference/vivado/vivado.gen/sources_1/bd/system/ip/system_processing_system7_0_0/system_processing_system7_0_0.xml | 2102139 | 2.102 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/scipy/special/_ufuncs_cxx.cpython-312-x86_64-linux-gnu.so | 2081448 | 2.081 | 忽略 |
| 02_upper_host_pc/01_qt_host/slot_system_ui/build/Desktop_Qt_6_10_2_MinGW_64_bit-Debug/debug/MapView.o | 2057581 | 2.058 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.venv/lib/python3.12/site-packages/pyroomacoustics/build_rir.cpython-312-x86_64-linux-gnu.so | 2022248 | 2.022 | 忽略 |
| 06_archive_and_patches/05_environments_and_caches/05_simulation/.playwright-browsers/chromium_headless_shell-1228/chrome-headless-shell-linux64/LICENSE.headless_shell | 2021680 | 2.022 | 忽略 |

## 大小写冲突与 Windows 构建机

core.ignorecase=false 只控制 Git 判断，不赋予文件系统大小写敏感能力。优先使用 Linux/WSL 的 Linux 文件系统克隆，避免直接检出到 /mnt/c 或 Windows 默认不敏感文件系统。Windows 大小写敏感目录也须先验证 Git/IDE/构建工具行为，不能通过改名、合并、覆盖解决冲突。以下列出完整相对路径折叠后的冲突（含冲突目录内文件）：

- 04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/p03_test_artifacts/SYNTHETIC_E2_FINAL ↔ 04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/p03_test_artifacts/SYNTHETIC_E2_final
- 04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/p03_test_artifacts/SYNTHETIC_E2_FINAL/p03_logs ↔ 04_data_and_schemas/05_synthetic_fixtures/03_qt_regression/slot_system_ui/p03_test_artifacts/SYNTHETIC_E2_final/p03_logs

## SHA256 校验与第二阶段基线

- 根哈希清单 SHA256：c6818f28723d5dc7704e7049b984d795d912e8aa6785afd73bfff10b3b9d6559；sidecar 一致：True。
- 清单普通文件/链接条目核对 43434 项；哈希不一致 29 项，缺失 0 项。历史清单不因本报告新增而回写。
- 当前既有文件快照聚合 SHA256：722078f78dfc82b5d2cc19bc6ac95e6c239d3ecfdf2c50fc03d07ff68d58d541。
- 聚合算法：按 Python 字符串排序相对路径，逐项 [path,kind,size,sha256]，json.dumps(ensure_ascii=False,separators=(逗号,冒号)) UTF-8 加 LF，依次输入 SHA256。排除根管理目录，不跟随链接；后续复核排除本报告及新增 Git 文件，新文件单列。
- 给定冻结配置 SHA256 命中：
  - 06_archive_and_patches/01_frozen_snapshots/03_gen4_pre_watchdog/config.yaml
  - 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/stage_a_cli_synthetic_check/config.yaml
  - 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical/config.yaml
  - 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_verified/config.yaml
  - 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/historical_watchdog_check/config.yaml
  - 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/synthetic_verified/config.yaml
  - 05_results_and_figures/03_events_interface_validation_20261209/cli/synthetic/config.yaml
  - 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/config.yaml

### 历史清单哈希不一致

- 02_upper_host_pc/01_qt_host/slot_system_ui/E2Control.h
- 02_upper_host_pc/01_qt_host/slot_system_ui/ExperimentLog.h
- 02_upper_host_pc/01_qt_host/slot_system_ui/MainWindow.cpp
- 02_upper_host_pc/01_qt_host/slot_system_ui/check_e2_logs.py
- 02_upper_host_pc/01_qt_host/slot_system_ui/p03_logger_runtime_test.cpp
- 02_upper_host_pc/01_qt_host/slot_system_ui/p03_logger_runtime_test.pro
- 02_upper_host_pc/01_qt_host/slot_system_ui/slot_system_ui.pro
- 02_upper_host_pc/01_qt_host/slot_system_ui/test_p03_schema.py
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/E2Control.h
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/ExperimentLog.h
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/MainWindow.cpp
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/check_e2_logs.py
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/p03_logger_runtime_test.cpp
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/p03_logger_runtime_test.pro
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/slot_system_ui.pro
- 02_upper_host_pc/02_siteb_usw3_candidate/slot_system_ui/test_p03_schema.py
- 02_upper_host_pc/README.md
- 03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/README.md
- 03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition/tools/check_siteb_session.py
- 03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition/tools/run_validation.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/README.md
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/evaluate.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/replay.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/run_session.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/run_synthetic_benchmark.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_evaluate.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/tests/test_run_session.py
- 03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/watchdog_delivery_report.md
- 04_data_and_schemas/01_schemas_and_protocols/README.md

本次审计首尾全量 SHA256 复核：44,305 项，变化 0 项。此结论证明审计期间字节稳定，不替代上述历史差异说明。

## 第二阶段：等待用户确认，尚未执行

1. 确认跟踪范围及上述大文件例外后，解决已有空 .git/ 的写权限，再执行 git init -b main。设置 core.autocrlf=false、core.ignorecase=false、core.quotepath=false；隔离继承的 clean/smudge filter、全局 attributes/excludes，并检查既有 .gitattributes。
2. .gitattributes 拟使用全局 * -text 禁止归一化；仅二进制后缀加 -diff，如 *.png -diff、*.pdf -diff、*.pptx -diff。不设 text=auto 或 eol。暂存后比对 index blob 与文件 SHA256，避免仅工作树一致而暂存内容被转换。
3. 首次提交信息：chore: initialize organized workspace baseline (Gen4 655 tests, pre-hardware freeze)。附注标签 v1.0-pre-hw-freeze 记录冻结配置 SHA256 017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe 与 Gen4 655/655 + 整理工具 26/26。软件测试状态为既有验收记录，本轮没有重跑。
4. 新增 00_GIT_WORKFLOW.md：hardware/*、paper/* 分支，按实验提交，附注 Tag，远端备份与独立冷备份边界，优先 git revert、误操作 reflog 恢复；禁止对冻结树执行 clean/reset --hard。
5. 核验实际跟踪数量/字节、>5 MB 例外、git status 干净、冻结与全部既有文件 SHA256 零变化。当前大清单及协议材料为既有大文件，并非本次新引入；所有新增文件须 <=5 MB。
