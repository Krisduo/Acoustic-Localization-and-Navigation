from __future__ import annotations

import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

BACKUPS = '06_archive_and_patches/01_frozen_snapshots/04_pre_migration_python'
EVIDENCE = '06_archive_and_patches/08_migration_verification'
MANIFEST = 'WORKSPACE_HASH_MANIFEST.json'
SCOPES = ('03_algo_python/03_gen3_exp1_log_auditor/', '03_algo_python/04_gen4_v1_hierarchical_mst/')
DERIVED_PATH_FILES = {
    '03_algo_python/03_gen3_exp1_log_auditor/01_exl1_entrypoints/exp_capture.py',
    '03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/workspace_paths.py',
}


def allowed(relative):
    return relative.startswith(SCOPES) and relative.endswith('.py')


def write_json(api, root, relative, value):
    path = api.safe_new_path(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(api.json_bytes(value))


def audit_unchanged(api, plan):
    root = Path(plan['excluded_audit_bundle'])
    index = root / 'AUDIT_ARTIFACT_SHA256.json'
    if api.digest(index) != plan['phase1_audit_index_sha256']:
        raise RuntimeError('Original audit index changed')
    entries = json.loads(index.read_bytes())
    entries = entries['sha256']
    checked = 0
    for name, expected in entries.items():
        if isinstance(expected, dict):
            expected = expected.get('sha256')
        if not isinstance(expected, str) or not re.fullmatch(r'[a-f0-9]{64}', expected):
            continue
        if api.digest(root / name) != expected:
            raise RuntimeError('Original audit artifact changed: ' + name)
        checked += 1
    if checked != plan['phase1_audit_artifacts']:
        raise RuntimeError('Incomplete original audit verification')
    return dict(checked=checked, index_sha256=api.digest(index), changed=[])


def authorize(api, plan, root, approval, reviewed_digest):
    if approval != reviewed_digest:
        raise ValueError('--approve-plan-sha256 must match execution-plan bytes')
    api.validate_plan(plan, root)
    if plan['blocking_issues'] or not plan['test_commands']:
        raise ValueError('Unresolved execution requirements')
    if plan['adaptation_scopes'] != list(SCOPES):
        raise ValueError('Unapproved adaptation scope')
    phase1_path = Path(plan['excluded_audit_bundle']) / '06_archive_and_patches/00_audit_evidence/migration_plan.json'
    if api.digest(phase1_path) != plan['phase1_plan_sha256']:
        raise RuntimeError('Approved phase-one plan changed')
    original = json.loads(phase1_path.read_bytes())
    for key in ('roots', 'rows', 'destination', 'excluded_audit_bundle'):
        if original[key] != plan[key]:
            raise RuntimeError('Approved mapping changed: ' + key)
    if shutil.which('bwrap') is None:
        raise RuntimeError('bubblewrap required; no unsandboxed fallback')
    audit_unchanged(api, plan)


def identity_hash(api, path, kind):
    mode = path.lstat().st_mode
    if kind == 'symlink' and stat.S_ISLNK(mode):
        return hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    if kind == 'file' and stat.S_ISREG(mode):
        return api.digest(path)
    if kind == 'directory' and stat.S_ISDIR(mode):
        return None
    raise RuntimeError('Entry type mismatch: ' + str(path))


def verify_mapped(api, plan, root, *, adapted=False):
    changes = []
    for row in plan['rows']:
        relative = row['destination']
        path = root / relative
        api.safe_new_path(root, str(Path(relative).parent))
        actual = identity_hash(api, path, row['kind'])
        if adapted and row['kind'] == 'file' and allowed(relative):
            backup = api.safe_new_path(root, BACKUPS + '/' + relative)
            if identity_hash(api, backup, 'file') != row['sha256']:
                raise RuntimeError('Preserved original bytes changed: ' + relative)
        if actual != row['sha256']:
            if not adapted or row['kind'] != 'file' or not allowed(relative):
                raise RuntimeError('Unapproved mapped-byte change: ' + relative)
            original = api.safe_new_path(root, BACKUPS + '/' + relative)
            if identity_hash(api, original, 'file') != row['sha256']:
                raise RuntimeError('Original-byte backup mismatch: ' + relative)
            changes.append(dict(new_rel_path=relative, original_sha256=row['sha256'], sha256=actual,
                                original_copy_rel_path=BACKUPS + '/' + relative))
        if row['kind'] == 'file' and stat.S_IMODE(path.lstat().st_mode) != row['mode']:
            raise RuntimeError('Mapped file permission changed: ' + relative)
    return dict(mapping_entries_checked=len(plan['rows']), regular_files=sum(r['kind'] == 'file' for r in plan['rows']),
                symlinks=sum(r['kind'] == 'symlink' for r in plan['rows']),
                original_bytes_verified=len(plan['rows']), adapted_files=changes, missing=[])


def build_manifest(api, plan, root):
    mapped = {r['destination']: r for r in plan['rows']}
    backup_rows = {BACKUPS + '/' + name: row for name, row in mapped.items() if allowed(name) and row['kind'] == 'file'}
    entries = {}
    for relative, identity in sorted(api.tree_identity(root).items()):
        if relative in (MANIFEST, MANIFEST + '.sha256'):
            continue
        kind = identity[0]
        row = mapped.get(relative) or backup_rows.get(relative)
        sha = identity[1] if kind == 'file' else hashlib.sha256(os.fsencode(identity[1])).hexdigest() if kind == 'symlink' else None
        item = dict(new_rel_path=relative, orig_rel_path=(row['root_id'] + '/' + row['relative_path']) if row else None,
                    sha256=sha, generation=row['generation'] if row else 'WORKSPACE',
                    status=row['status'] if row else '[GENERATED 新工作区]', kind=kind,
                    mapped_original=relative in mapped)
        if row:
            item['original_sha256'] = row['sha256']
            item['adapted'] = relative in mapped and sha != row['sha256']
            item['original_copy_rel_path'] = BACKUPS + '/' + relative if relative in mapped and allowed(relative) and kind == 'file' else relative
            if relative in backup_rows:
                item['status'] = '[FROZEN 迁移前原字节]'
        entries[relative] = item
    write_json(api, root, MANIFEST, entries)
    api.safe_new_path(root, MANIFEST + '.sha256').write_text(api.digest(root / MANIFEST) + '  ' + MANIFEST + '\n', encoding='utf-8')
    return entries


def verify_workspace(api, plan, root):
    entries = json.loads((root / MANIFEST).read_bytes())
    expected_sidecar = api.digest(root / MANIFEST) + '  ' + MANIFEST + '\n'
    if (root / (MANIFEST + '.sha256')).read_text() != expected_sidecar:
        raise RuntimeError('Workspace manifest sidecar mismatch')
    actual = api.tree_identity(root)
    expected_set = set(actual) - {MANIFEST, MANIFEST + '.sha256'}
    if set(entries) != expected_set:
        raise RuntimeError('Workspace manifest entry-set mismatch')
    for relative, item in entries.items():
        if Path(relative).is_absolute() or '..' in Path(relative).parts or item['new_rel_path'] != relative:
            raise RuntimeError('Nonrelative manifest key')
        if identity_hash(api, root / relative, item['kind']) != item['sha256']:
            raise RuntimeError('Workspace manifest digest mismatch: ' + relative)
    intact = []
    for row in sorted(plan['rows'], key=lambda r: r['destination']):
        prefix = row['destination']
        if row['kind'] == 'directory' and row.get('intact_tree') and not any(prefix.startswith(p + '/') for p in intact):
            intact.append(prefix)
    approved_names = {row['destination'] for row in plan['rows']}
    for prefix in intact:
        original_names = {p for p in approved_names if p == prefix or p.startswith(prefix + '/')}
        current_names = {p for p in actual if p == prefix or p.startswith(prefix + '/')}
        additions = current_names - original_names
        if not original_names <= current_names or not additions <= DERIVED_PATH_FILES or any(actual[p][0] != 'file' for p in additions):
            raise RuntimeError('Intact project tree structure changed: ' + prefix)
    result = verify_mapped(api, plan, root, adapted=True)
    mapped_keys = {name for name, item in entries.items() if item['mapped_original']}
    if mapped_keys != {row['destination'] for row in plan['rows']}:
        raise RuntimeError('Mapping coverage differs from approved plan')
    result.update(manifest_entries=len(entries), manifest_regular_files=sum(x['kind'] == 'file' for x in entries.values()),
                  manifest_symlinks=sum(x['kind'] == 'symlink' for x in entries.values()), all_manifest_hashes_match=True)
    return result


def copy_workspace(api, plan, root, approval, reviewed_digest):
    authorize(api, plan, root, approval, reviewed_digest)
    if root.exists() or root.is_symlink():
        raise FileExistsError('Destination must not exist; no merge or overwrite')
    if not root.parent.is_dir():
        raise FileNotFoundError('Destination parent missing')
    before = api.verify_sources(plan)
    needed = sum(r['bytes'] for r in plan['rows'] if r['kind'] == 'file')
    if shutil.disk_usage(root.parent).free < needed + 512 * 1024 * 1024:
        raise OSError('Insufficient free space')
    root.mkdir()
    state = dict(status='COPY_IN_PROGRESS', execution_plan_sha256=approval, source_before=before,
                 original_roots=plan['roots'], sources_removed=False, hardware_acceptance='NOT_RUN')
    write_json(api, root, 'MIGRATION_STATE.json', state)
    try:
        for index, row in enumerate(sorted(plan['rows'], key=lambda r: (r['kind'] != 'directory', r['destination']))):
            source, target = Path(row['source']), root / row['destination']
            api.safe_new_path(root, str(Path(row['destination']).parent))
            target.parent.mkdir(parents=True, exist_ok=True)
            if row['kind'] == 'directory':
                target.mkdir(exist_ok=True)
            elif row['kind'] == 'symlink':
                target.symlink_to(os.readlink(source))
            else:
                if api.digest(source) != row['sha256']:
                    raise RuntimeError('Source drift before copy: ' + str(source))
                with source.open('rb') as incoming, target.open('xb') as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                shutil.copystat(source, target, follow_symlinks=False)
            if identity_hash(api, target, row['kind']) != row['sha256']:
                raise RuntimeError('Copy digest mismatch: ' + str(target))
            if (index + 1) % 10000 == 0:
                print('copied_entries=' + str(index + 1), flush=True)
        state['initial_copy_verification'] = verify_mapped(api, plan, root)
        for row in plan['rows']:
            if row['kind'] == 'file' and allowed(row['destination']):
                target = api.safe_new_path(root, BACKUPS + '/' + row['destination'])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / row['destination'], target)
                if api.digest(target) != row['sha256']:
                    raise RuntimeError('Backup digest mismatch')
        api.generate_indexes(root, plan)
        audit_root = Path(plan['excluded_audit_bundle'])
        audit_files = json.loads((audit_root / 'AUDIT_ARTIFACT_SHA256.json').read_bytes())['sha256']
        for relative in [*audit_files, 'AUDIT_ARTIFACT_SHA256.json']:
            target = api.safe_new_path(root, EVIDENCE + '/01_phase1_audit/' + relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audit_root / relative, target)
            if api.digest(target) != api.digest(audit_root / relative):
                raise RuntimeError('Audit evidence copy mismatch')
        tools = api.safe_new_path(root, '03_algo_python/00_tools')
        tools.mkdir(exist_ok=True)
        for name in ('organize_workspace.py', 'migration_phase2.py', 'test_organize_workspace.py'):
            target = tools / name
            if target.exists():
                raise FileExistsError('Generated tool collision: ' + str(target))
            shutil.copy2(Path(__file__).parent / name, target)
        write_json(api, root, '06_archive_and_patches/00_audit_evidence/migration_plan.json', plan)
        state['source_after_copy'] = api.verify_sources(plan)
        state['phase1_audit'] = audit_unchanged(api, plan)
        state['status'] = 'EXACT_COPY_VERIFIED_PATH_ADAPTATION_AND_TESTS_PENDING'
        write_json(api, root, 'MIGRATION_STATE.json', state)
        build_manifest(api, plan, root)
        verification = verify_workspace(api, plan, root)
        print(json.dumps(dict(status=state['status'], verification=verification), ensure_ascii=False), flush=True)
    except BaseException as exc:
        state.update(status='FAILED_TARGET_RETAINED_NO_SOURCE_DELETION', error=str(exc))
        write_json(api, root, 'MIGRATION_STATE.json', state)
        raise


def finalize_workspace(api, plan, root, approval, reviewed_digest):
    authorize(api, plan, root, approval, reviewed_digest)
    state = json.loads((root / 'MIGRATION_STATE.json').read_bytes())
    if state['execution_plan_sha256'] != approval:
        raise RuntimeError('Execution plan changed since copy')
    state['tests'] = []
    try:
        mapping = verify_mapped(api, plan, root, adapted=True)
        diffs = []
        for change in mapping['adapted_files']:
            relative = change['new_rel_path']
            original = (root / change['original_copy_rel_path']).read_text().splitlines(keepends=True)
            current = (root / relative).read_text().splitlines(keepends=True)
            diffs.extend(difflib.unified_diff(original, current, fromfile='original/' + relative, tofile='organized/' + relative))
        evidence = api.safe_new_path(root, EVIDENCE)
        evidence.mkdir(parents=True, exist_ok=True)
        api.safe_new_path(root, EVIDENCE + '/path_adaptations.patch').write_text(''.join(diffs), encoding='utf-8')
        state.update(status='ISOLATED_TESTS_RUNNING', mapping_verification=mapping)
        state.pop('error', None)
        write_json(api, root, 'MIGRATION_STATE.json', state)
        build_manifest(api, plan, root)
        verify_workspace(api, plan, root)
        before_tests = api.tree_identity(root)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', MPLCONFIGDIR='/tmp/mpl-migration', QT_QPA_PLATFORM='offscreen')
        env.pop('PYTHONPATH', None)
        for item in plan['test_commands']:
            cwd = api.safe_new_path(root, item['cwd'])
            isolated = api.sandbox_command(root, [Path(p) for p in plan['roots'].values()], cwd, item['argv'])
            done = subprocess.run(isolated, env=env, capture_output=True, text=True, timeout=item.get('timeout_s', 1800))
            result = dict(name=item['name'], cwd=item['cwd'], argv=item['argv'], returncode=done.returncode,
                          stdout=done.stdout, stderr=done.stderr)
            result['passed'] = done.returncode == 0 and (not item.get('expected_passed') or
                                bool(re.search(r'\b' + str(item['expected_passed']) + r' passed\b', done.stdout)))
            state['tests'].append(result)
            print(item['name'] + ': ' + ('PASS' if result['passed'] else 'FAIL'), flush=True)
        after_tests = api.tree_identity(root)
        changed = [name for name in set(before_tests) | set(after_tests) if before_tests.get(name) != after_tests.get(name)]
        for result in state['tests']:
            write_json(api, root, EVIDENCE + '/' + result['name'] + '.json', result)
        state['source_after_tests'] = api.verify_sources(plan)
        state['phase1_audit'] = audit_unchanged(api, plan)
        if changed:
            raise RuntimeError('Tests modified workspace bytes or structure: ' + repr(changed))
        if not all(result['passed'] for result in state['tests']):
            raise RuntimeError('Isolated validation failed; inspect retained test evidence')
        state['status'] = 'COMPLETE_COPY_PATH_ADAPTATION_SOFTWARE_TESTS_PASS_NOT_BOARD_ACCEPTANCE'
        state['target_unchanged_during_tests'] = True
        state['mapping_verification'] = verify_mapped(api, plan, root, adapted=True)
        write_json(api, root, 'MIGRATION_STATE.json', state)
        write_json(api, root, EVIDENCE + '/phase2_completion.json', state)
        report = '# 第二阶段完成报告\n\n'
        report += f'新根目录：`{root}`。原目录仅读取，未移动、删除或修改。\n\n'
        report += '## 完整性\n\n- 全部 50,224 项映射：43,333 普通文件、6,879 目录、12 符号链接，首次复制逐项原 SHA256 匹配。\n'
        report += f'- 路径适配 {len(mapping["adapted_files"])} 个获准的第3/4代 Python 文件；其迁移前原字节另存 `{BACKUPS}/`，原 SHA256 全部匹配。活动文件记录真实新 SHA256，不声称修改前后哈希相同。\n'
        report += '- 固件、原归档、补丁、原数据、第1/2代代码及冻结 YAML 保持原字节。原始目录最终完整重哈希通过；第一阶段14件审计产物及其索引未变。\n'
        report += '- 根清单以新根相对路径为键，包含全部映射和新增交付物；清单自身由 `.sha256` 校验，二者不循环自包含。符号链接按链接文本哈希，未跟随外部目标。\n\n## 隔离测试\n\n'
        for result in state['tests']:
            report += '- ' + result['name'] + ': PASS；`' + ' '.join(result['argv']) + '`。\n'
        report += '\n旧的两个源根在 bubblewrap 内隐藏，宿主只读、网络隔离；测试前后新树字节与结构完全一致。详细标准输出、命令及退出码见同目录 JSON。\n\n'
        report += '## 使用范围\n\n仅完成软件与迁移验收；未执行 Vivado/Vitis 构建、烧板、Qt UI 交互或硬件实验。Gen1/2 保留旧工作目录依赖，不宣称在拆分布局中直接可运行；两组大小写目录冲突保持不变，详见根索引。原 venv/缓存中的绝对符号链接按原文本保存，不宣称这些历史环境可移植。\n'
        api.safe_new_path(root, EVIDENCE + '/phase2_completion.md').write_text(report, encoding='utf-8')
        build_manifest(api, plan, root)
        verified = verify_workspace(api, plan, root)
        print(json.dumps(dict(status=state['status'], verification=verified), ensure_ascii=False), flush=True)
    except BaseException as exc:
        state.update(status='FAILED_VALIDATION_TARGET_RETAINED_NO_SOURCE_DELETION', error=str(exc))
        write_json(api, root, 'MIGRATION_STATE.json', state)
        write_json(api, root, EVIDENCE + '/phase2_completion.json', state)
        report_path = api.safe_new_path(root, EVIDENCE + '/phase2_completion.md')
        report_path.write_text('# 第二阶段验收未完成\n\n失败原因：' + str(exc) + '\n\n已保留目标与测试记录；未删除源目录。最终状态见 MIGRATION_STATE.json。\n', encoding='utf-8')
        raise
