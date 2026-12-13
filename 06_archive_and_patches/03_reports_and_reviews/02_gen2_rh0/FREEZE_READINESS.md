# Range Health v0 freeze readiness

## Decision: NOT_READY

| Criterion | Status | Evidence |
|---|---|---|
| Four-Anchor framing | CONDITIONAL | Exact host-order `0→1→2→3` candidates are reproducible, but legacy packets have no device cycle/boot ID and incomplete candidate boundaries remain ambiguous. |
| Base range model | NOT_READY | Formula is source-backed, but tag acoustic-center height, device-side sound-speed activation and per-channel delay are not verified. |
| Data split / normal reference | CONDITIONAL | P1–P4 are locked in config as development calibration; P5–P9 are not a true blind session and point labels use TOF-assisted segmentation. |
| Q90/Q99.5 thresholds | COMPLETE_FOR_DEVELOPMENT | Computed from P1–P4 only and saved in `calibration.json`; not independently validated. |
| BAD / Recovery parameters | DEVELOPMENT_CANDIDATE | Centralized in YAML and tested, but selected as engineering candidates rather than independent empirical estimates. |
| Unit and anomaly tests | COMPLETE_FOR_CURRENT_CODE | Tests cover framing, risk mapping, causality, state transitions, geometry and replay outputs. Hardware/device-cycle truth is outside test scope. |
| Four-method replay | REPRODUCIBLE_DEVELOPMENT | Same candidate frames, calibration, solver and initialization are used; valid-rate and common-valid metrics are both reported. |
| P5/P7 mechanism | PARTIAL | P5 stable BS2 bias and P7 host-observed gaps are supported; independent LOS/dropout event truth and true recovery delay are absent. |
| Leakage / fairness | NOT_READY_FOR_FINAL | No future frame enters features, but calibration and evaluation come from one inspected session; no untouched blind session exists. |

The implementation is ready for engineering review and further validation, but it does not meet scientific parameter-freeze requirements. Required next evidence is an independent session with device measurement IDs/timestamps, verified geometry/height and channel calibration, plus independent occlusion/dropout event timing.
