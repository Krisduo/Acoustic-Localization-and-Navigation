# dynamic_cart acoustic-only 正式单因素消融实验

输出目录：`runs_current/dynamic_cart_acoustic_factor_sweeps/20260704_163114`

## 实验设置

- 每个 case：20 s，10 Hz。
- 默认 acoustic-only：只输出 range-only LS 和 acoustic EKF。
- UWB/IMU/fusion 未启用，不属于本批主结果。

## PASS / WARN / FAIL

| 问题 | 状态 | 证据 |
|---|---|---|
| clean baseline 是否接近 0 | PASS | acoustic_ekf mean=6.37687e-05 m |
| speed sweep 是否随速度增加误差上升 | PASS | line: 0.1->0.006243, 0.3->0.006968, 0.5->0.008384, 1->0.01532; rectangle: 0.1->0.006166, 0.3->0.006295, 0.5->0.007414, 1->0.0136; s_curve: 0.1->0.006455, 0.3->0.007994, 0.5->0.01456, 1->0.05048 |
| polling sweep 是否 sync < 20ms < 50ms < 100ms | PASS | line: sync->0.0001535, 20ms->0.03236, 50ms->0.07574, 100ms->0.1489; rectangle: sync->0.0003617, 20ms->0.02987, 50ms->0.07126, 100ms->0.1457 |
| delay sweep 是否符合 error ≈ speed × delay | PASS | 0s: mean=2.281e-16, expected=0; 0.05s: mean=0.04945, expected=0.05; 0.1s: mean=0.09831, expected=0.1; 0.2s: mean=0.1945, expected=0.2 |
| NLOS sweep 中 acoustic EKF 是否还会发散 | PASS | acoustic_ekf max mean=0.133087 m |
| dropout sweep 中 valid frame rate 是否下降 | PASS | p=0: valid=1, p=0.02: valid=1, p=0.05: valid=0.9751, p=0.1: valid=0.9652, p=0.2: valid=0.8607 |
| combined bad case 下哪种 acoustic-only 方法最稳 | PASS | acoustic_ekf mean=0.0752229 m, p95=0.480779 m |

## mean error 最小的若干结果

| group | case | method | mean_error_m | p95_error_m | valid_frame_rate |
|---|---|---|---:|---:|---:|
| delay_sweep | line_delay0_v1p0 | ls | 2.2812e-16 | 8.88178e-16 | 1 |
| polling_sweep | line_sync_v1p0 | ls | 2.2812e-16 | 8.88178e-16 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | ls | 2.94324e-16 | 8.88178e-16 | 1 |
| polling_sweep | rectangle_sync_v1p0 | ls | 3.86257e-16 | 9.15513e-16 | 1 |
| clean_baseline | rectangle_v0p5_sync_clean | acoustic_ekf | 6.37687e-05 | 0.000217623 | 1 |
| polling_sweep | line_sync_v1p0 | acoustic_ekf | 0.000153506 | 0.000863321 | 1 |
| delay_sweep | line_delay0_v1p0 | acoustic_ekf | 0.000153506 | 0.000863321 | 1 |
| polling_sweep | rectangle_sync_v1p0 | acoustic_ekf | 0.000361731 | 0.00126564 | 1 |
| nlos_only_sweep | rectangle_nlos0_v0p5 | acoustic_ekf | 0.0040293 | 0.00779553 | 1 |
| nlos_only_sweep | rectangle_nlos0_v0p5 | ls | 0.00483908 | 0.00959441 | 1 |
| speed_sweep | rectangle_v0p1 | acoustic_ekf | 0.00616585 | 0.0121817 | 1 |
| speed_sweep | line_v0p1 | acoustic_ekf | 0.00624263 | 0.0116632 | 1 |
| speed_sweep | rectangle_v0p3 | acoustic_ekf | 0.0062948 | 0.0122057 | 1 |
| speed_sweep | s_curve_v0p1 | acoustic_ekf | 0.00645488 | 0.0121335 | 1 |
| speed_sweep | line_v0p3 | acoustic_ekf | 0.00696764 | 0.01226 | 1 |
| dropout_only_sweep | rectangle_dropout0_v0p5 | acoustic_ekf | 0.00741419 | 0.0144139 | 1 |
| speed_sweep | rectangle_v0p5 | acoustic_ekf | 0.00741419 | 0.0144139 | 1 |
| nominal_realistic | rectangle_v0p5_sync_nominal | acoustic_ekf | 0.00741419 | 0.0144139 | 1 |
| dropout_only_sweep | rectangle_dropout0p05_v0p5 | acoustic_ekf | 0.00742091 | 0.0175868 | 1 |
| speed_sweep | s_curve_v0p3 | acoustic_ekf | 0.00799381 | 0.0162796 | 1 |

## 边界说明

- 本批是 acoustic-only 动态误差注入仿真，不是完整声场仿真。
- 不能用该结果宣称真实声学模组精度。
- 主要用于全站仪实测前的实验设计和风险定位。
