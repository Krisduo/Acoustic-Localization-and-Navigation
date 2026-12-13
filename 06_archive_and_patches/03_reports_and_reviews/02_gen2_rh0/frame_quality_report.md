# Frame quality report

## Evidence boundary

- The legacy data has no device `measurement_id`, `boot_id`, or device sample timestamp. Every emitted ID is a `reconstructed_candidate_cycle_id`; `device_observed_cycle_id` is intentionally blank.
- TOF values come from the original cumulative E01 `_010.csv`. Point/phase labels come from the byte-preserving derived master `_071.csv`, after verifying all source columns match row-for-row.
- Range is reconstructed as `latest host sound-speed report at or before host TOF timestamp × tof_ms / 1000`; it is not a device-logged range.
- The 0.75 s inter-Anchor and 1.80 s complete-span development limits were set from P1–P4 timing only (observed maxima 0.615 s and 1.557 s) with margin; they were not selected by position RMSE.

## Counts

| Metric | Value |
|---|---:|
| Raw TOF rows | 5191 |
| Candidate cycles | 1505 |
| Strict complete host-order candidates | 1014 |
| Incomplete/invalid/ambiguous candidates | 491 |
| Replay-eligible candidates (including 3-Anchor ambiguous candidates) | 1190 |
| Exact duplicate extra rows preserved in audit | 35 |
| Raw rows referenced by outputs | 5191 |

## Strict complete frames by point

| Point | Complete frames |
|---|---:|
| P1 | 112 |
| P2 | 117 |
| P3 | 128 |
| P4 | 130 |
| P5 | 119 |
| P6 | 71 |
| P7 | 95 |
| P8 | 125 |
| P9 | 117 |

## Candidate quality reasons

| Reason | Candidates |
|---|---:|
| `NONE` | 1014 |
| `exact_duplicate_row` | 35 |
| `inter_anchor_gap_exceeded` | 179 |
| `missing_slot` | 482 |
| `missing_slot0_boundary_ambiguous` | 280 |
| `new_slot0_before_completion` | 3 |
| `non_increasing_slot` | 6 |
| `unlabelled_point` | 14 |

## Source hashes

| Source | SHA-256 |
|---|---|
| `E01_Static_9Point/Raw_Cumulative/E01_Static_9Point_Original_Cumulative_Ultrasonic_20260904_Raw_Cumulative_original_tof_010.csv` | `b75980e299b0b7fa5eeb63d9e902ff7869c267c40e3bdaeb6e5ef2e2a33fce0e` |
| `E01_Static_9Point/Raw_Cumulative/E01_Static_9Point_Original_Cumulative_Ultrasonic_20260904_Raw_Cumulative_original_ranging_007.csv` | `87e7b4bd48c972b001a1fe0b562d36ff32b0f477dd01b7a3eae3d68cd41ef0fa` |
| `E01_Static_9Point/Master_Derived/E01_Static_9Point_Mixed_LOS_Anomalies_Ultrasonic_20260904_Master_Derived_derived_tof_071.csv` | `7c667ac891a91f9ccae460f2cb88c28bf715707f3bf9f16fd509760146cce57b` |

## Interpretation

Strict complete means the host log contains one exact `0→1→2→3` sequence satisfying the configured timing and mapping checks. It does **not** prove a device-atomic cycle. Incomplete three-Anchor candidates may be used only for development diagnostics and availability accounting; their boundary remains ambiguous.
