# 台架与模拟测试结果

## 证据等级

本次未连接Node、Gateway、Anchor或示波器，未烧录任何固件。因此所有故障注入结论均为`SOFTWARE_SIM_PASS`，硬件状态统一为`NOT_RUN`，不能写成`HARDWARE_PASS`。

## 实际执行结果

- Qt 6.4.2上位机完整构建：PASS。
- Qt合成运行模式`complete/incomplete/replay/e2/e2-exit/wave`：全部PASS。
- E2：20条人工事件、581条合成测量，单调时间、退出排空和事件序列检查PASS；计时阈值仅在测试中缩短，生产默认仍为120 s。
- USW3：半包、粘包、CRC错误后重同步、包序号缺口、延迟波形按测量ID配对、错误测量落盘、周期状态落盘：PASS。
- C状态机：正常四站、BS1单轮缺包、连续三轮掉线、恢复、错误slot、重复、乱序、未对齐、接近32位回卷：PASS。
- boot/reconnect：同一启动内再次同步不改变boot ID；重新初始化并使用新同步时间产生不同boot ID：PASS（软件）。
- 正式session保护门：对合成示例执行严格检查会因`site_id=UNKNOWN`返回`NOT_READY`，证明未知配置不会被误放行为正式数据。
- 修改Node文件使用现有BSP头在主机GCC下完成语法检查：PASS，只有原BSP宏重复和原工程未使用变量警告。
- Vitis ARM ELF构建：NOT_RUN，本机没有`arm-none-eabi-gcc`/Vitis工具链。
- 硬件连续采集、实际串口负载、Node重启、拔线恢复：NOT_RUN。

机器可读结果见`测试结果.json`，逐项结果见`D_异常与回归测试表.csv`。合成日志位于`evidence/SYNTHETIC_USW3示例/`，明确不能作为实验结果。

## 发现并修复的问题

1. 非法slot静默归为第一个Anchor：已修复并有严格映射单测。
2. 旧波形轮次用`measurement_id/4`推算：已改成真实调度`cycle_id`。
3. 主机旧`cycle_log`的cycle编号是接收行计数：新`tof_raw.csv/cycle_status.csv`使用设备周期，不再混用。
4. 原时隙头文件注释称100槽，实际宏为40槽：副本已修正文档，带宽和周期均按0.8 s计算。
5. 错误/重复测量过去缺乏独立落盘：USW3 Type 5和`range_valid=false`已补齐。

## 尚未完成的硬件测试

正式采集前必须用拟烧录ELF执行：

1. 连续10分钟四站采集，核对每周期mask与示波/串口事实。
2. 逐项断开BS1一轮、连续断开、恢复，确认没有旧值进入定位。
3. 注入错误slot和重复包，确认不会出现BS1有效Range。
4. Node冷启动至少20次，核对`(node_addr,boot_id)`无重复；人为回拨网关时钟验证碰撞保护策略。
5. 主机断线重连，确认日志session不清空、boot不变、packet gap可追踪。
6. 记录5分钟峰值队列计数；`priority_queue_drop_count`或`transport_packet_missing`非0即不准入。
7. 在`cycle_id=0xFFFFFFFE`测试镜像或注入器上验证回卷行为。

完成这些项目之前，准入只能是`CONDITIONAL`。
