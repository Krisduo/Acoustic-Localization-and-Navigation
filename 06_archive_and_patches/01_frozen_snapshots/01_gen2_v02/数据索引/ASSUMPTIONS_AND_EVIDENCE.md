# Assumptions and evidence register

| Item | Current treatment | Evidence status | Consequence |
|---|---|---|---|
| Measurement source | E01 original cumulative TOF `_010.csv`; derived `_071.csv` supplies labels only after source-column equality check | Source/data verified | Raw TOF is preserved and every row is traceable |
| Cycle identity | Host-order reconstructed candidates; device observed ID intentionally blank | Device ID missing | Complete frames are not device-atomic truth |
| Incomplete candidates | Strictly increasing host-order fragments with ≥3 Anchors may enter development replay and are flagged ambiguous | Development assumption | P7 availability can be studied, but final paper metrics need device IDs |
| Time limits | 0.75 s inter-Anchor and 1.80 s complete-span from P1–P4 timing maxima plus margin | Development, not RMSE-tuned | Current-source 0.8 s cycle was not imposed on conflicting historical data |
| Range conversion | Latest host sound-speed report at/before host TOF time × TOF | Reconstructed, not device logged | Device activation latency and device sample time remain unknown |
| Tag height | `Z_TAG=0` to match audited source | Source-backed compile value; physical height unverified | Absolute paper accuracy cannot be frozen |
| Anchor offsets / R_base | P1–P4 clean strict-complete candidates | Development calibration | P1–P4 are in-sample; P5–P9 are not blind |
| Feature thresholds | Per-Anchor Q90/Q99.5 from P1–P4, excluding five-frame warm-up | Computed development values | Thresholds are reproducible but not independently validated |
| Risk mapping | Linear, clipped 0 at Q90 and 1 at Q99.5 | Explicit candidate design | Not a calibrated LOS probability |
| MAD window | 15 observations; minimum history 5 | Engineering candidate | Stable bias can become locally normal to MAD |
| Fixed Gate | Innovation ≤ calibration Q99.5; first five frames bootstrap without gate | Engineering candidate | P8 output collapses, showing spatial/generalization failure |
| BAD/Recovery | Thresholds and counts centralized in YAML | Engineering candidate with unit tests | Must not be called frozen |
| Isolation safety | Remove BAD Anchor only if remaining geometry has rank 2 and condition ≤100; otherwise retain at 10×R | Explicit safety policy | Numerical output may remain valid while accuracy degrades |
| Point boundaries | Archive labels use known order and TOF transitions | Not independent truth | Suitable for static development scoring, not unbiased event delay |
| P7 dropout truth | Missing/stale inferred from host log gaps | Log-observable only | Physical dropout/recovery delay is not computable |
| Statistical independence | One historical session with correlated frames | No independent repeats | Frame count is not experimental replication count |

No future sample, future label or point truth is used to compute a current frame's Health. Point truth is used only for P1–P4 offline calibration and for reported error scoring. Each static point is replayed as a separate run with the same fixed center initialization; this is not a continuous-motion performance claim.
