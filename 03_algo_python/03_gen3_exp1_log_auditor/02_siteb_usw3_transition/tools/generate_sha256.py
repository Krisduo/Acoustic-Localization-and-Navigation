#!/usr/bin/env python3
"""生成基于新根的 SiteB 组件清单，保留历史清单不动。"""
import csv
import hashlib
import os
from pathlib import Path
import tempfile

root = Path(__file__).resolve().parents[4]
selected_roots = (
    root / "01_lower_firmware_ps_pl/06_siteb_usw3_candidate",
    root / "02_upper_host_pc/02_siteb_usw3_candidate",
    root / "03_algo_python/03_gen3_exp1_log_auditor/02_siteb_usw3_transition",
    root / "04_data_and_schemas/05_synthetic_fixtures/02_siteb_usw3",
    root / "04_data_and_schemas/02_calibration_and_maps/03_siteb_templates",
    root / "06_archive_and_patches/03_reports_and_reviews/04_siteb_usw3",
)
results = root / "05_results_and_figures/03_gen3_validation_runs"
results.mkdir(parents=True, exist_ok=True)
run_dir = Path(tempfile.mkdtemp(prefix="02_sha256_", dir=results))
output = run_dir / "完整SHA256清单.csv"
sidecar = run_dir / "完整SHA256清单.csv.sha256"
excluded_manifests = {selected_roots[-1] / output.name, selected_roots[-1] / sidecar.name}
excluded_parts = {"build", "__pycache__", ".cache", ".clangd", ".compile_commands"}
files = []
for selected_root in selected_roots:
    if selected_root.is_symlink():
        continue
    for directory, dirs, names in os.walk(selected_root, followlinks=False):
        directory = Path(directory)
        dirs[:] = [name for name in dirs
                   if name not in excluded_parts and not (directory / name).is_symlink()]
        for name in names:
            path = directory / name
            if (path.is_symlink() or not path.is_file()
                    or path in excluded_manifests or path.suffix == ".pyc"):
                continue
            relative = path.relative_to(root)
            if any(part in excluded_parts for part in relative.parts):
                continue
            files.append((relative.as_posix(), path))

with output.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["relative_path", "sha256", "size_bytes"])
    for relative, path in sorted(files):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        writer.writerow([relative, digest, path.stat().st_size])
sidecar.write_text(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n",
                   encoding="utf-8")
print(f"wrote {len(files)} hashes to {output} and manifest sidecar")
