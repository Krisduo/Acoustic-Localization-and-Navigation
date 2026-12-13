# Failure-diagnostic reproduction commands

Run from `/home/xyhi/jrj/system`:

```bash
python3 PaperB_RH0_Development/Failure_Diagnostics/diagnose_failures.py
python3 -m unittest PaperB_RH0_Development/Failure_Diagnostics/test_failure_diagnostics.py -v
python3 -m py_compile PaperB_RH0_Development/Failure_Diagnostics/*.py
python3 PaperB_RH0_Development/Failure_Diagnostics/write_hashes.py
```

The diagnostic script reads the parent replay outputs and writes only inside `Failure_Diagnostics/`. Oracle/sensitivity rows are explicitly marked post-hoc and are not added to the formal four-method ablation.
