from datetime import datetime, timedelta, timezone
import csv
import json
from pathlib import Path
import subprocess
import sys

import pytest

from v1_hierarchical.event_csv import (
    P03_FIELDS, P03_CONFIRMATION_FIELDS, convert_p03, read_events, write_events,
)


def points(operations, *, confirmed=False):
    start = datetime(2024, 12, 10, 9, 0, tzinfo=timezone.utc)
    rows = []
    for index, (operation, anchor, round_id) in enumerate(operations):
        row = dict(session_id='exp2_p3_e2_20261210', round_id=round_id, event_id=f'E2E{index+1:05d}',
                   t_mono_ns=str(1000000000 + index * 1000000000),
                   t_wall_iso=(start + timedelta(seconds=index)).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                   event=operation, target_anchor=anchor, elapsed_s=f'{index:.6f}')
        if confirmed:
            row.update(operator_confirmed='true', event_time_semantics='operator_confirmation_after_physical_action',
                       event_uncertainty_s='0.25')
        rows.append(row)
    return rows


def write_points(path, rows, *, confirmed=False):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=P03_FIELDS + (P03_CONFIRMATION_FIELDS if confirmed else ()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def convert(path, **kwargs):
    options = dict(anchor_addresses={'BS1': '0x02', 'BS2': '0x04'}, confirm_source='MANUAL_BTN', time_uncert_ms='200.0')
    options.update(kwargs)
    return convert_p03(path, **options)


def complete_points(**kwargs):
    return points([('ACQUISITION_START', '', 'R1'), ('ROUND_START', '', 'R1'),
                   ('BLOCK_ON', 'BS1', 'R1'), ('BLOCK_OFF', 'BS1', 'R1'),
                   ('ROUND_END', '', 'R1'), ('ROUND_START', '', 'R2'),
                   ('BLOCK_ON', 'BS2', 'R2'), ('BLOCK_OFF', 'BS2', 'R2'),
                   ('ROUND_END', '', 'R2'), ('ACQUISITION_END', '', 'R2')], **kwargs)


def test_pair_rounds_without_inventing_sample_date(tmp_path):
    source = write_points(tmp_path / 'p03_events.csv', complete_points())
    before = source.read_bytes()
    result = convert(source, notes='挡板,到位\n确认')
    assert len(result) == 2
    assert result[0]['start_ts_pc_us'] == '1733821202000000'
    assert result[0]['end_ts_pc_us'] == '1733821203000000'
    assert result[0]['session_id'] == 'exp2_p3_e2_20261210'
    assert result[0]['target_bs_idx'] == '1' and result[0]['target_bs_addr'] == '0x02'
    assert result[1]['round_id'] == 'R2' and result[1]['target_bs_addr'] == '0x04'
    assert [r['event_id'] for r in result] == ['1', '2']
    assert 'p03_start_event=E2E00003;p03_end_event=E2E00004' in result[0]['notes']
    assert result[0]['notes'].startswith('挡板,到位\n确认;')
    assert source.read_bytes() == before
    output = tmp_path / 'events.csv'
    write_events(output, result)
    assert read_events(output) == result


@pytest.mark.parametrize('shift_ms', [2, 3600000])
def test_forward_wall_clock_jump_rejected(tmp_path, shift_ms):
    rows = complete_points()
    for row in rows[3:]:
        stamp = datetime.fromisoformat(row['t_wall_iso'].replace('Z', '+00:00')) + timedelta(milliseconds=shift_ms)
        row['t_wall_iso'] = stamp.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    with pytest.raises(ValueError, match='wall/monotonic disagreement'):
        convert(write_points(tmp_path / 'p03.csv', rows))


def test_wall_millisecond_quantization_is_allowed(tmp_path):
    rows = complete_points()
    for row in rows[2:]:
        row['t_mono_ns'] = str(int(row['t_mono_ns']) + 999999)
        row['elapsed_s'] = str((int(row['t_mono_ns']) - 1000000000) / 1e9)
    assert len(convert(write_points(tmp_path / 'p03.csv', rows))) == 2


def test_exit_leaves_open_interval(tmp_path):
    rows = points([('ACQUISITION_START', '', 'R1'), ('BLOCK_ON', 'BS1', 'R1'),
                   ('ROUND_END_INCOMPLETE', '', 'R1'), ('ACQUISITION_END_ON_EXIT', '', 'R1')])
    result = convert(write_points(tmp_path / 'p03.csv', rows))
    assert len(result) == 1 and result[0]['end_ts_pc_us'] == ''
    assert 'p03_end_event' not in result[0]['notes']


def test_recorded_uncertainty_never_reduced(tmp_path):
    rows = complete_points(confirmed=True)
    rows[3]['event_uncertainty_s'] = '0.45'
    source = write_points(tmp_path / 'p03.csv', rows, confirmed=True)
    assert convert(source)[0]['time_uncert_ms'] == '450.00'
    assert convert(source, time_uncert_ms=None)[0]['time_uncert_ms'] == '450.00'
    assert convert(source, time_uncert_ms='700')[0]['time_uncert_ms'] == '700'


@pytest.mark.parametrize('confirmed', [False, True])
def test_unknown_uncertainty_requires_explicit_input(tmp_path, confirmed):
    rows = complete_points(confirmed=confirmed)
    if confirmed:
        for row in rows:
            row['event_uncertainty_s'] = 'UNKNOWN'
    source = write_points(tmp_path / 'p03.csv', rows, confirmed=confirmed)
    with pytest.raises(ValueError, match='uncertainty'):
        convert(source, time_uncert_ms=None)
    assert convert(source)[0]['time_uncert_ms'] == '200.0'


@pytest.mark.parametrize('mutation', [
    lambda rows: rows[2].update(event='BLOCK_OFF'),
    lambda rows: rows[3].update(event='BLOCK_ON'),
    lambda rows: rows[3].update(round_id='R2'),
    lambda rows: rows[3].update(target_anchor='BS2'),
    lambda rows: rows[3].update(event='UNKNOWN'),
    lambda rows: rows[3].update(t_mono_ns='1'),
    lambda rows: rows[3].update(t_wall_iso='2024-12-09T09:00:03.000Z'),
    lambda rows: rows[3].update(t_wall_iso='2024-12-10T09:00:03'),
    lambda rows: rows[3].update(elapsed_s='9.000000'),
    lambda rows: rows[3].update(session_id='other'),
    lambda rows: rows[3].update(event_id='E2E00003'),
    lambda rows: rows[0].update(target_anchor='BS1'),
])
def test_malformed_operations_rejected_without_repair(tmp_path, mutation):
    rows = complete_points()
    mutation(rows)
    with pytest.raises(ValueError):
        convert(write_points(tmp_path / 'p03.csv', rows))


@pytest.mark.parametrize('mutation', [
    {'operator_confirmed': 'false'}, {'event_time_semantics': 'inferred'},
    {'event_uncertainty_s': '-1'}, {'event_uncertainty_s': 'nan'},
])
def test_recorded_evidence_not_overridden(tmp_path, mutation):
    rows = complete_points(confirmed=True)
    rows[2].update(mutation)
    with pytest.raises(ValueError):
        convert(write_points(tmp_path / 'p03.csv', rows, confirmed=True))


@pytest.mark.parametrize('mapping', [{}, {'BS1': '0x02'}, {'BS1': '0x02', 'BS2': '0x02'}, {'BS0': '0x02'}])
def test_map_is_explicit_and_bijective(tmp_path, mapping):
    with pytest.raises(ValueError):
        convert(write_points(tmp_path / 'p03.csv', complete_points()), anchor_addresses=mapping)


def test_cli_wrapper_conversion_and_no_overwrite(tmp_path):
    source = write_points(tmp_path / 'p03_events.csv', complete_points())
    mapping = tmp_path / 'anchors.json'
    mapping.write_text(json.dumps({'BS1': '0x02', 'BS2': '0x04'}))
    entry = Path(__file__).resolve().parents[4] / '03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/events.py'
    output = tmp_path / 'events.csv'
    args = [sys.executable, '-B', str(entry), 'convert-p03', '--input', str(source), '--output', str(output),
            '--anchor-map', str(mapping), '--confirm-source', 'MANUAL_BTN', '--time-uncert-ms', '200.0']
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'rows': 2, 'open_intervals': 0, 'clock_alignment': 'NOT_CHECKED'}
    before = output.read_bytes()
    assert subprocess.run(args, capture_output=True).returncode != 0
    assert output.read_bytes() == before
