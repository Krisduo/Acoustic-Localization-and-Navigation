# dynamic_cart 正式单因素消融实验

> Status: multimodal preliminary results.
>
> 该批结果生成于 `dynamic_cart` 默认仍包含 UWB / IMU / fusion 对比的阶段，保留用于历史对照和 optional multimodal extension 参考；当前 acoustic-only 主线不再把该批作为主结果。

输出目录：`runs_current/dynamic_cart_factor_sweeps/20260704_161433`

## 实验设置

- 每个 case：20 s，10 Hz。
- 方法：range-only LS、acoustic EKF、UWB EKF、fusion EKF。
- 本批为轻量级动态误差注入仿真，不是完整声场仿真。

## PASS / WARN / FAIL

| 问题 | 状态 | 证据 |
|---|---|---|
| clean baseline 是否接近 0 | PASS | fusion_ekf mean=2.32087e-05 m |
| speed sweep 是否随速度增加误差上升 | PASS | line: 0.1->0.00424, 0.3->0.004305, 0.5->0.005056, 1->0.007265; rectangle: 0.1->0.004158, 0.3->0.004308, 0.5->0.004981, 1->0.007738; s_curve: 0.1->0.007546, 0.3->0.02089, 0.5->0.03675, 1->0.06976 |
| polling sweep 是否 sync < 20ms < 50ms < 100ms | WARN | line: sync->5.272e-05, 20ms->0.03232, 50ms->0.08944, 100ms->0.1399; rectangle: sync->0.0001298, 20ms->0.02985, 50ms->0.1186, 100ms->0.1002 |
| delay sweep 是否符合 error ≈ speed × delay | PASS | 0s: mean=2.281e-16, expected=0; 0.05s: mean=0.04945, expected=0.05; 0.1s: mean=0.09831, expected=0.1; 0.2s: mean=0.1945, expected=0.2 |
| NLOS sweep 中 acoustic EKF 是否还会发散 | PASS | acoustic_ekf max mean=0.136152 m |
| NLOS sweep 中 fusion EKF 是否优于 UWB-only 或不被 acoustic 污染 | PASS | p=0: fusion=0.003188, uwb=0.04551; p=0.05: fusion=0.003633, uwb=0.04674; p=0.1: fusion=0.009845, uwb=0.04661; p=0.2: fusion=0.01184, uwb=0.04975 |
| dropout sweep 中 valid frame rate 是否下降 | PASS | p=0: valid=1, p=0.02: valid=0.995, p=0.05: valid=0.995, p=0.1: valid=0.9552, p=0.2: valid=0.8507 |
| combined bad case 下哪种方法最稳 | PASS | fusion_ekf mean=0.0248202 m, p95=0.0363995 m |

## mean error 最小的若干结果

| group | case | method | mean_error_m | p95_error_m | valid_frame_rate |
|---|---|---|---:|---:|---:|
| delay_sweep | line_delay0_v1p0 | ls | 2.2812e-16 | 8.88178e-16 | 1 |
| polling_sweep | line_sync_v1p0 | ls | 2.2812e-16 | 8.88178e-16 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | ls | 2.94324e-16 | 8.88178e-16 | 1 |
| polling_sweep | rectangle_sync_v1p0 | ls | 3.86257e-16 | 9.15513e-16 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | fusion_ekf | 2.32087e-05 | 7.88835e-05 | 1 |
| polling_sweep | line_sync_v1p0 | fusion_ekf | 5.27215e-05 | 0.000250331 | 1 |
| delay_sweep | line_delay0_v1p0 | fusion_ekf | 5.27215e-05 | 0.000250331 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | acoustic_ekf | 6.37687e-05 | 0.000217623 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | uwb_ekf | 6.37687e-05 | 0.000217623 | 1 |
| polling_sweep | rectangle_sync_v1p0 | fusion_ekf | 0.000129753 | 0.000456668 | 1 |
| polling_sweep | line_sync_v1p0 | uwb_ekf | 0.000153506 | 0.000863321 | 1 |
| polling_sweep | line_sync_v1p0 | acoustic_ekf | 0.000153506 | 0.000863321 | 1 |
| delay_sweep | line_delay0_v1p0 | uwb_ekf | 0.000153506 | 0.000863321 | 1 |
| delay_sweep | line_delay0_v1p0 | acoustic_ekf | 0.000153506 | 0.000863321 | 1 |
| polling_sweep | rectangle_sync_v1p0 | acoustic_ekf | 0.000361731 | 0.00126564 | 1 |
| polling_sweep | rectangle_sync_v1p0 | uwb_ekf | 0.000361731 | 0.00126564 | 1 |
| nlos_only_sweep | rectangle_nlos0_v0p5 | fusion_ekf | 0.00318822 | 0.00745329 | 1 |
| nlos_only_sweep | rectangle_nlos0p05_v0p5 | fusion_ekf | 0.00363346 | 0.00626443 | 1 |
| nlos_only_sweep | rectangle_nlos0_v0p5 | acoustic_ekf | 0.00397858 | 0.00807664 | 1 |
| speed_sweep | rectangle_v0p1 | fusion_ekf | 0.00415792 | 0.00855966 | 1 |

## 边界说明

- 不能用该结果宣称真实声学模组精度。
- NLOS/dropout/polling/delay 均为轻量统计误差模型，主要用于设计全站仪实测实验。
- 如果某组出现 WARN，应优先检查 gating、异步测距模型、随机种子敏感性和更长时长复现实验。
