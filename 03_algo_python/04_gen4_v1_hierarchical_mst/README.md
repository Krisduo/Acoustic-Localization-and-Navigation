# G4 v1_hierarchical MST主线

从本目录运行，包名 `v1_hierarchical` 保持不变：

```bash
python3 -B -m v1_hierarchical.run_session --help
python3 -B -m v1_hierarchical.run_session --log_dir /absolute/path/to/new_session
python3 -B -m pytest -q -p no:cacheprovider v1_hierarchical/tests
```

`run_session` 优先重新解码raw.bin，不以相邻CSV或旧statistics代替解码；CSV-only显式标记未验证。GT与events参数只进入最终评价，不进入定位或Health算法。

## 新根相对资源

`v1_hierarchical/workspace_paths.py` 由包位置推导新工作区根，不依赖当前cwd或旧根：

- 历史输入：`04_data_and_schemas/03_raw_sessions_historical/02_reconstructed_1505_candidates/`。
- 正式旧证据/新回放输出容器：`05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results/`；新session自动选唯一UTC目录，拒绝非空目标。历史默认 `historical_watchdog_check` 已存在，重跑 `replay` 应传新的 `--output`。
- 诊断：`05_results_and_figures/02_gen4_mst_ablation_outputs/02_failure_diagnostics/`，只允许其真实子目录，不覆盖已有结果；使用 `python3 -B -m v1_hierarchical.diagnose_failure --output <新的诊断子目录>`。
- 旧源码基线：`06_archive_and_patches/01_frozen_snapshots/03_gen4_pre_watchdog/`。诊断仍核对旧engine/adapters源码与旧metadata中的原SHA，不用新源码冒充旧证据。
- EXL1解码器：`01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py`。
- 合成Stage A输入：`04_data_and_schemas/05_synthetic_fixtures/01_gen4_stage_a/`。

冻结 `v1_hierarchical/config.yaml` 未改，SHA256为 `017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe`；solver/engine/health/watchdog数学与阈值均未调整。

旧保护清单及其绝对键保持原字节。新路径解析仅用根迁移清单找到新副本/迁移前保全原件，对原摘要逐项复核，缺失清单或未映射路径即失败，绝不回退旧工作区。根清单记录活动文件的新摘要与原件摘要，二者不混淆。

迁移阶段的176项原测试及路径适配记录属于历史基线，以根第二阶段完成报告为准。后续事件接口新增测试不回写该报告或根迁移哈希快照；活动文件存在预期的新差异，不等于迁移时证据失效。

## 标准 events.csv

字段定义、原样示例与上下文模板见 `../../04_data_and_schemas/01_schemas_and_protocols/README.md`。标准输入为11列、PC Unix整数微秒、一基基站索引，支持OCCLUSION/STOP_TX/POWER_OFF/COMM_DROP/NODE_REBOOT及历史BIAS/DROPOUT。评价入口兼容旧五列相对秒及明确别名；严格 `check` 仍只接受标准表头。旧相对秒须已与回放同基，未知地址/误差不会被伪造。

```bash
python3 -B -m v1_hierarchical.event_csv --help
python3 -B -m v1_hierarchical.event_csv check /absolute/path/to/events.csv
python3 -B -m v1_hierarchical.run_session --log_dir /absolute/path/to/capture \
  --events /absolute/path/to/events.csv \
  --event-context /absolute/path/to/event_context.json \
  --output /absolute/path/to/new_result
```

`--event-context` 显式声明session/round、PC与设备原点、boot、地址及对齐不确定度；缺少时拒绝计算事件延迟，不猜测时钟。单轮用一个对象，多轮用对象数组，必须列全观测轮次，包括没有事件的轮次。`replay` 同样支持此参数。定位/Health重放完成后，只有评价器读取事件和上下文，算法输入hash不包含这些标签。

两套Qt的E2按钮现原生维护11列 `events.csv`，保留原 `p03_events.csv`；显式 `events_config.json` 提供地址与确认误差。旧BLOCK操作点仍可用 `event_csv convert-p03` 配对为OCCLUSION；完整用法见Gen3的 `01_exl1_entrypoints/README.md`。Python严格标准API为 `read_events` / `write_events`，兼容评价API为 `load_evaluation_events`；标准写入拒绝覆盖。

`event_metrics.csv` 自动采用按站合并的事件边界排除窗口，半宽为事件误差加时钟对齐误差；`event_sensitivity.csv` 输出nominal与boundary_excluded对照。旧输入误差未知时只保留名义结果，敏感性为不可用。`event_round_metrics.csv` 按轮次及事件类型汇总；context可增加成对 `round_start_ts_pc_us` / `round_end_ts_pc_us`，从真实观测轮界切完整调度。多轮缺界不猜造正常暴露分母。所有排除仅发生在评价，算法输入输出及冻结参数不变。

`tests.run_synthetic_benchmark` 新输出标准11列与明确标记模拟的上下文；旧合成数据不重生成、不批量转换。本次仅软件接口与回归验证，不构成硬件或真实时钟校准通过。
