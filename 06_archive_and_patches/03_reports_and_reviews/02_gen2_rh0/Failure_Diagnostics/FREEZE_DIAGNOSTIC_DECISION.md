# Freeze diagnostic decision

## Status table

| Item | Status | Technical judgment |
|---|---|---|
| P5 failure source | PASS | Six >1 m frames explain 99%+ of P5 M3 squared error; the trigger chain is identified. |
| Innov detection | PASS | Persistent BS2 bias is detected; P5 BS2 Health is effectively zero. |
| Dynamic R participation | PASS | Independent M2 replay matches logged positions and verifies R enters WLS weights. |
| BAD isolation | FAIL | Predictor contamination causes currently near-truth BS1 to be isolated on frame 27 while persistent BAD BS2 is retained; BS4 also reaches BAD after contamination. |
| Geometry safety | PASS | Used sets retain rank 2 and condition <100, but this only proves numerical solvability, not that three ranges include three trustworthy Anchors. |
| P7 stale | PASS | No missing/stale BS1 range is used; no old-value or prediction-only output is emitted. |
| Recovery | UNVERIFIED | Code matches its implemented counters, but returned BS1 is admitted immediately at 10×R and short missing gaps do not reset good-count streaks; intended physical semantics are undocumented. |
| Parameter freeze | FAIL | Catastrophic two-frame leakage, feedback mis-isolation, bad-link retention with only two healthy Anchors, and missing independent recovery truth remain. |

## Bug versus design limitation

No arithmetic or R-plumbing code bug was proved. The replay is internally consistent with its source. The failures are structural/semantic limitations: causal Innovation depends on a contaminated prior; BAD requires persistence; RECOVERY is admitted rather than quarantined; and rank-only geometry safety cannot make two healthy plus one BAD range scientifically trustworthy.

## Minimum corrections before another freeze review

1. Define and test current-measurement versus state-history priority when multiple BAD Anchors compete for isolation. Regression: replay P5 frames 24–28 and assert that a returned near-truth measurement is not selected solely because the prior was corrupted.
2. Define Recovery admission semantics. Regression: stale→return sequence must assert whether the first returned range is excluded or admitted at a documented weight, and whether MISSING resets consecutive-good counters.
3. Add M2-specific diagnostic logging for the exact R used by the solver. Regression: logged R must reconstruct every M2 position within numerical tolerance.
4. Define behavior when only two trusted Anchors remain. Regression: one BAD plus two healthy Anchors must not be labeled equivalent to a fully trustworthy rank-2 solution; output/hold/prediction policy must be explicit.
5. Preserve a recovery-reset event even for `RECOVERY→RECOVERY`. Regression: a second stale episode while already RECOVERY must emit a visible reset marker.

Items 1–5 require design approval before implementation because they can change availability and algorithm behavior. New-site evidence is still required for device-cycle truth, physical dropout/recovery timing, channel/height calibration and an untouched blind validation session.

## Freeze decision

`NOT_READY`
