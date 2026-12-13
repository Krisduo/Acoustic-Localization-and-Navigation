# P5 Health Full failure root cause

## Verified trigger chain

The failure is concentrated, not a broad geometric collapse. The two worst frames account for 94.8% of P5 M3 squared error; the six frames above 1 m account for 99.4%. Removing those six only as a diagnostic calculation (not an evaluation exclusion) leaves RMSE 0.082 m.

1. Frames 25–26 (`RC000635`–`RC000636`) contain a new BS1 range error of about +6.39/+6.72 m while BS2 is already BAD. BS1 remains `RECOVERY` for the first two low-Health observations because BAD requires three consecutive observations (`health_state_machine.py:88-100`). Recovery observations are still admitted at 10×R (`run_ablation.py:324-328`). BS2 is isolated, leaving the corrupted BS1 with BS3/BS4; M3 errors become 7.347/7.778 m.
2. On frame 27 BS1's measured range has returned near truth, but the previous corrupted position makes its Innovation 6.56 m. BS1 becomes BAD and is isolated before BS2 because BAD removal is ordered by low Health then larger Innovation (`run_ablation.py:320-340`). BS2 remains as `safe_degraded_keep_bad_max_r`; error is 1.353 m.
3. Frames 76, 94 and 104 have no BS1 observation. Removing BAD BS2 would leave only BS3/BS4, so the rank/anchor-count guard retains BS2 at 10×R. Errors are 1.145/1.083/1.088 m.

## Classification

| Component | Finding | Evidence status |
|---|---|---|
| Data | BS2 is persistently high; BS1 has a separate two-frame ~6.5 m spike at frames 25–26. | VERIFIED_FROM_CSV |
| Framing | All three contiguous catastrophic frames 25–27 are strict complete `0→1→2→3`; the later three >1 m frames are incomplete three-Anchor candidates. | VERIFIED_FROM_CSV |
| Feature design | Innov detects BS2, but prediction contamination gives a healthy-returned BS1 and near-truth BS4 low Health after the bad update. | VERIFIED_REPLAY_MECHANISM |
| State machine | Three-observation BAD persistence and RECOVERY admission explain the two-frame leakage. This matches the implemented state machine; it is not an implementation mismatch. | VERIFIED_CODE_BEHAVIOR |
| Solver / geometry | All six >1 m outputs have rank 2 and condition 1.32–2.18. Rank is numerically adequate, but it cannot detect that one of only three ranges is corrupt. | VERIFIED_FROM_CSV |
| Parameter | The 10× cap leaves a BAD Anchor influential when it cannot be removed. | VERIFIED_REPLAY_MECHANISM |

Healthy-Anchor impact is real: BS1 is isolated on frame 27 after its current range has returned near truth because Innovation is computed against the corrupted prior position. BS4 also reaches BAD on frame 28 despite a near-zero truth-relative range bias, but the safety guard keeps it rather than isolating it. This is feedback/state hysteresis, not proof that the state-machine code violates its configured thresholds.

## Source locations

- Risk and R multiplier: `range_health_v0.py:103-145`.
- BAD/Recovery persistence: `health_state_machine.py:49-118`.
- BAD ordering and geometry-protected removal: `run_ablation.py:317-341`.
- Weighted variance use and geometry checks: `replay_core.py:55-111`.
- Full evidence: `P5_top20_failure_trace.csv` (20 frames; 6 above 1 m).
