#!/usr/bin/env python3
"""NEW: hash all deliverable files, excluding reproducible build/cache output."""
import csv
import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
output = root / "完整SHA256清单.csv"
sidecar = root / "完整SHA256清单.csv.sha256"
excluded_parts = {"build", "__pycache__", ".cache", ".clangd", ".compile_commands"}
files = []
for path in root.rglob("*"):
    if not path.is_file() or path in (output, sidecar) or path.suffix == ".pyc":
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
