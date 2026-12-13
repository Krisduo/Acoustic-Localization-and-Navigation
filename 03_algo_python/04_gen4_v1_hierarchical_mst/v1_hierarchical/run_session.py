"""Stage A 软件回放不是板级验收，标注仅由最终评价器读取。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from .adapters import batch_stage_a_causally, load_stage_a
from .model import load_config
from .replay import run_and_write
from .workspace_paths import CAPTURE_TOOL, FORMAL_RESULTS


HERE = Path(__file__).resolve().parent
DECODED_ARTIFACTS = ("raw.bin", "meas.csv", "solve.csv", "usedrefs.csv", "pos.csv", "statistics.json")


def _hash(path: Path) -> str:
    """分块记录原始字节 SHA256；摘要不替代 CRC/采集验收。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _output_path(log_dir: Path, output: Path | None) -> Path:
    """默认 UTC 微秒加随机后缀防撞；即使显式指定也禁止污染原始采集目录。"""
    if output is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        output = FORMAL_RESULTS / f"stage_a_{stamp}_{uuid.uuid4().hex[:8]}"
    output = output.resolve()
    if output == log_dir or log_dir in output.parents:
        raise ValueError("Output must be outside --log_dir; 原始采集目录只读")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError("Choose a new output directory; existing nonempty results are never overwritten")
    return output


def run_session(log_dir: Path, *, output: Path | None = None, config_path: Path = HERE / "config.yaml",
                truth_path: Path | None = None, events_path: Path | None = None,
                event_context_path: Path | None = None) -> tuple[Path, list[dict]]:
    """共享一次性批次调度，拒收证据不删除 SOLVE。"""
    log_dir, config_path = Path(log_dir).resolve(), Path(config_path).resolve()
    if not log_dir.is_dir():
        raise ValueError(f"--log_dir is not a directory: {log_dir}")
    output = _output_path(log_dir, Path(output) if output is not None else None)
    config, config_hash = load_config(config_path)
    warnings = []
    with tempfile.TemporaryDirectory(prefix="stage-a-replay-") as temporary:
        source = Path(temporary) / "decoded"
        raw = log_dir / "raw.bin"
        if raw.exists():
            # 不能把工具退出码 0 当 acceptance=true，也不能失败后回退旁边的 CSV。
            command = [sys.executable, str(CAPTURE_TOOL), "--decode", str(raw), "--output", str(source)]
            decoded = subprocess.run(command, capture_output=True, text=True, check=False)
            if decoded.returncode != 0:
                raise RuntimeError(f"Raw decode failed ({decoded.returncode}): {decoded.stderr.strip()}")
            statistics = json.loads((source / "statistics.json").read_text(encoding="utf-8"))
            acceptance = statistics.get("acceptance")
            if (not isinstance(acceptance, dict) or type(acceptance.get("accepted")) is not bool
                    or acceptance.get("scope") != "observed_records_only"):
                raise ValueError("Regenerated statistics lack a valid observed_records_only acceptance result")
            accepted = acceptance["accepted"]
            integrity = "ACCEPTED_OBSERVED_RECORDS_ONLY" if accepted else "REJECTED_OBSERVED_RECORDS_ONLY"
            if not accepted:
                warnings.append("Raw acceptance.accepted=false: REJECTED evidence; all recorded SOLVE attempts are still replayed.")
            evidence_names = DECODED_ARTIFACTS
            capture = {
                "source": "raw.bin_fresh_decode", "acceptance": acceptance,
                "tool_path": str(CAPTURE_TOOL), "tool_sha256": _hash(CAPTURE_TOOL),
                "decoder_returncode": decoded.returncode,
                "adjacent_csv_and_statistics_ignored": True,
            }
        else:
            # 只快照算法真正使用的 CSV，不读取相邻统计或结果推断伪验收状态。
            source.mkdir()
            evidence_names = ("meas.csv", "solve.csv")
            for name in evidence_names:
                shutil.copyfile(log_dir / name, source / name)
            accepted, integrity = False, "UNVERIFIED_CSV_ONLY"
            capture = {"source": "csv_only", "acceptance": None, "adjacent_csv_and_statistics_ignored": False}
            warnings.append("CSV-only session is UNVERIFIED: input hashes are not CRC or board acceptance.")
        attempts, metadata = load_stage_a(source, config)
        attempts, batching = batch_stage_a_causally(attempts, config)
        if not attempts:
            raise ValueError("Empty SOLVE schedule")
        # 适配器已明确报告最后 SOLVE 之后的记录，批次尾部与这部分分别计数而不回填。
        batching["adapter_trailing_measurement_count"] = metadata["unused_trailing_measurements_count"]
        batching["total_unreleased_measurement_count"] = batching["pending_tail_count"] + metadata["unused_trailing_measurements_count"]
        hashes = {name: _hash(source / name) for name in evidence_names}
        metadata.update(
            evidence="STAGE_A_SOFTWARE_REPLAY_NOT_BOARD_ACCEPTANCE",
            source_log_dir=str(log_dir), acquisition_integrity=integrity,
            acquisition_integrity_validated=accepted, acquisition_integrity_scope="observed_records_only" if raw.exists() else "unverified_csv_only",
            capture_start_complete="unknown", capture_end_complete="unknown", device_queue_drained="unknown",
            capture=capture, warnings=warnings, causal_batching=batching,
            raw_input_hash=batching["raw_input_digest"], batched_input_hash=batching["batched_input_digest"],
            input_evidence={"directory": "input_evidence", "sha256": hashes,
                            "hash_scope": "copied_input_bytes_NOT_board_acceptance"},
            events_clock="PC_Unix_us_requires_explicit_context_or_legacy_relative_seconds_already_in_replay_timebase",
            firmware_pos_and_usedrefs_used_by_estimator=False,
        )
        for warning in warnings:
            print("WARNING: " + warning, file=sys.stderr, flush=True)
        # 此接口是唯一回放/评价管线；truth/events 内容在这里仍然完全不可见。
        summaries = run_and_write(attempts, config, config_hash, output, metadata, config_path=config_path,
                                  truth_path=truth_path, events_path=events_path, event_context_path=event_context_path)
        evidence_dir = output / "input_evidence"
        evidence_dir.mkdir(exist_ok=False)
        for name in evidence_names:
            shutil.copyfile(source / name, evidence_dir / name)
            if _hash(evidence_dir / name) != hashes[name]:
                raise RuntimeError(f"Copied input evidence hash mismatch: {name}")
        manifest_path = output / "artifact_sha256.json"
        manifest = json.loads(manifest_path.read_text())
        manifest.update({f"input_evidence/{name}": hashes[name] for name in evidence_names})
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return output, summaries


def main(argv: list[str] | None = None) -> int:
    """模块 CLI：外部标注可省略；缺事件时评价为 NA，不伪造事件。"""
    parser = argparse.ArgumentParser(description="Stage A 软件一命令回放；不代表板级验收")
    parser.add_argument("--log_dir", type=Path, required=True, help="只读采集目录；优先重解码 raw.bin")
    parser.add_argument("--events", type=Path, help="评价专用标准11列PC微秒事件；兼容明确旧列名与同基相对秒")
    parser.add_argument("--event-context", type=Path, help="显式PC/设备原点、boot、session/round、地址及可选成对轮次边界JSON")
    parser.add_argument("--gt", type=Path, help="评价专用精确 attempt_id 对齐的 JSON 或 CSV")
    parser.add_argument("--output", type=Path, help="新结果目录；默认新工作区 05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results 下唯一 UTC 目录")
    parser.add_argument("--config", type=Path, default=HERE / "config.yaml", help="只读配置路径")
    args = parser.parse_args(argv)
    try:
        output, summaries = run_session(args.log_dir, output=args.output, config_path=args.config,
                                        truth_path=args.gt, events_path=args.events, event_context_path=args.event_context)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Stage A replay error: {exc}\n")
    print(json.dumps({"output": str(output), "metric_rows": len(summaries),
                      "evidence": "software_only_not_board_acceptance"}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
