# v0.2归档复现环境与命令

## 已验证环境

- OS：Linux 7.0.0-38-generic x86_64，glibc 2.39
- Python：3.12.3
- NumPy：1.26.4
- SciPy：1.11.4
- Matplotlib：3.6.3
- PyYAML：6.0.1
- 依赖锁定文件：`快照/requirements.txt`

## 完整命令

在项目根目录执行归档诊断生成器：

```bash
cd /home/xyhi/jrj/system
MPLCONFIGDIR=/tmp/matplotlib-v02 python3 PaperB_RH0_Development/V02_Archive_Freeze/archive_freeze.py
```

在冻结快照中执行静态编译与三组测试：

```bash
cd /home/xyhi/jrj/system/PaperB_RH0_Development/V02_Archive_Freeze/快照
python3 -m py_compile frame_builder.py health_state_machine.py range_health_v0.py replay_core.py run_ablation.py v0_1/health_state_machine_v0_1.py v0_1/range_health_v0_1.py v0_1/run_v0_1.py v0_2/health_state_machine_v0_2.py v0_2/range_health_v0_2.py v0_2/run_v0_2.py
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s v0_1/tests -v
python3 -m unittest discover -s v0_2/tests -v
```

重放到独立临时目录，不覆盖快照或原结果：

```bash
mkdir -p /tmp/v02_archive_replay_check
cd /home/xyhi/jrj/system/PaperB_RH0_Development/V02_Archive_Freeze/快照
python3 v0_2/run_v0_2.py --parent . --output /tmp/v02_archive_replay_check
sha256sum /tmp/v02_archive_replay_check/E_六方法逐帧结果.csv v0_2/E_六方法逐帧结果.csv
sha256sum /tmp/v02_archive_replay_check/E_六方法逐点消融.csv v0_2/E_六方法逐点消融.csv
sha256sum /tmp/v02_archive_replay_check/M5_逐站诊断.csv v0_2/M5_逐站诊断.csv
sha256sum /tmp/v02_archive_replay_check/复现一致性.json v0_2/复现一致性.json
```

校验归档文件：

```bash
cd /home/xyhi/jrj/system/PaperB_RH0_Development/V02_Archive_Freeze
sha256sum -c SHA256校验清单.txt
```

说明：复现命令写入`/tmp`，不修改原始CSV、`v0_2/`或归档快照。

