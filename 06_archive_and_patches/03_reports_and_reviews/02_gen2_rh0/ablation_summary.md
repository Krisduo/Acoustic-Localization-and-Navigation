# Four-method ablation summary

## Status and evidence boundary

These are **development results**, not frozen paper results. P1–P4 set offsets, R_base and Q90/Q99.5 thresholds. P5–P9 are a development holdout, but not a blind test because the historical session and anomalies were inspected previously. Ranges are reconstructed from host sound-speed reports; tag height and channel delay are unverified. Three-Anchor incomplete candidates have ambiguous legacy cycle boundaries.

## Per-point method-valid results

| Point | Method | Frames | Valid % | RMSE m | P95 m | P99 m | Complete % |
|---|---|---:|---:|---:|---:|---:|---:|
| P1 | M0_Raw | 116 | 100.0 | 0.053 | 0.057 | 0.239 | 96.6 |
| P1 | M1_Fixed_Gate | 116 | 100.0 | 0.066 | 0.064 | 0.239 | 96.6 |
| P1 | M2_Health_Soft | 116 | 100.0 | 0.066 | 0.057 | 0.238 | 96.6 |
| P1 | M3_Health_Full | 116 | 100.0 | 0.071 | 0.063 | 0.239 | 96.6 |
| P2 | M0_Raw | 121 | 100.0 | 0.075 | 0.089 | 0.099 | 95.9 |
| P2 | M1_Fixed_Gate | 121 | 100.0 | 0.093 | 0.149 | 0.165 | 95.9 |
| P2 | M2_Health_Soft | 121 | 100.0 | 0.026 | 0.039 | 0.043 | 95.9 |
| P2 | M3_Health_Full | 121 | 100.0 | 0.061 | 0.149 | 0.260 | 95.9 |
| P3 | M0_Raw | 124 | 100.0 | 0.016 | 0.022 | 0.024 | 100.0 |
| P3 | M1_Fixed_Gate | 124 | 100.0 | 0.016 | 0.022 | 0.024 | 100.0 |
| P3 | M2_Health_Soft | 124 | 100.0 | 0.016 | 0.022 | 0.023 | 100.0 |
| P3 | M3_Health_Full | 124 | 100.0 | 0.016 | 0.022 | 0.026 | 100.0 |
| P4 | M0_Raw | 132 | 100.0 | 0.097 | 0.020 | 0.043 | 97.0 |
| P4 | M1_Fixed_Gate | 132 | 100.0 | 0.097 | 0.020 | 0.043 | 97.0 |
| P4 | M2_Health_Soft | 132 | 100.0 | 0.097 | 0.020 | 0.040 | 97.0 |
| P4 | M3_Health_Full | 132 | 100.0 | 0.097 | 0.021 | 0.044 | 97.0 |
| P5 | M0_Raw | 122 | 100.0 | 1.995 | 1.820 | 6.107 | 97.5 |
| P5 | M1_Fixed_Gate | 122 | 95.9 | 0.106 | 0.070 | 0.509 | 97.5 |
| P5 | M2_Health_Soft | 122 | 100.0 | 2.018 | 2.764 | 6.192 | 97.5 |
| P5 | M3_Health_Full | 122 | 100.0 | 0.995 | 0.584 | 6.088 | 97.5 |
| P6 | M0_Raw | 106 | 100.0 | 0.089 | 0.107 | 0.126 | 67.0 |
| P6 | M1_Fixed_Gate | 106 | 97.2 | 0.088 | 0.095 | 0.098 | 67.0 |
| P6 | M2_Health_Soft | 106 | 100.0 | 0.088 | 0.095 | 0.098 | 67.0 |
| P6 | M3_Health_Full | 106 | 100.0 | 0.088 | 0.098 | 0.100 | 67.0 |
| P7 | M0_Raw | 208 | 100.0 | 0.209 | 0.293 | 0.311 | 45.2 |
| P7 | M1_Fixed_Gate | 208 | 51.0 | 0.113 | 0.125 | 0.128 | 45.2 |
| P7 | M2_Health_Soft | 208 | 100.0 | 0.129 | 0.153 | 0.158 | 45.2 |
| P7 | M3_Health_Full | 208 | 100.0 | 0.128 | 0.153 | 0.158 | 45.2 |
| P8 | M0_Raw | 114 | 100.0 | 0.228 | 0.364 | 0.368 | 94.7 |
| P8 | M1_Fixed_Gate | 114 | 4.4 | 0.330 | 0.364 | 0.364 | 94.7 |
| P8 | M2_Health_Soft | 114 | 100.0 | 0.174 | 0.316 | 0.321 | 94.7 |
| P8 | M3_Health_Full | 114 | 100.0 | 0.046 | 0.031 | 0.131 | 94.7 |
| P9 | M0_Raw | 118 | 100.0 | 0.218 | 0.056 | 0.062 | 97.5 |
| P9 | M1_Fixed_Gate | 118 | 100.0 | 0.217 | 0.036 | 0.059 | 97.5 |
| P9 | M2_Health_Soft | 118 | 100.0 | 0.063 | 0.029 | 0.049 | 97.5 |
| P9 | M3_Health_Full | 118 | 100.0 | 0.217 | 0.036 | 0.050 | 97.5 |

## Mechanism findings

- P5 BS2: 122 available evaluated observations; the candidate state machine reports BAD on 120 diagnostic rows. The innovation term remains the main protection against the stable bias; MAD/Jump can decline after the biased level stabilizes.
- P7 BS1: 108 evaluated candidate frames are marked STALE after the host-observed freshness limit. Missing/stale values are never copied into a new frame. Exact physical isolation/recovery delay remains unavailable because the phase labels were derived from TOF gaps rather than an independent event log.
- M3 only removes a BAD Anchor when the remaining geometry has Jacobian rank 2 and condition within the configured bound; otherwise it keeps the observation at maximum development variance and records `safe_degraded_keep_bad_max_r`.

## Calibration thresholds

| Anchor | offset m | sigma m | Innov Q90/Q99.5 m | MAD Q90/Q99.5 | Jump Q90/Q99.5 m |
|---|---:|---:|---:|---:|---:|
| BS1 | -0.0296 | 0.0150 | 0.0469/0.0593 | 0.580/3.200 | 0.0087/0.0157 |
| BS2 | 0.0380 | 0.0264 | 0.0509/0.0647 | 0.265/5.767 | 0.0087/0.0156 |
| BS3 | 0.0494 | 0.0100 | 0.0205/0.0298 | 0.661/15.261 | 0.0066/0.0142 |
| BS4 | 0.0004 | 0.0544 | 0.2566/0.3075 | 0.166/3.936 | 0.0091/0.2142 |

## Interpretation limits

Frame counts are correlated samples from one session, not independent experimental replications. Method-valid metrics must be read together with valid rate; `common_valid` rows in `ablation_per_point.csv` provide paired comparisons on frames where all four methods output. No claim of LOS probability, online device-cycle truth, or real physical recovery latency is made.
