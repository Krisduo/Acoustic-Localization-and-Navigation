# Site B采集链路｜Vitis测试转交文档

## 一、转交结论

本目录包含Site B采集链路的独立开发副本。软件模拟、Qt上位机构建和主机侧协议测试已经通过，但尚未完成Vitis ARM ELF构建、烧录和硬件台架测试。

现场工作的目标是：在独立Vitis工作副本中构建Node测试固件，连接配套USW3上位机，完成台架验收。不得覆盖正式工程、不得把测试固件直接作为正式实验固件，也不得用测试数据调整Range Health v0.2。

当前采集准入状态为`CONDITIONAL`。只有本文件第九节的硬件准入项全部通过，才能另行审核是否允许正式Site B采集。

## 二、必须使用的工程

真正的同传Node工程：

```text
system_mobile_positioning/vitis/Node/
```

硬件平台来源：

```text
system_mobile_positioning/vitis/platform/hw/system_wrapper.xsa
system_mobile_positioning/vitis/platform/export/platform/platform.xpfm
```

禁止误用：

```text
system_wave_capture/vitis/Node/
```

后者是历史波形批量导出工程，不是本次四站TOF、定位与E2事件同传工程。

原工程记录显示开发环境为Vitis 2023.2，处理器域为`standalone_ps7_cortexa9_0`。应优先使用相同版本及同一XSA，避免BSP和驱动版本变化。

## 三、交付目录和完整性检查

推荐携带以下两个目录，保持相对层级不变：

```text
PaperB_SiteB_Acquisition_Development/
system_mobile_positioning/
```

前者包含Site B修改副本、上位机、测试和报告；后者提供已知工程骨架、Base Station对照源码及XSA/platform。若不便携带完整`system_mobile_positioning`，至少还必须携带：

```text
system_mobile_positioning/vitis/Node/
system_mobile_positioning/vitis/Base_station/
system_mobile_positioning/vitis/platform/hw/system_wrapper.xsa
```

仅复制`PaperB_SiteB_Acquisition_Development/node/`不足以恢复硬件平台；没有匹配的XSA时不得随意选择另一个平台构建。

传输完成后先校验清单本身。

Linux：

```bash
cd PaperB_SiteB_Acquisition_Development
sha256sum -c 完整SHA256清单.csv.sha256
```

Windows PowerShell：

```powershell
Set-Location PaperB_SiteB_Acquisition_Development
(Get-FileHash '.\完整SHA256清单.csv' -Algorithm SHA256).Hash.ToLower()
Get-Content '.\完整SHA256清单.csv.sha256'
```

两个值必须一致。各文件哈希在`完整SHA256清单.csv`中。传输后若任何源文件哈希不一致，先停止，不要构建或烧录。

## 四、推荐的Vitis建工程方式

### 方式A：复制已知可构建工程后覆盖文件（推荐）

1. 在Vitis机器上完整复制`system_mobile_positioning`到新的测试目录，例如：

   ```text
   system_mobile_positioning_SiteB_Test
   ```

2. 不要在原`system_mobile_positioning`目录内直接修改。
3. 将下表中的开发文件覆盖到测试副本对应位置。
4. 在Vitis中导入测试副本的platform和Node应用。
5. 执行Clean后重新生成/构建，不得复用旧`Node.elf`或旧对象文件。

需要覆盖的文件只有以下11个：

| 开发目录文件 | Vitis测试副本目标 |
|---|---|
| `node/src/bram.c` | `vitis/Node/src/bram.c` |
| `node/src/join_fsm.c` | `vitis/Node/src/join_fsm.c` |
| `node/src/main.c` | `vitis/Node/src/main.c` |
| `node/src/siteb_acquisition.c` | `vitis/Node/src/siteb_acquisition.c`，新增 |
| `node/src/slot_ctrl.c` | `vitis/Node/src/slot_ctrl.c` |
| `node/src/sound_speed.c` | `vitis/Node/src/sound_speed.c` |
| `node/src/wave_stream.c` | `vitis/Node/src/wave_stream.c` |
| `node/inc/siteb_acquisition.h` | `vitis/Node/inc/siteb_acquisition.h`，新增 |
| `node/inc/slot_ctrl.h` | `vitis/Node/inc/slot_ctrl.h` |
| `node/inc/sound_speed.h` | `vitis/Node/inc/sound_speed.h` |
| `node/inc/wave_stream.h` | `vitis/Node/inc/wave_stream.h` |

不要覆盖`lscript.ld`、硬件平台、BSP或其他算法源码。CMake使用`aux_source_directory()`自动收集源文件，因此新增`siteb_acquisition.c`正常情况下无需手工加入源列表；构建日志中必须确认它确实生成了目标文件并参与链接。

### 方式B：新建Vitis平台和应用

仅在方式A无法导入时使用：

1. 从原`system_wrapper.xsa`建立平台组件。
2. 建立`standalone`域，处理器选择`ps7_cortexa9_0`。
3. 建立Empty Application，语言选C。
4. 将原Node工程的全部`src`、`inc`、`lscript.ld`和CMake支持文件加入应用。
5. 再覆盖上表11个Site B文件。
6. 确认链接数学库`m`，保留原链接脚本和原编译定义。

注意：交付副本的`node/src/app.yaml`包含旧机器的Windows绝对路径，不能据此判断当前platform/domain正确。必须在当前Vitis环境重新关联实际platform和domain。

## 五、构建前检查

在Vitis中逐项确认：

- XSA与测试板硬件设计完全一致。
- 处理器为`ps7_cortexa9_0`，域为standalone。
- BSP中存在BRAM、AXI Timer、GPIO、GIC、UARTLite和PS UART驱动。
- `XPAR_AXI_UARTLITE_0_BAUDRATE`和`XPAR_AXI_UARTLITE_1_BAUDRATE`均为115200，数据位8、无校验。
- `protocol.h`中`UWB_SLOT_COUNT=40`、`UWB_SLOT_DURATION_MS=20`、`ACOUSTIC_SLOT_COUNT=4`，完整周期应为0.8 s。
- 必须记录并关闭“跨端时隙常量不一致”风险：当前Node与Base Station的嵌入式`protocol.h`均为40个UWB slot、200 ms声学slot，而配套上位机`Protocol.h`仍保留100个UWB slot、500 ms声学slot。当前检索未发现上位机直接使用这些常量驱动USW3周期解析，但其“严格对齐”注释与实际值不符。进入实机测试前，应确认Gateway/FPGA实际调度确为40×20 ms，并确认上位机这些常量不参与下发；不得为了表面一致而未经时序证据直接改值。
- `siteb_acquisition.c/.h`已出现在工程树中。
- `SITEB_WAVEFORM_ENABLED_DEFAULT=0`。本轮台架优先验证TOF与周期状态，不启用连续完整波形。
- 正式Node工程和原有`Node.elf`已另行只读备份。

建议先使用Debug构建以保留符号；通过后再生成待测试Release构建。不得为了消除警告而修改TOF、声速、Anchor映射、定位求解器或硬件时序。

## 六、构建验收和必须保存的证据

构建必须达到：

1. `Node.elf`完整链接成功，零编译错误、零链接错误。
2. 构建日志中能看到：
   - `siteb_acquisition.c`被编译；
   - `wave_stream.c`使用USW3；
   - 没有引用历史`system_wave_capture`目录；
   - 没有使用旧路径下的对象文件。
3. 检查ELF/Map，确认以下符号存在：
   - `siteb_map_slot`
   - `siteb_cycle_note`
   - `slot_ctrl_get_measurement_position`
   - `wave_stream_begin_boot`
   - `wave_stream_record_measurement`
4. 记录ELF大小和SHA256。

Windows PowerShell计算ELF哈希：

```powershell
Get-FileHash '.\Node.elf' -Algorithm SHA256
```

请保存并回传：

```text
Vitis版本.txt
platform与domain截图.png
完整构建日志.txt
Node.elf.sha256.txt
Node.elf.size.txt
链接Map文件（若生成）
实际使用的system_wrapper.xsa.sha256.txt
```

若构建失败，不要临时删除新字段、回退USW3或修改定位算法来“先跑起来”。请回传第一个编译错误前后至少50行日志、实际Vitis版本、platform/domain和出错文件路径。

## 七、配套上位机

新Node发送USW3，必须使用本目录配套上位机：

```text
host/slot_system_ui/
```

旧USW2上位机不能用于本次硬件验收。

Qt 6构建：

```bash
mkdir -p build/qt_app
cd build/qt_app
qmake6 ../../host/slot_system_ui/slot_system_ui.pro
make -j2
```

Windows可在Qt Creator中打开`slot_system_ui.pro`，选择Qt 6 MinGW套件重新构建。不要复制本机Linux构建产物到Windows。

启动前，将模板复制为上位机工作目录中的配置文件：

```text
config/siteb_config_input.template.json
    -> siteb_config_input.json
```

台架阶段可使用明确标记的测试Site ID，但下列字段必须填写真实测试值或保持`UNKNOWN`；不得填0冒充测量值：

- 实际烧录ELF版本和SHA256；
- Anchor地址、group和slot映射；
- 坐标与声学中心高度；
- Node高度；
- 声速及来源；
- 独立延迟补偿；
- 事件不确定性。

上位机在当前工作目录生成：

```text
p03_logs/<session_id>/tof_raw.csv
p03_logs/<session_id>/cycle_status.csv
p03_logs/<session_id>/events.csv
p03_logs/<session_id>/config_snapshot.json
```

要保存TOF和周期状态，必须先在界面点击“开始E2采集”。台架数据必须在文件名、Site ID和实验记录中标为`BENCH_TEST`，不得混入正式Site B数据。

## 八、烧录与硬件测试顺序

本文件仅提供人工测试步骤，不代表已经授权自动烧录。烧录前应再次确认目标板和ELF均为测试副本。

### 1. 正常四站连续采集

- 启动Node、Gateway和四个Anchor，等待入网与首次时间同步。
- 上位机开始一个`BENCH_TEST` session，连续采集至少10分钟。
- 正常周期预期：
  - `expected_mask=15`
  - `received_mask=15`
  - `fresh_mask=15`
  - `timeout_mask=0`
  - `error_mask=0`
  - `cycle_complete=1`
- 四个有效Range应分别保存正确的`group_idx/bs_addr/raw_acoustic_slot`。

### 2. BS1单轮缺包

- 只让BS1缺失一个真实周期，不改变其他三站。
- 预期该周期BS1位：`received=0`、`fresh=0`、`timeout=1`。
- 若BS1以前有效出现过，`stale=1`；但旧值不得形成新的有效Range。

### 3. BS1连续掉线与恢复

- 连续掉线至少5个周期，再恢复。
- 每个缺失周期都必须单独留有Cycle Status，不能跨周期拼接。
- 恢复后的第一条有效测量必须带新的`measurement_id`和当前`cycle_id`。

### 4. 错误slot

- 通过测试配置或注入器制造无效/未映射slot。
- 预期出现`MEASUREMENT_ERROR`，`tof_raw.csv`中`range_valid=false`。
- 严禁生成`bs_addr=BS1`的有效Range。

### 5. 重复包和顺序异常

- 注入同一周期、同一Anchor的重复测量及乱序包。
- 预期`duplicate_count`或`out_of_order_count`增加，对应观测不进入定位。

### 6. Node重启

- 在同一上位机session中冷重启Node。
- `(node_addr,boot_id)`必须变化；`measurement_id/cycle_id`可重新开始。
- 若boot ID没有变化，停止测试并保留网关时间同步日志。

### 7. 主机重连

- 不重启Node，只断开并恢复主机连接。
- `boot_id`必须保持不变，日志目录不得被覆盖；断线期间的包缺口必须可追踪。

### 8. 计数回卷

- 不等待实际长期运行，使用测试镜像或协议注入器把周期置于`0xFFFFFFFE`附近。
- 验证`0xFFFFFFFE -> 0xFFFFFFFF -> 0`，且同一boot内不与重启混淆。

## 九、硬件采集准入门

以下项目必须全部通过，否则仍保持`CONDITIONAL`：

| 项目 | 放行条件 |
|---|---|
| Vitis构建 | 新ELF可复现构建，哈希已记录 |
| 调度常量 | Node、Base Station、Gateway/FPGA实测周期有证据一致；上位机遗留常量已确认不参与调度/下发 |
| 正常周期 | 连续10分钟身份和mask一致 |
| 严格映射 | 错误slot绝不生成有效BS1 Range |
| fresh/stale | 缺包不复用旧测距作为新输入 |
| 重启身份 | 冷启动boot ID可区分 |
| 主机重连 | boot不变、session不覆盖、缺口可追踪 |
| 串口可靠性 | `priority_queue_drop_count=0`、无法解释的CRC/packet gap为0 |
| 配置快照 | ELF哈希和全部物理配置可追溯 |
| 人工事件 | 1/0/2/0及三轮顺序正确，退出flush可读 |

静态带宽预算为690 B/s，占115200 8N1理论有效容量的5.99%；这不能代替实机验证。若`forward_queue_drop_count`、`priority_queue_drop_count`或`transport_packet_missing`增长，必须先定位IMU转发、突发数据或串口调度问题。

硬件session结束后运行：

```bash
python3 tools/check_siteb_session.py <上位机日志session目录>
```

输出必须为`FORMAL_SESSION_INTEGRITY_PASS`。检查失败时保留全部原始文件，但不得进入正式性能评价。

## 十、出现问题时禁止做的事

- 不要改用`system_wave_capture`工程。
- 不要把非法slot重新回退到BS1。
- 不要用主机收包数伪造`cycle_id`。
- 不要把`device_tick_us`写成波形首采样时间。
- 不要把主机回调时间当作设备采样时间。
- 不要启用完整连续波形来掩盖TOF链路问题。
- 不要修改TOF、声速、Anchor映射、定位算法、Health、LOO或Recovery参数。
- 不要删除失败周期、错误包或队列丢弃记录。
- 不要把台架/注入数据写成Site B正式实验结果。

## 十一、需要回传给开发侧的材料

完成Vitis和台架测试后，请回传一个独立目录，至少包括：

```text
01_Vitis环境与platform说明.md
02_完整构建日志.txt
03_ELF_XSA与源码SHA256.csv
04_烧录记录.md
05_正常四站日志/
06_BS1单轮缺包日志/
07_BS1连续掉线与恢复日志/
08_错误slot与重复乱序日志/
09_Node重启与主机重连日志/
10_硬件测试结论.md
```

每个日志目录必须保留原始`tof_raw.csv`、`cycle_status.csv`、`events.csv`和`config_snapshot.json`。请注明测试日期、板卡编号、Node地址、四个Anchor物理编号、实际烧录ELF哈希和操作步骤。

## 十二、参考文件

- `A_采集协议修改说明.md`：协议、带宽及修改依据。
- `B_字段与状态定义.md`：mask和CSV语义。
- `C_台架测试结果.md`：当前仅软件验证的结果。
- `D_异常与回归测试表.csv`：逐项证据等级。
- `E_SiteB预注册实验协议.md`：正式实验约束。
- `F_采集准入判断.md`：当前阻塞条件。
- `复现命令.md`：Linux/Qt软件复现。
- `完整SHA256清单.csv`：交付文件哈希。

最重要的判断边界：Vitis构建成功只证明能够生成ELF；台架测试通过只证明采集链路具备正式实验条件；两者都不能证明Range Health v0.2性能已经通过独立验证。
