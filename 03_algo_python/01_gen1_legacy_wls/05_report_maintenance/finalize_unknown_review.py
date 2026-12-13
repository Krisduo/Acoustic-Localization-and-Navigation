#!/usr/bin/env python3
"""Finalize runs_unknown after UNKNOWN_REVIEW.md classification.

This script only moves direct child experiment directories from results/acoustic_simulation/unclassified/
to results/acoustic_simulation/archive/, updates their README.md review status, appends
RUN_RENAME_LOG.md, and regenerates EXPERIMENT_INDEX.md / experiment_index.csv.
It never edits results.csv.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import shutil
import sys
from datetime import datetime
from pathlib import Path


REASON = "moved from runs_unknown to runs_archive after UNKNOWN_REVIEW classification"


def load_organizer(script_path: Path):
    spec = importlib.util.spec_from_file_location("organize_tracking5_runs", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import organizer script: {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def classify_from_original(original: str, name: str) -> tuple[str, str]:
    text = f"{original} {name}".lower()
    if "ekf_fix_smoke" in text and "smoke2" not in text and "smoke3" not in text:
        return "old EKF bad", "EKF 修复早期失败案例，EKF 明显劣于 raw measurement。"
    if "ekf_smoke" in text:
        return "old EKF bad", "早期 EKF smoke，字段不完整且 EKF 误差较大。"
    if "quality_split" in text:
        return "doafix", "DOA/TOF 质量拆分阶段短帧验证，属于方法演进记录。"
    if "offset_pos38" in text or "offset_neg38" in text:
        return "tof offset calibration", "TOF offset 正负号标定实验，作为校准证据归档。"
    if "schema_check" in text or "ekf_fix_smoke2" in text or "ekf_fix_smoke3" in text:
        return "ekffix smoke", "EKF 修复或输出字段 smoke test，帧数较少，不作为主结果。"
    if "az_" in text or "geom_smoke" in text or text.endswith("out_tracking5_smoke"):
        return "old debugging", "早期 tracking5/几何/方位角调试结果，关键 run config 元数据不足。"
    return "broken / insufficient metadata", "元数据不足，无法可靠复现实验配置。"


def read_original_dir(readme_path: Path) -> str:
    if not readme_path.exists():
        return ""
    for line in readme_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("- Original directory:"):
            return line.split("`", 2)[1] if "`" in line else line.partition(":")[2].strip()
    return ""


def unique_archive_target(archive: Path, name: str) -> Path:
    target = archive / name
    if not target.exists():
        return target
    idx = 1
    while True:
        candidate = archive / f"{name}_reviewed{idx:02d}"
        if not candidate.exists():
            return candidate
        idx += 1


def update_reviewed_readme(path: Path, classification: str, reason: str) -> None:
    readme = path / "README.md"
    old_text = readme.read_text(encoding="utf-8", errors="replace") if readme.exists() else "# Experiment Summary\n"
    lines = []
    status_done = False
    inserted_review_line = False
    for line in old_text.splitlines():
        if line.startswith("- Status:"):
            lines.append("- Status: archived / reviewed from unknown")
            status_done = True
            continue
        lines.append(line)
        if line.strip() == "- Status: archived / reviewed from unknown":
            inserted_review_line = True
    if not status_done:
        lines.insert(2 if len(lines) >= 2 else len(lines), "- Status: archived / reviewed from unknown")

    review_block = [
        "",
        "## UNKNOWN_REVIEW.md 复核",
        "",
        "- Reviewed by UNKNOWN_REVIEW.md",
        f"- Review classification: {classification}",
        f"- Archive reason: {reason}",
        "- Not current result: 缺少当前 tracking5 主结果要求的完整 run_config / main_method / trajectory 元数据，或属于短帧 smoke、历史调试、offset calibration、旧 EKF 失败案例。",
    ]
    if "## UNKNOWN_REVIEW.md 复核" not in old_text:
        lines.extend(review_block)
    elif not inserted_review_line and "Reviewed by UNKNOWN_REVIEW.md" not in old_text:
        lines.extend(review_block)
    readme.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def append_log(root: Path, moved: list[tuple[Path, Path]]) -> None:
    log_path = root / "documents/indexes/RUN_RENAME_LOG.md"
    if not log_path.exists():
        log_path.write_text("| Time | Old path | New path | Reason |\n|---|---|---|---|\n", encoding="utf-8")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with log_path.open("a", encoding="utf-8") as f:
        for old, new in moved:
            f.write(f"| {now} | `{old}` | `{new}` | {REASON} |\n")


def regenerate_indexes(root: Path, organizer) -> None:
    dirs = []
    # 只重建波形级 tracking5 索引；其他实验链路拥有独立结果口径。
    for base_name in [
        "results/acoustic_simulation/current",
        "results/acoustic_simulation/archive",
    ]:
        base = root / base_name
        if base.exists():
            dirs.extend(sorted({p.parent for p in base.rglob("results.csv")}))
    experiments = []
    for directory in sorted(set(dirs)):
        exp = organizer.collect_experiment(directory, root)
        exp.target_path = directory
        exp.target_root = directory.parent
        rel_parts = directory.relative_to(root).parts
        top_dir = rel_parts[0] if rel_parts else ""
        if "current" in directory.parts:
            exp.status = "current"
        elif "archive" in directory.parts:
            exp.status = "archived" if exp.status == "unknown" else exp.status
            if exp.category == "Unknown / needs manual review":
                exp.category = "Archived old results"
            readme = directory / "README.md"
            text = readme.read_text(encoding="utf-8", errors="replace") if readme.exists() else ""
            if "Reviewed by UNKNOWN_REVIEW.md" in text:
                exp.status = "archived"
                exp.category = "Archived old results"
                exp.purpose = "UNKNOWN_REVIEW 复核后归档的历史调试/阶段性验证结果"
        experiments.append(exp)
    organizer.write_indexes(root, experiments)


def write_summary(root: Path, moved: list[tuple[Path, Path]]) -> None:
    archive_dir = root / "results/acoustic_simulation/archive"
    unknown_dir = root / "results/acoustic_simulation/unclassified"
    archive_count = sum(1 for p in archive_dir.iterdir() if p.is_dir()) if archive_dir.exists() else 0
    unknown_count = sum(1 for p in unknown_dir.iterdir() if p.is_dir()) if unknown_dir.exists() else 0
    with (root / "unknown_finalize_summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["old_path", "new_path", "reason"])
        writer.writeheader()
        for old, new in moved:
            writer.writerow({"old_path": old, "new_path": new, "reason": REASON})
    print(f"moved={len(moved)}")
    print(f"runs_unknown_remaining={unknown_count}")
    print(f"runs_archive_count={archive_count}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Finalize reviewed unknown tracking5 runs")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    unknown = root / "results/acoustic_simulation/unclassified"
    archive = root / "results/acoustic_simulation/archive"
    archive.mkdir(parents=True, exist_ok=True)

    organizer = load_organizer(root / "code/maintenance/organize_tracking5_runs.py")
    moved: list[tuple[Path, Path]] = []
    for source in sorted(p for p in unknown.iterdir() if p.is_dir()):
        old_path = source.resolve()
        original = read_original_dir(source / "README.md")
        classification, why = classify_from_original(original, source.name)
        target = unique_archive_target(archive, source.name)
        shutil.move(str(source), str(target))
        update_reviewed_readme(target, classification, why)
        moved.append((old_path, target.resolve()))

    append_log(root, moved)
    regenerate_indexes(root, organizer)
    write_summary(root, moved)


if __name__ == "__main__":
    main()
