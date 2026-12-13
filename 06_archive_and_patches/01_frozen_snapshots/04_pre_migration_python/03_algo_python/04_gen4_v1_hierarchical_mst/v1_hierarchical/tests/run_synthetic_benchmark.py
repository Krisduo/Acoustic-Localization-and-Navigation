from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
from v1_hierarchical.evaluate import evaluate_and_write
from v1_hierarchical.model import input_digest, load_config
from v1_hierarchical.replay import run_replay, write_csv
from v1_hierarchical.tests.test_hierarchical import sample


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'results' / 'synthetic_verified')
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Choose a new synthetic output directory')
    config, config_hash = load_config(ROOT / 'config.yaml')
    rng = np.random.default_rng(2208)
    attempts = [sample(config, i, bias={'BS2': 0.15 * min(i - 39, 50) if 40 <= i < 130 else 0.0}, noise=rng.normal(0, 0.04, 4)) for i in range(1, 181)]
    rows, diagnostics = run_replay(attempts, config, config_hash)
    args.output.mkdir(parents=True)
    write_csv(args.output / 'replay_frames.csv', rows)
    write_csv(args.output / 'health_diagnostics.csv', diagnostics)
    write_csv(args.output / 'truth.csv', [dict(attempt_id=a.attempt_id, x_m=-5.2, y_m=3.2) for a in attempts])
    write_csv(args.output / 'events.csv', [dict(anchor_id='BS2', event_type='bias', start_s=40, end_s=130, independent_truth=1)])
    metadata = dict(evidence='DETERMINISTIC_SYNTHETIC_ONLY_NOT_PHYSICAL_EXPERIMENT', schedule_scope='complete_constructed_schedule', actual_planned_schedule_completeness='complete_in_simulation_only', config_hash=config_hash, input_hash=input_digest(attempts), random_seed=2208, noise_sigma_m=0.04, algorithm_sigma0_m=config['measurement']['sigma0_m'], trajectory='static', positive_bias_increment_m_per_frame=0.15, maximum_bias_m=7.5, bias_anchor='BS2', start_s=40, end_s=130, independent_events_available=True)
    summaries = evaluate_and_write(args.output, attempts, rows, diagnostics, config, metadata, truth_path=args.output / 'truth.csv', events_path=args.output / 'events.csv')
    (args.output / 'config.yaml').write_bytes((ROOT / 'config.yaml').read_bytes())
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(args.output.iterdir()) if p.is_file()}
    (args.output / 'artifact_sha256.json').write_text(json.dumps(hashes, indent=2) + '\n')
    print(json.dumps([r for r in summaries if r['cohort'] == 'method_valid' and r['point_id'] == 'ALL'], indent=2))


if __name__ == '__main__':
    main()
