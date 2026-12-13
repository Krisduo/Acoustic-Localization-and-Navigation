# Health Soft failure diagnosis

## Decision

**Health Soft identifies the persistent P5 BS2 anomaly and its R is genuinely used, but the maximum 10× variance inflation is insufficient.** This is not an R-plumbing failure.

## Evidence

- Independent M2 replay reproduced every logged M2 solution with maximum position delta `0.000e+00` m. `RangeHealthV0.observe` creates `R_eff` at `range_health_v0.py:116-141`; `run_ablation.py:313-315` passes it to the solver; `replay_core.py:88-96` uses `1/R` in the normal equations. The current replay is weighted nonlinear least squares, not an EKF.
- Across all actual M2 Anchor observations, R-multiplier P50/P90/P95/max = 1.000/10.000/10.000/10.000. For P5, the corresponding values are 10.000/10.000/10.000/10.000.
- P5 BS2 Health median/max = 0.000/1.000; its multiplier is 10× on 119/122 observations. It is not receiving falsely high Health.
- The decisive failure is loss of *relative* discrimination: BS1/BS2/BS3/BS4 reach 10× on 117/119, 119/122, 115/122, and 119/122 observations. Once the biased M2 position makes healthy-Anchor Innovations large, nearly all variances share the same 10× scale. A common scale largely cancels in weighted least squares, so Soft approaches Raw despite nonconstant Health code executing correctly.
- BS2 base variance is about 3.10× BS1 and 6.95× BS3, but only 0.235× BS4. Even at 10× its variance is only about 2.35× BS4 base variance, so a ~2.9 m stable bias retains material leverage. Other Anchors can also be inflated after the predicted state moves, reducing the intended relative suppression.
- Innovation is predictor-dependent (`range_health_v0.py:103-119`). Once a biased update moves the prior position, the residual of the bad Anchor can shrink and healthy Anchors' residuals can grow. The P5 frame-27 BS1/BS4 behavior in `P5_top20_failure_trace.csv` demonstrates this feedback.

## Fixed-state, post-hoc sensitivity

This table fixes each frame's original M2 prediction and all non-BS2 M2 variances, then changes only BS2's multiplier. It is mechanism analysis, not a formal method and not eligible for the four-method ablation.

| BS2 scenario | Valid | RMSE m | Median m | P95 m | Max m |
|---|---:|---:|---:|---:|---:|
| 1.0 | 122/122 | 2.722 | 2.826 | 2.840 | 3.608 |
| 10.0 | 122/122 | 1.997 | 1.808 | 1.820 | 7.024 |
| 100.0 | 122/122 | 1.194 | 0.717 | 0.736 | 7.704 |
| 1000.0 | 122/122 | 0.992 | 0.164 | 0.184 | 7.775 |
| ORACLE_EXCLUDE_BS2 | 119/122 | 0.994 | 0.052 | 0.078 | 7.783 |

The Oracle exclusion still has only 119/122 valid frames and retains the independent BS1 spike, so it cannot be presented as a deployable result or as proof that removing BS2 alone solves P5.

## Logging limitation

The parent `health_diagnostics.csv` records M3 Health observations, not M2's separately evolved Health state. `HEALTH_SOFT_R_AUDIT.csv` is the independent, decision-equivalent M2 diagnostic produced in this folder; the exact solution match above validates it. This is a diagnostic observability gap, not an algorithm result change.
