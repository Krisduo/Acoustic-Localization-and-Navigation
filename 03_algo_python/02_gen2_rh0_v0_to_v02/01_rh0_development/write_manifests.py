#!/usr/bin/env python3
"""Write reproducibility hashes for source inputs and all development artifacts."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def write(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "sha256", "bytes"])
        writer.writeheader(); writer.writerows(rows)


def main() -> None:
    summary = json.loads((ROOT / "frame_builder_summary.json").read_text(encoding="utf-8"))
    source_root = Path(summary["source_root"])
    source_rows = []
    for relative in summary["source_hashes"]:
        path = source_root / relative
        source_rows.append({"path": str(path), "sha256": digest(path), "bytes": path.stat().st_size})
    write(ROOT / "SOURCE_DATA_SHA256.csv", source_rows)

    artifacts = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.name == "ARTIFACT_SHA256.csv" or "__pycache__" in path.parts:
            continue
        artifacts.append({"path": str(path.relative_to(ROOT)), "sha256": digest(path), "bytes": path.stat().st_size})
    write(ROOT / "ARTIFACT_SHA256.csv", artifacts)
    print(f"hashed {len(source_rows)} source files and {len(artifacts)} artifacts")


if __name__ == "__main__":
    main()
