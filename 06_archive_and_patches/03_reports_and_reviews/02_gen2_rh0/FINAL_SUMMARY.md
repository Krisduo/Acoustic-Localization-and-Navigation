# Final summary — Paper B Range Health v0 development

## Engineering task status

| Task | Status | Result |
|---|---|---|
| Strict frame builder | COMPLETE_FOR_LEGACY_DEVELOPMENT | 5,191 source rows accounted for; 1,505 candidates; 1,014 strict complete; 491 incomplete/invalid/ambiguous; 35 exact duplicate extras audited |
| Range Health v0 implementation | COMPLETE_AS_DEVELOPMENT_CANDIDATE | Causal Innov/MAD/Jump, Q90–Q99.5 mapping, dynamic R, BAD/Recovery, stale handling and rank/condition safety implemented; parameters centralized in YAML |
| Four-method replay | COMPLETE_AS_DEVELOPMENT_REPLAY | 1,161 evaluated candidates; 4,644 method-frame rows; 4,644 Anchor diagnostics; common-valid and method-valid metrics both saved |

## Main measured outcomes

- P5: M0 Raw RMSE 1.995 m; M1 Fixed Gate 0.106 m at 95.9% output; M2 Health Soft 2.018 m; M3 Health Full 0.995 m. M3 median is about 0.052 m, but rare three-Anchor/multiple-BAD failures keep RMSE high.
- P5 BS2 enters BAD on the third evaluated candidate and is BAD on 120/122 available rows. Median `R_Innov=1`, while median `R_MAD=0` and `R_Jump=0`; the stable bias is detected by innovation, not temporal variability.
- P7: BS1 is available on 94/208 evaluated candidates, missing on 6 and stale on 108. No stale BS1 value is copied into a new solve. M0/M2/M3 numerical output rate is 100%; M1 is 51.0%.
- Overall method-valid development results: M0 RMSE 0.662 m at 100% output; M1 RMSE 0.115 m at 81.1%; M2 RMSE 0.661 m at 100%; M3 RMSE 0.339 m at 100%. These aggregates combine calibration and non-blind development points and are not final paper claims.
- Fixed Gate performs well on P5 because it removes the persistent innovation, but collapses to 4.4% output on P8. Accuracy without availability is therefore not sufficient evidence of superiority.

Full P1–P9 RMSE, Median, P95, P99, complete-frame rate, output rate and common-valid comparisons are in `ablation_per_point.csv` and `ablation_summary.md`.

## Remaining blockers

1. Legacy packets have no device cycle/boot ID or device sample timestamp.
2. Range is reconstructed from host-side sound-speed reports; device activation timing is unknown.
3. Physical tag acoustic-center height and per-channel delay calibration are unverified.
4. P1–P4 calibration and P5–P9 evaluation are from one already-inspected session; no untouched blind session exists.
5. Point/dropout labels use TOF-assisted segmentation rather than independent event timing.
6. M3 still has rare large errors after isolation, and Fixed Gate has severe point-dependent availability loss.

## Freeze decision

`NOT_READY`

The code is ready for engineering review and independent-session validation. It is not ready for scientific parameter freeze or a claim of validated online Range Health superiority.
