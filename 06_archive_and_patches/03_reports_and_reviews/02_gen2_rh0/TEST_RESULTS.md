# Test and validation results

Run date: 2026-10-27 (Asia/Shanghai)  
Python: 3.12.3

## Executed checks

- `frame_builder.py`: PASS; 5,191/5,191 raw TOF rows referenced, 1,014 strict complete and 491 incomplete/invalid/ambiguous candidates.
- `run_ablation.py`: PASS; 1,161 candidate frames, 4,644 method-frame outputs and 4,644 Anchor diagnostics.
- Unit/integration tests: **13/13 PASS**.
- `py_compile` over all implementation and test Python files: PASS.
- All generated CSV files: consistent row width and readable with Python `csv`.
- Notebook JSON: valid; both code cells executed successfully through Python (`80` summary rows, `8` P5/P7 method rows).
- Six generated PNGs were opened and visually inspected for readable titles, axes, legends and non-clipped content.
- Organized source input SHA-256 values match the file manifest and remain unchanged.

## Notebook execution limitation

The environment does not contain `jupyter`, `nbformat` or `nbclient`, so the notebook was not executed through a Jupyter kernel and has no saved cell outputs. Its code cells were executed directly with Python, and the notebook embeds the already generated/inspected PNG artifacts by relative path. To execute it as a notebook, install the missing notebook tooling in an approved environment and run:

```bash
python -m jupyter nbconvert --execute --to notebook --inplace PaperB_RH0_Development/rh0_development_notebook.ipynb
```

No hardware replay was involved; this is an offline real-data replay only.
