from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organize_workspace as organizer


def entry(source, destination='03_algo_python/00_tools/example.py', kind='file'):
    return dict(source=str(source), root_id='fixture', relative_path=source.name,
                destination=destination, kind=kind, sha256=organizer.digest(source) if kind == 'file' else None,
                bytes=source.lstat().st_size, mtime_ns=source.lstat().st_mtime_ns,
                mode=source.lstat().st_mode & 0o777, link_target=None)


def fixture_plan(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    file = source / 'example.py'
    file.write_bytes(b'VALUE = 1\n')
    plan = dict(roots={'fixture': str(source)}, excluded_audit_bundle=str(tmp_path / 'audit'),
                rows=[entry(file)], destination=str(tmp_path / 'destination'), blocking_issues=['awaiting approval'],
                approved_derived_edits=[], test_commands=[])
    plan_path = tmp_path / 'plan.json'
    plan_path.write_bytes(organizer.json_bytes(plan))
    return plan_path, plan


def test_dry_run_is_read_only(tmp_path, capsys):
    plan_path, plan = fixture_plan(tmp_path)
    before = {str(p): organizer.digest(p) for p in tmp_path.rglob('*') if p.is_file()}
    assert organizer.main(['--dry-run', '--plan', str(plan_path), '--verify-source']) == 0
    after = {str(p): organizer.digest(p) for p in tmp_path.rglob('*') if p.is_file()}
    assert before == after
    assert not Path(plan['destination']).exists()
    assert 'DRY_RUN_NO_WRITES' in capsys.readouterr().out


def test_source_byte_drift_stops(tmp_path):
    _, plan = fixture_plan(tmp_path)
    Path(plan['rows'][0]['source']).write_bytes(b'VALUE = 2\n')
    with pytest.raises(RuntimeError, match='Source drift'):
        organizer.verify_sources(plan)


def test_new_source_entry_stops(tmp_path):
    _, plan = fixture_plan(tmp_path)
    (Path(plan['roots']['fixture']) / '.hidden').write_text('new')
    with pytest.raises(RuntimeError, match='entry set changed'):
        organizer.verify_sources(plan)


@pytest.mark.parametrize('destination', ['/tmp/escape', '../escape', '03_algo_python/../../escape', 'wrong_top/example'])
def test_destination_traversal_rejected(tmp_path, destination):
    _, plan = fixture_plan(tmp_path)
    plan['rows'][0]['destination'] = destination
    with pytest.raises(ValueError, match='Unsafe destination'):
        organizer.validate_plan(plan, Path(plan['destination']))


def test_source_overlap_rejected(tmp_path):
    _, plan = fixture_plan(tmp_path)
    with pytest.raises(ValueError, match='overlaps'):
        organizer.validate_plan(plan, Path(plan['roots']['fixture']) / 'new')


def test_source_outside_root_rejected(tmp_path):
    _, plan = fixture_plan(tmp_path)
    other = tmp_path / 'other.py'
    other.write_text('x')
    plan['rows'][0] = entry(other)
    with pytest.raises(ValueError, match='outside registered root'):
        organizer.validate_plan(plan, Path(plan['destination']))


def test_duplicate_target_and_parent_symlink_conflicts():
    file = dict(destination='03_algo_python/00_tools/tool.py', kind='file')
    assert any('Exact collision' in x for x in organizer.conflicts([file, file]))
    link = dict(destination='03_algo_python/00_tools', kind='symlink')
    assert any('Non-directory parent' in x for x in organizer.conflicts([link, file]))


def test_case_fold_collision_is_visible():
    rows = [dict(destination='04_data_and_schemas/01_tests/A', kind='directory'),
            dict(destination='04_data_and_schemas/01_tests/a', kind='directory')]
    assert any('Case-fold collision' in x for x in organizer.conflicts(rows))


def test_symlink_not_followed_and_hidden_files_included(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret').write_text('must not follow')
    (source / '.hidden').write_text('keep')
    (source / 'external').symlink_to(outside, target_is_directory=True)
    rows = organizer.scan({'fixture': source}, [])
    assert len(rows) == 2
    link = next(r for r in rows if r['kind'] == 'symlink')
    assert link['sha256'] == hashlib.sha256(str(outside).encode()).hexdigest()
    assert not any('secret' in r['source'] for r in rows)


def test_audit_self_exclusion_is_explicit(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    excluded = source / '00_audit'
    excluded.mkdir()
    (excluded / 'artifact').write_text('generated')
    (source / 'keep').write_text('original')
    assert [r['relative_path'] for r in organizer.scan({'fixture': source}, [excluded])] == ['keep']


@pytest.mark.parametrize('source,destination', [
    ('system/system_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/x.v', '01_lower_firmware_ps_pl/01_active_mobile_positioning/vivado/vivado.srcs/sources_1/imports/rtl/x.v'),
    ('system/PaperB_RH0_Development/V02_Archive_Freeze/快照/v0_2/x.py', '06_archive_and_patches/01_frozen_snapshots/01_gen2_v02/快照/v0_2/x.py'),
    ('system/PaperB_RH0_Development/replay_core.py', '03_algo_python/02_gen2_rh0_v0_to_v02/01_rh0_development/replay_core.py'),
    ('system/PaperB_RH0_Development/v1_hierarchical/diagnostics/stage_a_synthetic_input/meas.csv', '04_data_and_schemas/05_synthetic_fixtures/01_gen4_stage_a/meas.csv'),
    ('system/host_app/TimeSlotSystem/TIMESLOTSYSTEM/src/main.cpp', '02_upper_host_pc/03_timeslot_reference/TIMESLOTSYSTEM/src/main.cpp'),
])
def test_mapping_preserves_boundaries(source, destination):
    assert organizer.route('jrj', source)['destination'] == destination


def test_mismatched_destination_requires_review(tmp_path):
    plan_path, _ = fixture_plan(tmp_path)
    with pytest.raises(ValueError, match='differs from reviewed plan'):
        organizer.main(['--dry-run', '--plan', str(plan_path), '--destination', str(tmp_path / 'elsewhere')])


def test_plan_bytes_have_stable_digest(tmp_path):
    plan_path, plan = fixture_plan(tmp_path)
    assert organizer.digest(plan_path) == hashlib.sha256(organizer.json_bytes(plan)).hexdigest()
    assert json.loads(plan_path.read_bytes()) == plan


def test_generated_index_cannot_follow_symlink(tmp_path):
    target = tmp_path / 'destination'
    target.mkdir()
    outside = tmp_path / 'source'
    outside.mkdir()
    (target / '01_link').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match='Symlink in generated path'):
        organizer.safe_new_path(target, '01_link/README.md')
    assert not (outside / 'README.md').exists()


def test_generated_readme_stays_outside_intact_tree(tmp_path):
    target = tmp_path / 'destination'
    target.mkdir()
    firmware = target / '01_lower_firmware_ps_pl/01_active_mobile_positioning'
    firmware.mkdir(parents=True)
    plan = dict(rows=[dict(kind='directory', intact_tree=True, destination=str(firmware.relative_to(target)),
                           source='/fixture/firmware', generation='G3', status='[ACTIVE 主线]')])
    organizer.generate_indexes(target, plan)
    assert not list(firmware.iterdir())
    assert (target / '06_archive_and_patches/07_navigation_indexes/01_lower_firmware_ps_pl/01_active_mobile_positioning/README.md').is_file()


def test_tree_identity_rejects_same_content_symlink_substitution(tmp_path):
    original = tmp_path / 'original'
    original.write_text('same')
    target = tmp_path / 'target'
    target.mkdir()
    copied = target / 'copied'
    copied.write_text('same')
    before = organizer.tree_identity(target)
    copied.unlink()
    copied.symlink_to(original)
    assert organizer.tree_identity(target) != before


def test_tree_identity_detects_added_and_missing_empty_directory(tmp_path):
    empty = tmp_path / 'empty'
    empty.mkdir()
    before = organizer.tree_identity(tmp_path)
    empty.rmdir()
    assert organizer.tree_identity(tmp_path) != before
    (tmp_path / 'extra').mkdir()
    assert organizer.tree_identity(tmp_path) != before


def test_sandbox_hides_sources_and_has_no_unsandboxed_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(organizer.shutil, 'which', lambda name: '/usr/bin/bwrap')
    arguments = organizer.sandbox_command(tmp_path / 'destination', [tmp_path / 'source'], tmp_path / 'destination', ['python3', '-m', 'pytest'])
    assert arguments[:5] == ['/usr/bin/bwrap', '--die-with-parent', '--new-session', '--unshare-all', '--ro-bind']
    assert '--remount-ro' in arguments and str(tmp_path / 'source') in arguments
    monkeypatch.setattr(organizer.shutil, 'which', lambda name: None)
    with pytest.raises(RuntimeError, match='no fallback'):
        organizer.sandbox_command(tmp_path, [], tmp_path, ['python3'])


def test_describe_never_claims_unchecked_execute_ready(tmp_path, capsys):
    _, plan = fixture_plan(tmp_path)
    plan['blocking_issues'] = []
    organizer.describe(plan)
    assert json.loads(capsys.readouterr().out)['execute_ready'].startswith('NOT_VERIFIED')
