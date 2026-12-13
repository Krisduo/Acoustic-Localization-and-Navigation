#!/usr/bin/env python3
"""Write reproducibility hashes for v0.2 artifacts and verify registered inputs."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path


HERE = Path(__file__).resolve().parent
PARENT = HERE.parent


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    registered = list(csv.DictReader((PARENT / "SOURCE_DATA_SHA256.csv").open(encoding="utf-8", newline="")))
    checks = []
    for row in registered:
        path = Path(row["path"])
        actual_hash = sha256(path)
        actual_bytes = path.stat().st_size
        checks.append({
            "path": str(path),
            "expected_sha256": row["sha256"],
            "actual_sha256": actual_hash,
            "expected_bytes": row["bytes"],
            "actual_bytes": actual_bytes,
            "status": "PASS" if actual_hash == row["sha256"] and actual_bytes == int(row["bytes"]) else "FAIL",
        })
    with (HERE / "输入数据哈希核验.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(checks[0]))
        writer.writeheader()
        writer.writerows(checks)
    if any(row["status"] != "PASS" for row in checks):
        raise SystemExit("Input hash verification failed")

    excluded = {"文件哈希清单.csv", "SHA256校验清单.txt"}
    files = sorted(
        path for path in HERE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.name not in excluded
    )
    manifest = [{"path": str(path.relative_to(PARENT)), "sha256": sha256(path), "bytes": path.stat().st_size} for path in files]
    with (HERE / "文件哈希清单.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("path", "sha256", "bytes"))
        writer.writeheader()
        writer.writerows(manifest)
    (HERE / "SHA256校验清单.txt").write_text(
        "".join(f"{row['sha256']}  {row['path']}\n" for row in manifest), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
