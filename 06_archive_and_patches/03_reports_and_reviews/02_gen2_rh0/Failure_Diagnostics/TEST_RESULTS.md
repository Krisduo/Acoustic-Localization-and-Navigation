# Failure-diagnostic verification results

Executed from `/home/xyhi/jrj/system` on 2026-10-27.

## Diagnostic replay

Command:

```bash
python3 PaperB_RH0_Development/Failure_Diagnostics/diagnose_failures.py
```

Result: PASS.

- Independent M2 Anchor rows: 4,470.
- Maximum difference between independently reproduced M2 positions and the parent `ablation_per_frame.csv`: `0.000e+00 m`.
- P5 top-error rows: 20.
- P7 candidate timeline rows: 208.
- Diagnostic decision: `NOT_READY`.

## Consistency tests

Command:

```bash
python3 -m unittest PaperB_RH0_Development/Failure_Diagnostics/test_failure_diagnostics.py -v
```

Result: PASS, 4/4 tests.

The tests verify descending/exact P5 top-20 selection, M2 replay equivalence and positive R, P7 availability counts and stale exclusion, and unchanged hashes for all parent inputs used by the diagnosis.

## Static compilation

Command:

```bash
python3 -m py_compile PaperB_RH0_Development/Failure_Diagnostics/*.py
```

Result: PASS.

## Scope

No parent algorithm, configuration, firmware, source CSV, truth label, or formal ablation output was modified. All post-hoc sensitivity and Oracle rows are explicitly labeled mechanism-only and remain outside the formal four-method comparison.
