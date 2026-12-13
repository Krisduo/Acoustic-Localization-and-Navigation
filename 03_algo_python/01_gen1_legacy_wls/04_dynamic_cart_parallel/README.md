# 动态小车轻量仿真代码

本目录对应：

- 实验输入：`experiments/dynamic_cart_simulation/`
- 实验结果：`results/dynamic_cart_simulation/`

## 文件分类

- `dynamic_cart_sim.py`：动态轨迹和多传感器误差注入主入口。
- `dynamic_cart_sensors.py`：声学、UWB、IMU 等量测模型。
- `dynamic_cart_estimators.py`：range-only LS、EKF 和门控逻辑。
- `dynamic_cart_utils.py`：距离几何、字段拼接等共享函数。
- `analyze_dynamic_cart_results.py`：批量结果汇总和图表分析。
- `run_dynamic_cart_*.sh`：批量、单因素和 acoustic-only sweep。

从仓库根目录查看参数：

```bash
.venv/bin/python code/dynamic_cart_simulation/dynamic_cart_sim.py --help
```

真实数据 replay 会复用本目录的 LS/EKF 实现，以保持算法和统计口径一致。该
依赖由 replay 脚本显式解析，不需要复制源码。
