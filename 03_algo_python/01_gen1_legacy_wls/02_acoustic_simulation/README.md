# 波形级声场仿真代码

本目录对应：

- 实验输入：`experiments/acoustic_simulation/`
- 实验结果：`results/acoustic_simulation/`

## 文件分类

- `gcc_srp_room_sim.py`：当前波形级声场、GCC-PHAT、SRP-PHAT、ring9 和
  tracking5 主入口。
- `gcc_srp_room_sim_legacy.py`：历史实现，只用于旧结果解释和兼容对照。
- `run_env_matrix_awgn_ekffix_v2.sh`：RT60/SNR 环境矩阵。
- `run_speed_sweep*.sh`：tracking5 速度 sweep。
- `run_trajectory_sweep_ekffix_v2.sh`：tracking5 轨迹 sweep。

从仓库根目录查看主入口参数：

```bash
.venv/bin/python code/acoustic_simulation/gcc_srp_room_sim.py --help
```

该链路包含波形生成、相关峰、DOA 和声场级误差，不应与
`dynamic_cart_simulation/` 的轻量几何误差注入结果混为同一证据等级。
