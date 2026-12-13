from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path

from engine import RangeEngine
from model import Attempt, METHODS, input_digest, load_config


def run_replay(attempts: list[Attempt], config: dict, config_hash: str):
    if len({a.attempt_id for a in attempts}) != len(attempts):
        raise ValueError('Duplicate attempt identifier')
    digest = input_digest(attempts)
    engines = {method: RangeEngine(method, copy.deepcopy(config)) for method in METHODS}
    rows, diagnostics = [], []
    for attempt in attempts:
        for method, engine in engines.items():
            row, details = engine.step(attempt)
            row.update(config_hash=config_hash, input_hash=digest)
            rows.append(row)
            for detail in details:
                detail.update(config_hash=config_hash, input_hash=digest)
            diagnostics.extend(details)
    return rows, diagnostics


def write_csv(path: Path, rows: list[dict]):
    if not rows:
        raise ValueError('No rows to write')
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=here.parent)
    parser.add_argument('--format', choices=('historical', 'stage-a'), default='historical')
    parser.add_argument('--config', type=Path, default=here / 'config.yaml')
    parser.add_argument('--output', type=Path, default=here / 'results' / 'historical')
    parser.add_argument('--truth', type=Path)
    parser.add_argument('--events', type=Path)
    args = parser.parse_args()
    config, config_hash = load_config(args.config)
    print('config_sha256=' + config_hash, flush=True)
    from adapters import load_historical, load_stage_a
    attempts, metadata = (load_historical if args.format == 'historical' else load_stage_a)(args.source, config)
    if not attempts:
        raise ValueError('Empty schedule')
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError('Choose a new output directory; existing results are never overwritten')
    args.output.mkdir(parents=True, exist_ok=True)
    rows, diagnostics = run_replay(attempts, config, config_hash)
    write_csv(args.output / 'replay_frames.csv', rows)
    write_csv(args.output / 'health_diagnostics.csv', diagnostics)
    (args.output / 'config.yaml').write_bytes(args.config.read_bytes())
    metadata.update(config_hash=config_hash, input_hash=input_digest(attempts), methods=list(METHODS), planned_replay_attempts=len(attempts), complete_attempts=sum(a.complete for a in attempts), no_gt_or_events_in_algorithms=True, legacy_calibration_loaded=False, initial_position_source='anchor_centroid_not_truth', covariance_evidence='model_conditional_not_empirically_calibrated')
    metadata['source_code_sha256'] = {str(p.relative_to(here)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(here.rglob('*.py')) if 'results' not in p.relative_to(here).parts}
    from evaluate import evaluate_and_write
    summaries = evaluate_and_write(args.output, attempts, rows, diagnostics, config, metadata, historical_directory=args.source if args.format == 'historical' else None, truth_path=args.truth, events_path=args.events)
    protection = here / 'protected_manifest.json'
    if protection.exists():
        manifest = json.loads(protection.read_text())
        changed = [name for name, expected in manifest.items() if not Path(name).is_file() or hashlib.sha256(Path(name).read_bytes()).hexdigest() != expected]
        (args.output / 'protected_verification.json').write_text(json.dumps(dict(checked=len(manifest), changed=changed), indent=2) + '\n')
        if changed:
            raise RuntimeError('Protected files changed: ' + ', '.join(changed))
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(args.output.iterdir()) if p.is_file()}
    (args.output / 'artifact_sha256.json').write_text(json.dumps(hashes, indent=2) + '\n')
    print(json.dumps(dict(attempts=len(attempts), result_rows=len(rows), diagnostic_rows=len(diagnostics), output=str(args.output), metric_rows=len(summaries)), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
