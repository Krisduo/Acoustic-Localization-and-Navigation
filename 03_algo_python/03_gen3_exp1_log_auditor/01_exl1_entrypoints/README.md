# 03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints

G3 ACTIVE审计入口：从本目录运行 `python3 -B exp_capture.py --help`。`exp_capture.py` 仅转发到新根 `01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py`；唯一实现及其tests/test_exp_*.py原样保留，不抽离工程、不建立第二份解码实现。

## 标准事件入口

`events.py` 转发到Gen4唯一共享实现，支持 `check`、`write` 和显式 `convert-p03`，不依赖旧工作区或当前cwd。规范和模板见 `../../../04_data_and_schemas/01_schemas_and_protocols/README.md`。

```bash
python3 -B events.py --help
python3 -B events.py check /absolute/path/to/events.csv
python3 -B events.py convert-p03 \
  --input /absolute/path/to/p03_events.csv \
  --output /absolute/path/to/new_events.csv \
  --anchor-map /absolute/path/to/verified_anchor_addresses.json \
  --confirm-source MANUAL_BTN \
  --time-uncert-ms <实际确认不确定度毫秒>
```

`--anchor-map` 是显式核对过的JSON对象，例如 `{"BS1":"0x02","BS2":"0x04"}` 仅演示结构，不能当作真实站址配置。输出可命名为新采集目录内的 `events.csv`，已有文件一律不覆盖。历史旧文件可显式作为input，但不改其文件名或内容。

`write --help` 列出11个字段参数，用于创建一个明确确认的事件；多事件由共享 `write_events(path, rows)` API一次写入。转换按BLOCK_ON/OFF生成区间，空结束保持空值，不伪造关闭动作。`check`/转换仅检查结构与可验证的操作顺序，不证明时钟已同步、事件独立性或实验完整性。

标准PC时间表评价还需 `run_session --events ... --event-context ...`，上下文必须来自独立对齐证据；未知时不得用第一事件或设备时间替代PC原点。评价入口另兼容旧五列相对秒及明确别名，旧时间必须已与回放同基；这不放宽 `check` 的标准表头检查。两套Qt已原生导出标准事件区间，旧BLOCK_ON/OFF转换仍仅解释为OCCLUSION，不猜测其他物理故障类型。
