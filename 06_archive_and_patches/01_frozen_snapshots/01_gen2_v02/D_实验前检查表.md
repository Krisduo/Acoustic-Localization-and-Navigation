# Site B实验前检查表

## 代码与设备

- [ ] 使用`system_mobile_positioning/vitis/Node`构建产物；确认没有误刷`system_wave_capture`历史批量ASCII程序。
- [ ] 未匹配/重复声学时隙不会回退BS1；台架注入错误slot时错误计数增加且无伪Range。
- [ ] 冷启动两次得到不同`boot_id`；同一启动内断网重连保持相同`boot_id`。
- [ ] `cycle_id`在四站轮次边界递增；同一轮四站一致，掉一站仍能由周期状态定位缺失位。
- [ ] `measurement_id`在每次BRAM完成生成；延迟波形与Range按同一ID配对。
- [ ] `device_tick_us`单调；元数据明确它对应采样开始或BRAM完成。
- [ ] Range优先队列、波形限频和全部丢弃计数已做台架压力测试。
- [ ] Node、Base station、FPGA bitstream和上位机二进制SHA256已登记。

## Site B几何与配置

- [ ] 重新测量Site B四Anchor `(x,y,z)`，不复制Site A坐标。
- [ ] 记录Node声学中心高度、Anchor声学中心高度、坐标基准和测量不确定度。
- [ ] 核对`物理标签/SN/bs_addr/group_idx/acoustic_slot`一一对应，slot覆盖0–3且无重复。
- [ ] 记录声速来源、温度、更新周期和回退策略。
- [ ] 记录每通道延迟补偿；未知写`MISSING`，不填假0。
- [ ] 保存`config_snapshot.json`并在采集开始后禁止静默修改。

## 上位机与日志

- [ ] 新session目录不覆盖旧目录；CSV和JSON头部与预注册schema一致。
- [ ] `host_range_row_id`与`device_cycle_id`字段分离。
- [ ] Range同时保存`boot_id/cycle_id/measurement_id/bs_addr/group_idx/slot/device_tick/host_rx_mono/host_wall/tof`。
- [ ] 周期状态保存expected/received/fresh/timeout/error masks及全部丢弃计数。
- [ ] `events.csv`按键`1→0→2→0`正确；重复键、长按和直接切换不产生事件。
- [ ] 120秒到期只提醒一次，采集继续，不自动改变标签或算法状态。
- [ ] 正常退出排空；异常退出保留不完整session/事件和部分波形标记。

## 现场预演与验收

- [ ] 先运行无波形压力测试，确认连续TOF和cycle状态无丢失。
- [ ] 再启用默认低频波形，确认发送波形期间Range仍连续且延迟波形正确配对。
- [ ] 人工制造一次Anchor断电/恢复，核对新鲜度、timeout、丢包和重启boot ID；只检查日志，不调v0.2。
- [ ] 人工制造一个错误slot配置，确认被拒绝且不会归为BS1。
- [ ] 检查设备tick与主机时间均单调，并能通过墙钟与录像对齐。
- [ ] 现场只运行完整性检查；不查看定位性能，不修改v0.2参数或门槛。
- [ ] 采集结束后立即复制原始目录、计算SHA256、只读封存；分析使用副本。

## 揭盲前预注册

- [ ] 固定v0.2归档哈希、评价脚本和数据排除规则。
- [ ] 固定每场景最低输出覆盖率及`>0.1/0.5/1 m`全机会风险上限；当前数值状态为“待预注册”。
- [ ] 固定静态点、无遮挡/遮挡轮次、时长、重复次数和失败session处理。
- [ ] 明确查看Site B结果后任何规则修改都会把Site B降为开发集。

