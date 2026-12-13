# P7 BS1 dropout and Recovery diagnosis

## Observed timeline

P7 contains 208 evaluated candidates: 94 AVAILABLE, 6 MISSING and 108 STALE. BS1's stale threshold is 6.006 s (3 × 2.002 s normal period). Because candidate times are sparse in several gaps, the CSV proves only the first *observed candidate* marked stale, not the physical threshold-crossing instant.

| Gap | Last new TOF timestamp | First observed stale candidate | New TOF returned | Observed TOF gap s | Return transition | NORMAL TOF timestamp | Return→NORMAL log delay s |
|---:|---|---|---|---:|---|---|---:|
| 1 | 2026-09-04 14:49:06.262 | 2026-09-04 14:49:25.774 | 2026-09-04 14:49:25.780 | 19.518 | NORMAL->RECOVERY | 2026-09-04 14:49:58.282 | 32.502 |
| 2 | 2026-09-04 14:49:58.282 | 2026-09-04 14:50:19.791 | 2026-09-04 14:51:07.076 | 68.794 | NORMAL->RECOVERY | 2026-09-04 14:51:22.273 | 15.197 |
| 3 | 2026-09-04 14:51:12.261 | NOT_TRIGGERED | 2026-09-04 14:51:16.268 | 4.007 | no visible transition | NOT_OBSERVED_BEFORE_NEXT_STALE/EOF | N/A |
| 4 | 2026-09-04 14:51:18.272 | NOT_TRIGGERED | 2026-09-04 14:51:22.273 | 4.001 | RECOVERY->NORMAL | NOT_OBSERVED_BEFORE_NEXT_STALE/EOF | N/A |
| 5 | 2026-09-04 14:51:56.273 | 2026-09-04 14:52:19.793 | 2026-09-04 14:53:26.376 | 90.103 | NORMAL->RECOVERY | NOT_OBSERVED_BEFORE_NEXT_STALE/EOF | N/A |
| 6 | 2026-09-04 14:53:26.376 | 2026-09-04 14:53:45.770 | 2026-09-04 14:56:02.265 | 155.889 | no visible transition | 2026-09-04 14:56:14.260 | 11.995 |

All durations above are direct differences of logged host timestamps, never frame-count estimates. They remain host-log delays, not device sampling or physical switch times. Gaps 3 and 4 are short MISSING-only intervals; they do not invoke stale Recovery reset. Gap 6 begins immediately after the one-frame return in gap 5. On the final return the internal RECOVERY counters are reset, but the transition field is blank because the visible state is `RECOVERY→RECOVERY`; this is a logging limitation. Per-boundary M3 errors are saved in `P7_RECOVERY_EPISODES.csv`.

## Correctness findings

- **Stale exclusion: PASS.** All 114 unavailable rows have `used_m3_full=0`. `run_ablation.py:283-290` never inserts an absent BS1 measurement into a method input. `valid_mask=0x0f` is retained only as source evidence and is not used as freshness proof.
- **Output semantics: PASS for the replay.** M0/M2/M3 produce 208/208 numerical outputs, each from a new three- or four-Anchor solve. No prediction-only or old-position-hold row is emitted. Fixed Gate produces 106/208; its other rows are explicit `fewer_than_3_anchors` failures, not held positions.
- **BAD isolation: BS1 BAD is NOT_TRIGGERED.** Its observed transitions are {'RECOVERY->NORMAL': 4, 'NORMAL->SUSPECT': 2, 'SUSPECT->NORMAL': 2, 'NORMAL->RECOVERY': 3}. BS2 is BAD in P7 and is isolated when BS1 is present; when BS1 is absent, BS2 is retained at 10×R because removing it leaves only BS3/BS4.
- **Recovery re-admission: implementation verified, intended semantics UNVERIFIED.** A returned BS1 is used immediately in M3 with `recovery_max_r`; Recovery is a 10×R probation, not hard quarantine. `health_state_machine.py:44-57,88-107` resets/advances state, while `run_ablation.py:324-328` admits RECOVERY observations. Missing-but-not-stale candidates do not reset consecutive-good counters. Whether “consecutive” means consecutive observations or uninterrupted candidate frames is not specified by an independent design contract.
- M3 RMSE is 0.111 m when BS1 is available and 0.141 m when it is missing/stale. These are host-log associations, not hardware recovery latency.

`P7_RECOVERY_TIMELINE.csv` contains all 208 candidates, actual logged timestamps, source rows, state, use decision, solver class and errors. `P7_recovery_timeline.png` visualizes the same host-observed timeline.
