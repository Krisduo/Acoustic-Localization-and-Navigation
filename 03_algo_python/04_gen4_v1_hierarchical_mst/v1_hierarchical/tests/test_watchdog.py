import csv
import hashlib
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from v1_hierarchical.engine import RangeEngine
from v1_hierarchical.model import Attempt, Measurement, load_config
from v1_hierarchical.tests.test_hierarchical import sample
from v1_hierarchical.watchdog import DeadlockWatchdog, PREDICTED_ATTEMPTS, geometric_reference, policy_digest
from v1_hierarchical.workspace_paths import FORMAL_RESULTS, HISTORICAL_INPUT


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg():
    return load_config(ROOT / 'config.yaml')[0]


def inputs(cfg, xy=(-5.2, 3.2), bias=None):
    return {m.anchor_id: m for m in sample(cfg, 1, xy=xy, bias=bias).measurements}


def coordinates(cfg):
    return {a: np.asarray(v['xy_m'], dtype=float) for a, v in cfg['anchors'].items()}


@pytest.mark.parametrize('destination', [(-1.8, 5.04), (-8.12, 1.68)])
def test_synchronous_position_jump_rebootstraps_without_truth_input(cfg, destination):
    engine = RangeEngine('H2', cfg)
    for i in range(1, 31):
        engine.step(sample(cfg, i))
    last_posterior = engine.posterior_xy.copy()
    resets = []
    rows = []
    for i in range(31, 91):
        row, diagnostics = engine.step(sample(cfg, i, xy=destination))
        rows.append(row)
        if row['watchdog_status'] == 'reference_reset':
            resets.append(row)
            assert row['watchdog_predicted_run'] >= PREDICTED_ATTEMPTS
            assert row['output_type'] == 'PREDICTED_ONLY'
            assert row['watchdog_n_inliers'] >= 3
            assert row['watchdog_lambda'] >= cfg['geometry']['lambda_crit']
            np.testing.assert_allclose(engine.covariance, np.eye(2) * cfg['prior']['initial_variance_m2'])
            np.testing.assert_array_equal(engine.posterior_xy, last_posterior)
            for diagnostic in diagnostics:
                if diagnostic['watchdog_reset_anchor']:
                    state = engine.states[diagnostic['anchor_id']]
                    assert state.c_plus == state.c_minus == state.n_bad == 0
                    assert state.state == 'NORMAL'
        if row['output_type'] == 'VALID_ABS':
            last_posterior = engine.posterior_xy.copy()
    assert resets
    assert len(resets) == 1
    assert all(r['output_type'] == 'VALID_ABS' for r in rows[-10:])
    assert math.dist((rows[-1]['x_m'], rows[-1]['y_m']), destination) < .05


def test_reference_is_prior_free_and_excludes_single_outlier(cfg):
    reference, inliers, weakest, status = geometric_reference(inputs(cfg, bias={'BS2': 8}), coordinates(cfg), cfg)
    assert status == 'reference_reset'
    assert set(inliers) == {'BS1', 'BS3', 'BS4'}
    np.testing.assert_allclose(reference, [-5.2, 3.2], atol=1e-5)
    assert weakest >= cfg['geometry']['lambda_crit']


def test_inconsistent_ranges_never_reset(cfg):
    measurements = {a: replace(m, range_m=.1) for a, m in inputs(cfg).items()}
    reference, inliers, _, status = geometric_reference(measurements, coordinates(cfg), cfg)
    assert reference is None and not inliers
    assert status == 'inconsistent_or_weak_geometry'


def test_distinct_equally_supported_modes_are_rejected(cfg):
    measurements = inputs(cfg)
    lower = inputs(cfg, xy=(-5.2, -3.2))
    measurements['BS2'] = lower['BS2']
    reference, _, _, status = geometric_reference(measurements, coordinates(cfg), cfg)
    assert reference is None
    assert status == 'ambiguous_consensus'


def test_centroid_selection_does_not_hide_a_second_local_minimum(cfg):
    measured = inputs(cfg)
    measured = {a: replace(measured[a], range_m=value) for a, value in
                zip(('BS1', 'BS2', 'BS3'), (0.96751276, 9.38425574, 11.3829254))}
    reference, _, _, status = geometric_reference(measured, coordinates(cfg), cfg)
    assert reference is None and status == 'ambiguous_consensus'


def test_same_boot_counter_rewind_cannot_reuse_posterior_identities(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 0))
    engine.step(sample(cfg, 1))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    clock = 1.
    for anchor in range(3):
        for identity in (0, 1):
            clock += .1
            measurement = sample(cfg, identity, time=clock).measurements[anchor]
            engine.step(Attempt(str(clock), clock, (measurement,)))
    for i in range(4):
        clock += .1
        row, _ = engine.step(Attempt(str(clock), clock, ()))
    assert row['watchdog_predicted_run'] == PREDICTED_ATTEMPTS
    assert row['watchdog_n_fresh'] == 0
    assert row['watchdog_status'] != 'reference_reset'


def test_known_motion_cannot_be_undone_by_cached_old_geometry(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 0, time=0.))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    fresh = replace(sample(cfg, 1, time=.1, xy=(-4.8, 3.2)), velocity_xy=(4., 0.))
    engine.step(fresh)
    for i in range(2, 11):
        row, _ = engine.step(Attempt(str(i), i / 10, (), velocity_xy=(4., 0.)))
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert row['watchdog_status'] != 'reference_reset'
    np.testing.assert_allclose(engine.xy, [-1.2, 3.2], atol=.01)


def test_inconsistent_stream_remains_prediction_only(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 0))
    initial_xy = engine.xy.copy()
    for state in engine.states.values():
        state.state = 'ISOLATED'
    for i in range(1, 21):
        measurements = tuple(replace(m, range_m=.1) for m in sample(cfg, i).measurements)
        row, _ = engine.step(Attempt(str(i), float(i), measurements))
        assert row['output_type'] == 'PREDICTED_ONLY'
        assert row['watchdog_status'] != 'reference_reset'
    assert row['watchdog_status'] == 'inconsistent_or_weak_geometry'
    np.testing.assert_array_equal(engine.xy, initial_xy)


def test_collinear_mirror_ambiguity_is_not_certified(cfg):
    cfg['anchors'] = {f'BS{i+1}': {'xy_m': [i * 3., 0.]} for i in range(4)}
    reference, _, _, status = geometric_reference(inputs(cfg, xy=(4., 5.)), coordinates(cfg), cfg)
    assert reference is None
    assert status == 'inconsistent_or_weak_geometry'


@pytest.mark.parametrize('omitted', [('BS3', 'BS4'), ('BS2', 'BS3', 'BS4'), ('BS1', 'BS2', 'BS3', 'BS4')])
def test_fewer_than_three_cannot_reset(cfg, omitted):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    for i in range(2, 25):
        row, _ = engine.step(sample(cfg, i, omit=omitted))
        assert row['watchdog_status'] != 'reference_reset'
    assert row['output_type'] == 'PREDICTED_ONLY'


def test_recent_unused_measurements_can_initialize_but_not_be_double_counted(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    for i in range(2, PREDICTED_ATTEMPTS):
        engine.step(Attempt(str(i), i * .1 + 1, ()))
    fresh = sample(cfg, 100, time=2., xy=(-1.8, 5.04)).measurements
    engine.step(Attempt('two', 2., fresh[:2]))
    row, _ = engine.step(Attempt('one', 2.1, fresh[2:3]))
    assert row['watchdog_status'] == 'reference_reset'
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert row['n_submitted'] == 0
    reset_covariance = engine.covariance.copy()
    row, diagnostics = engine.step(Attempt('duplicates', 2.2, fresh[:3]))
    assert row['output_type'] == 'PREDICTED_ONLY'
    assert row['n_submitted'] == 0
    assert not any(d['submitted'] for d in diagnostics)
    np.testing.assert_allclose(engine.covariance, reset_covariance + .1 * cfg['prior']['q_pos_m2_per_s'] * np.eye(2))
    row, _ = engine.step(sample(cfg, 101, time=2.3, xy=(-1.8, 5.04)))
    assert row['output_type'] == 'VALID_ABS'


@pytest.mark.parametrize('kind', ['stale', 'invalid', 'bad_identity', 'retired_boot', 'duplicate'])
def test_invalid_or_repeated_inputs_do_not_supply_bootstrap_evidence(cfg, kind):
    engine = RangeEngine('H2', cfg)
    original = sample(cfg, 1)
    engine.step(original)
    for state in engine.states.values():
        state.state = 'ISOLATED'
        state.retired_boots.add(2)
    for i in range(2, 20):
        measurements = sample(cfg, i).measurements
        if kind == 'stale':
            measurements = tuple(replace(m, timestamp_s=i - 10) for m in measurements)
        elif kind == 'invalid':
            measurements = tuple(replace(m, valid=False) for m in measurements)
        elif kind == 'bad_identity':
            measurements = tuple(replace(m, identity_valid=False) for m in measurements)
        elif kind == 'retired_boot':
            measurements = tuple(replace(m, boot_id=2) for m in measurements)
        else:
            measurements = original.measurements
        row, _ = engine.step(Attempt(str(i), float(i), measurements))
        assert row['watchdog_status'] != 'reference_reset'
    assert not engine.watchdog.pending


def test_old_epoch_cache_expires_and_boots_cannot_mix(cfg):
    watchdog = DeadlockWatchdog(cfg, coordinates(cfg))
    watchdog.predicted_run = PREDICTED_ATTEMPTS
    for m in inputs(cfg).values():
        watchdog.observe(m)
    row, reference, _ = watchdog.update(8., 'PREDICTED_ONLY')
    assert row['watchdog_n_fresh'] == 0 and reference is None
    for m in inputs(cfg).values():
        watchdog.observe(replace(m, meas_id=2, timestamp_s=8., boot_id=2 if m.anchor_id == 'BS1' else 1))
    row, reference, _ = watchdog.update(8., 'PREDICTED_ONLY')
    assert row['watchdog_status'] == 'mixed_boot_epochs' and reference is None


def test_latest_invalid_measurement_invalidates_pending_anchor(cfg):
    engine = RangeEngine('H2', cfg)
    engine.step(sample(cfg, 1))
    for state in engine.states.values():
        state.state = 'ISOLATED'
    engine.step(sample(cfg, 2, omit=('BS4',)))
    assert len(engine.watchdog.pending) == 3
    invalid = replace(sample(cfg, 3).measurements[0], valid=False)
    engine.step(Attempt('invalid-latest', 3., (invalid,)))
    assert 'BS1' not in engine.watchdog.pending


def test_frozen_yaml_and_other_methods_reproduce_archived_frames(cfg):
    from v1_hierarchical.adapters import load_historical
    raw = (ROOT / 'config.yaml').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '017f229e03793beec4693190a08e6d90c47dbd5ac213175ddacb88acdba606fe'
    digest = policy_digest(cfg)
    attempts, _ = load_historical(HISTORICAL_INPUT, cfg)
    with (FORMAL_RESULTS / 'historical_verified/replay_frames.csv').open() as stream:
        old = {(r['method'], r['attempt_id']): r for r in csv.DictReader(stream)}
    with (FORMAL_RESULTS / 'historical_verified/health_diagnostics.csv').open() as stream:
        old_diagnostics = {(r['method'], r['attempt_id'], r['anchor_id']): r for r in csv.DictReader(stream)}
    def compare(actual, expected):
        for key, text in expected.items():
            if key in {'config_hash', 'input_hash'}:
                continue
            value = actual[key]
            if value is None:
                assert text == '', key
            elif isinstance(value, bool) or isinstance(value, str):
                assert str(value) == text, key
            elif math.isnan(float(text)):
                assert math.isnan(value), key
            else:
                assert float(value) == float(text), key
    for method in ('B0', 'B1a', 'B1b', 'H1'):
        engine = RangeEngine(method, cfg)
        for attempt in attempts:
            row, details = engine.step(attempt)
            compare(row, old[(method, attempt.attempt_id)])
            for detail in details:
                compare(detail, old_diagnostics[(method, attempt.attempt_id, detail['anchor_id'])])
    assert policy_digest(cfg) == digest
    assert (ROOT / 'config.yaml').read_bytes() == raw
