"""确定性合成基准不构成物理校准或硬件验收。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
from v1_hierarchical.evaluate import evaluate_and_write
from v1_hierarchical.event_csv import write_events
from v1_hierarchical.model import input_digest, load_config
from v1_hierarchical.replay import run_replay, write_csv
from v1_hierarchical.tests.test_hierarchical import sample
from v1_hierarchical.workspace_paths import FORMAL_RESULTS


def main():
    """读取冻结配置并生成新目录产物，固定种子与模拟对齐声明保证可复核。"""
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=FORMAL_RESULTS / 'synthetic_verified')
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
    # 时间和地址完全由模拟声明，不从设备推断映射，更不代表已做 PC/设备物理校准。
    pc_origin = 1700000000000000
    context = {
        'session_id': 'synthetic_benchmark', 'round_id': 'R1', 'timestamp_origin_pc_us': pc_origin,
        'timestamp_origin_us': 0, 'boot_id': 1,
        'anchor_addresses': {'BS1': '0x02', 'BS2': '0x03', 'BS3': '0x04', 'BS4': '0x05'},
        'alignment_source': 'deterministic_synthetic_fixture_not_physical_calibration',
        'alignment_uncert_ms': 0,
    }
    context_path = args.output / 'event_context.json'
    context_path.write_text(json.dumps(context, indent=2) + '\n', encoding='utf-8')
    write_events(args.output / 'events.csv', [{
        'event_id': 1, 'session_id': context['session_id'], 'round_id': context['round_id'],
        'event_type': 'BIAS', 'target_bs_idx': 2, 'target_bs_addr': context['anchor_addresses']['BS2'],
        'start_ts_pc_us': pc_origin + 40_000_000, 'end_ts_pc_us': pc_origin + 130_000_000,
        'confirm_source': 'SYNTHETIC', 'time_uncert_ms': 0,
        'notes': 'Deterministic synthetic bias only; not physical calibration or hardware acceptance.',
    }])
    metadata = dict(evidence='DETERMINISTIC_SYNTHETIC_ONLY_NOT_PHYSICAL_EXPERIMENT', schedule_scope='complete_constructed_schedule', actual_planned_schedule_completeness='complete_in_simulation_only', config_hash=config_hash, input_hash=input_digest(attempts), random_seed=2208, noise_sigma_m=0.04, algorithm_sigma0_m=config['measurement']['sigma0_m'], trajectory='static', positive_bias_increment_m_per_frame=0.15, maximum_bias_m=7.5, bias_anchor='BS2', start_s=40, end_s=130, independent_events_available=True, boot_id=1, timestamp_origin_us=0)
    summaries = evaluate_and_write(args.output, attempts, rows, diagnostics, config, metadata,
                                   truth_path=args.output / 'truth.csv', events_path=args.output / 'events.csv',
                                   event_context_path=context_path)
    (args.output / 'config.yaml').write_bytes((ROOT / 'config.yaml').read_bytes())
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(args.output.iterdir()) if p.is_file()}
    (args.output / 'artifact_sha256.json').write_text(json.dumps(hashes, indent=2) + '\n')
    print(json.dumps([r for r in summaries if r['cohort'] == 'method_valid' and r['point_id'] == 'ALL'], indent=2))


if __name__ == '__main__':
    main()
