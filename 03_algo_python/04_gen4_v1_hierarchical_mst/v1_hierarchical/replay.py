from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path

from .engine import RangeEngine
from .model import Attempt, METHODS, input_digest, load_config
from .watchdog import policy, policy_digest
from .workspace_paths import BASELINE, FORMAL_RESULTS, HISTORICAL_INPUT, preserved_original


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


def run_and_write(attempts, config, config_hash, output: Path, metadata: dict, *, config_path: Path,
                  historical_directory=None, truth_path=None, events_path=None, event_context_path=None):
    here = Path(__file__).resolve().parent
    output = Path(output)
    if not attempts:
        raise ValueError('Empty schedule')
    if output.exists() and any(output.iterdir()):
        raise FileExistsError('Choose a new output directory; existing results are never overwritten')
    output.mkdir(parents=True, exist_ok=True)
    rows, diagnostics = run_replay(attempts, config, config_hash)
    write_csv(output / 'replay_frames.csv', rows)
    write_csv(output / 'health_diagnostics.csv', diagnostics)
    raw_config = Path(config_path).read_bytes()
    if hashlib.sha256(raw_config).hexdigest() != config_hash:
        raise ValueError('Configuration changed during replay')
    (output / 'config.yaml').write_bytes(raw_config)
    (output / 'watchdog_policy.json').write_text(json.dumps(policy(config), indent=2) + '\n')
    metadata = dict(metadata)
    metadata.update(config_hash=config_hash, input_hash=input_digest(attempts), methods=list(METHODS),
                    planned_replay_attempts=len(attempts), complete_attempts=sum(a.complete for a in attempts),
                    no_gt_or_events_in_algorithms=True, legacy_calibration_loaded=False,
                    initial_position_source='anchor_centroid_not_truth',
                    covariance_evidence='model_conditional_not_empirically_calibrated',
                    watchdog=policy(config), watchdog_policy_sha256=policy_digest(config),
                    watchdog_reset_count=sum(r['watchdog_status'] == 'reference_reset' for r in rows))
    metadata['source_code_sha256'] = {
        str(p.relative_to(here)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted([*here.glob('*.py'), *(here / 'tests').glob('*.py')])
    }
    from .evaluate import evaluate_and_write
    summaries = evaluate_and_write(output, attempts, rows, diagnostics, config, metadata,
                                   historical_directory=historical_directory, truth_path=truth_path, events_path=events_path,
                                   event_context_path=event_context_path)
    verification = []
    for protection in (here / 'protected_manifest.json', BASELINE / 'preserved_sha256.json'):
        manifest = json.loads(protection.read_text())
        changed = [name for name, expected in manifest.items()
                   if not preserved_original(name).is_file()
                   or hashlib.sha256(preserved_original(name).read_bytes()).hexdigest() != expected]
        verification.append(dict(manifest=str(protection), checked=len(manifest), changed=changed))
    (output / 'protected_verification.json').write_text(json.dumps(verification, indent=2) + '\n')
    if any(check['changed'] for check in verification):
        raise RuntimeError('Protected files changed; see protected_verification.json')
    hashes = {str(p.relative_to(output)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(output.rglob('*')) if p.is_file()}
    (output / 'artifact_sha256.json').write_text(json.dumps(hashes, indent=2) + '\n')
    print(json.dumps(dict(attempts=len(attempts), result_rows=len(rows), diagnostic_rows=len(diagnostics),
                         output=str(output), metric_rows=len(summaries), watchdog_resets=metadata['watchdog_reset_count']),
                     ensure_ascii=False), flush=True)
    return summaries


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=HISTORICAL_INPUT)
    parser.add_argument('--format', choices=('historical', 'stage-a'), default='historical')
    parser.add_argument('--config', type=Path, default=here / 'config.yaml')
    parser.add_argument('--output', type=Path, default=FORMAL_RESULTS / 'historical_watchdog_check')
    parser.add_argument('--truth', type=Path)
    parser.add_argument('--events', type=Path, help='Evaluation-only standard 11-column PC Unix microseconds or explicit legacy relative-second aliases')
    parser.add_argument('--event-context', type=Path, help='Explicit PC/device origin, boot, session/round and station addresses')
    args = parser.parse_args()
    config, config_hash = load_config(args.config)
    print('config_sha256=' + config_hash, flush=True)
    from .adapters import load_historical, load_stage_a
    attempts, metadata = (load_historical if args.format == 'historical' else load_stage_a)(args.source, config)
    run_and_write(attempts, config, config_hash, args.output, metadata, config_path=args.config,
                  historical_directory=args.source if args.format == 'historical' else None,
                  truth_path=args.truth, events_path=args.events, event_context_path=args.event_context)


if __name__ == '__main__':
    main()
