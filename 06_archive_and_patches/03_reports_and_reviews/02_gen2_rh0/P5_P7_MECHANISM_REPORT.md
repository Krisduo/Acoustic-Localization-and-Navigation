# P5/P7 mechanism report

## P5 persistent BS2 bias

- BS2 first enters BAD at `2026-09-04 14:38:27.772` (evaluated frame 3). It is BAD on 120/122 available diagnostic rows.
- Median risks are R_Innov=1.000, R_MAD=0.000, R_Jump=0.000; median H=0.000. Innov is the persistent discriminator. MAD/Jump are transient because the biased level becomes locally stable.
- M3 isolates BS2 on 116 rows. On 4 rows it cannot remove every BAD link while keeping rank-2 three-Anchor geometry, so it records `safe_degraded_keep_bad_max_r`.
- M0 RMSE=1.995 m at 100.0% valid; M1=0.106 m at 95.9%; M2=2.018 m at 100%; M3=0.995 m at 100%.
- Fixed Gate is better on P5 because it hard-rejects the persistent large innovation. Soft Health is capped at 10×R and cannot remove a roughly 2.9 m bias. M3 usually isolates BS2, but three-Anchor nonlinear solutions and frames with multiple BAD links create rare large errors; its median is much better than its RMSE.

## P7 BS1 dropout and return

Missing/stale intervals below are log-observable candidate-frame intervals, not physical switch/event truth:

| Interval | First candidate time | Last missing/stale candidate time | Frames | Max observed age s |
|---:|---|---|---:|---:|
| 1 | 2026-09-04 14:49:25.774 | 2026-09-04 14:49:25.780 | 3 | 19.518 |
| 2 | 2026-09-04 14:50:19.791 | 2026-09-04 14:51:07.071 | 16 | 68.789 |
| 3 | 2026-09-04 14:51:15.758 | 2026-09-04 14:51:15.758 | 1 | 3.497 |
| 4 | 2026-09-04 14:51:21.762 | 2026-09-04 14:51:21.762 | 1 | 3.490 |
| 5 | 2026-09-04 14:52:19.793 | 2026-09-04 14:53:26.374 | 24 | 90.101 |
| 6 | 2026-09-04 14:53:26.378 | 2026-09-04 14:55:59.786 | 69 | 153.410 |

- BS1 is AVAILABLE on 94/208 evaluated P7 candidates, MISSING on 6, and STALE on 108. Missing/stale values are never copied into a new solve.
- The state log contains 7 transitions involving RECOVERY. Their timing is algorithm/log-observable only; true physical recovery delay cannot be computed without an independent event timestamp.
- M0/M2/M3 remain numerically valid on 100.0%/100.0%/100.0% of candidate frames because most incomplete candidates still carry three Anchors. M1 outputs on 51.0% after its fixed gate removes too many observations on other frames.

## Scientific boundary

All results are one-session development evidence with reconstructed host-order candidates and reconstructed ranges. Point/dropout labels were derived partly from TOF behavior, so they cannot support unbiased detection-latency claims. No online full-rate fusion or physical LOS probability is claimed.
