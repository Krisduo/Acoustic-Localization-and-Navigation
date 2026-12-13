"""Write SHA-256 for all new diagnostics except the manifest itself."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path


HERE = Path(__file__).resolve().parent
manifest = HERE / "SHA256SUMS.csv"
rows = []
for path in sorted(HERE.iterdir()):
    if path.is_file() and path != manifest and path.name != "__pycache__":
        rows.append(
            {
                "path": path.name,
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
with manifest.open("w", newline="", encoding="utf-8") as handle:
    writer = csv.DictWriter(handle, fieldnames=["path", "bytes", "sha256"])
    writer.writeheader()
    writer.writerows(rows)
print(f"hashed {len(rows)} diagnostic files")
