# Paper B — Range Health v0 development replay

This directory contains an isolated implementation and real-data development replay. It does not modify the organized source archive, firmware, prior audit directory or original CSV files.

## Main artifacts

- `frame_builder.py`, `frames_complete.csv`, `frames_incomplete.csv`, `frame_quality_report.md`
- `range_health_v0.py`, `health_state_machine.py`, `range_health_dev.yaml`, `calibration.json`
- `run_ablation.py`, `replay_core.py`, `ablation_per_frame.csv`, `ablation_per_point.csv`
- `health_diagnostics.csv`, `P5_P7_MECHANISM_REPORT.md`, `ablation_summary.md`
- `FREEZE_READINESS.md`, `FINAL_SUMMARY.md`, `ASSUMPTIONS_AND_EVIDENCE.md`
- `tests/`, `RUN_COMMANDS.md`, `requirements.txt`
- `ARTIFACT_SHA256.csv`, `SOURCE_DATA_SHA256.csv`

## Scientific status

The implementation and replay are reproducible development work. They are not final paper metrics because device cycle IDs/timestamps, verified acoustic-center height, per-channel delay calibration, independent event timing and an untouched blind session are absent. The freeze decision is `NOT_READY`.

Synthetic values appear only in explicitly named unit-test fixtures. Every experimental result CSV is generated from the organized E01 real data.
