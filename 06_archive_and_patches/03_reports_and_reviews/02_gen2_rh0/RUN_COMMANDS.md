# Reproduction commands

Run from `/home/xyhi/jrj/system` with Python 3:

```bash
python3 PaperB_RH0_Development/frame_builder.py
python3 PaperB_RH0_Development/run_ablation.py
PYTHONPATH=PaperB_RH0_Development python3 -m unittest discover -s PaperB_RH0_Development/tests -v
python3 -m py_compile PaperB_RH0_Development/*.py PaperB_RH0_Development/tests/*.py
python3 PaperB_RH0_Development/write_manifests.py
```

The environment used for this handoff had Python 3, NumPy 1.26.4, SciPy 1.11.4, Matplotlib 3.6.3 and PyYAML 6.0.1. Pandas and Jupyter were not required by the executable pipeline.

All test fixtures under `tests/` are explicitly synthetic unit fixtures and are never included in experimental result CSVs. Real-data integration tests read the generated E01 outputs.
