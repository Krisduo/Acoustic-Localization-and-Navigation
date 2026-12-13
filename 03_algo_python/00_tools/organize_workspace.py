#!/usr/bin/env python3
"""只读盘点与经批准的新工作区复制；原文件永不移动、改写或删除。"""
from __future__ import annotations

import argparse
import ast
import collections
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys

ROOTS = {
    'jrj': Path('/home/xyhi/jrj'),
    'stage_delivery': Path('/home/xyhi/Documents/Qoder/2026-12-04/2f5cc53c'),
}
BUNDLE = Path(__file__).resolve().parents[2]
EVIDENCE = BUNDLE / '06_archive_and_patches/00_audit_evidence'
DEFAULT_DESTINATION = Path('/home/xyhi/jrj_organized')
TOPS = {
    '01_lower_firmware_ps_pl': 'PS/PL、UWB 固件；完整工程是不可拆分单元。',
    '02_upper_host_pc': 'Qt 上位机与 PC 串口采集入口。',
    '03_algo_python': '第1至第4代算法、回放、审计及整理工具。',
    '04_data_and_schemas': '协议、标定、历史原始/派生数据与合成输入，严格区分证据等级。',
    '05_results_and_figures': '按代际存放可追溯的结果、统计与图表。',
    '06_archive_and_patches': '冻结快照、补丁、报告、环境原件与旁支；不删除重复件。',
}
GEN1 = '03_algo_python/01_gen1_legacy_wls'
GEN2 = '03_algo_python/02_gen2_rh0_v0_to_v02'
GEN3 = '03_algo_python/03_gen3_exp1_log_auditor'
GEN4 = '03_algo_python/04_gen4_v1_hierarchical_mst'
ARCH = '06_archive_and_patches'
DATA = '04_data_and_schemas'
RESULTS = '05_results_and_figures'
RH = 'system/PaperB_RH0_Development'
V1 = RH + '/v1_hierarchical'
SIM = 'GCC-PHAT_SRP-PHAT_simulation'
STATUS = {'ACTIVE': '[ACTIVE 主线]', 'LEGACY': '[LEGACY 历史]', 'FROZEN': '[FROZEN 冻结]', 'OUTPUT': '[OUTPUT 产物]'}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def under(path, root):
    return path == root or root in path.parents


def match(rel, prefix):
    return rel == prefix or rel.startswith(prefix + '/')


def route(root_id, rel):
    p = PurePosixPath(rel)
    name, ext = p.name, p.suffix.lower()
    def mapped(prefix, destination, generation, status, reason, intact=False):
        suffix = rel[len(prefix):].lstrip('/') if prefix else rel
        if destination.startswith('01_lower_firmware_ps_pl/') and status != 'FROZEN':
            if ext in {'.o', '.obj', '.elf', '.bit', '.bin', '.dcp', '.rpt', '.log', '.jou', '.png', '.pdf', '.xsa', '.pyc', '.wdb', '.ltx', '.exe', '.dll', '.a'} or any(part in {'build', 'output', 'Debug', '.cache', '.Xil', '__pycache__'} or part.endswith(('.runs', '.cache', '.gen')) for part in p.parts):
                status = 'OUTPUT'
                reason += '；工程内构建/展示产物原位随包保留，不冒充源码或重新构建证据'
            if prefix == 'system/system_mobile_positioning' and (suffix.startswith('tools/exp_') or suffix.startswith('tests/test_exp_') or suffix.startswith('tests/run_exp_')):
                generation = 'G3'
        return dict(destination=str(PurePosixPath(destination) / suffix) if suffix else destination,
                    generation=generation, status=STATUS[status], reason=reason, intact_tree=intact)
    if root_id == 'stage_delivery':
        if match(rel, 'experiment1_before'):
            return mapped('experiment1_before', ARCH + '/01_frozen_snapshots/02_gen3_before_patch', 'G3', 'FROZEN', 'Stage A/B 修改前备份，内部完整保留', True)
        if match(rel, 'rtl_test_tools'):
            return mapped('rtl_test_tools', ARCH + '/05_environments_and_caches/01_stage_rtl_tools', 'G3', 'LEGACY', '独立 Icarus 工具原件，不冒充项目源码', True)
        return mapped('', ARCH + '/02_stage_a_b_patches/01_delivery', 'G3', 'FROZEN', '独立补丁、交付清单、软件回归或构建预检；不是板级验收')
    if rel == 'system':
        return mapped('system', ARCH + '/06_source_containers/01_system', 'MIXED', 'LEGACY', '拆分容器；各子项以独立映射为准')
    atomic = [
        ('system/system_mobile_positioning', '01_lower_firmware_ps_pl/01_active_mobile_positioning', 'G1→G3', 'ACTIVE', '主线整体工程；vitis/vivado/tools/tests 均不拆分；Python审计器另设导航入口'),
        ('system/system_fixed_positioning', '01_lower_firmware_ps_pl/03_fixed_positioning_reference', 'G1/PARALLEL', 'LEGACY', '固定节点完整工程；LEGACY表示非本轮主线，不能推断已停用'),
        ('system/system_wave_capture', '01_lower_firmware_ps_pl/04_wave_capture_reference', 'G1→G3/PARALLEL', 'LEGACY', '波形采集完整工程；用途与移动主线分离，编译未经验证'),
        ('system/UWB Project', '01_lower_firmware_ps_pl/05_uwb_reference', 'PARALLEL', 'LEGACY', 'UWB 并行完整工程；不强行归入 Health 代际'),
        (RH + '/V02_Archive_Freeze', ARCH + '/01_frozen_snapshots/01_gen2_v02', 'G2', 'FROZEN', '冻结包完整保留，结果/配置/中文内部路径也不抽走'),
        (V1 + '/baseline_snapshot', ARCH + '/01_frozen_snapshots/03_gen4_pre_watchdog', 'G4', 'FROZEN', '看门狗前源码及绝对路径哈希证据原封保留'),
        ('system/PaperB_SiteB_Acquisition_Development/node', '01_lower_firmware_ps_pl/06_siteb_usw3_candidate', 'G2→G3', 'LEGACY', 'SiteB USW3 候选源码，不等于 EXL1 当前主线；内部路径保留'),
        (SIM + '/code/embedded_ultrasonic_locator', '01_lower_firmware_ps_pl/02_legacy_sim_and_copies/01_embedded_ultrasonic_locator', 'G1', 'LEGACY', '仿真工程嵌入式参考副本，保留Makefile/inc/src/tests结构'),
    ]
    for prefix, destination, generation, status, reason in atomic:
        if match(rel, prefix):
            return mapped(prefix, destination, generation, status, reason, True)
    if match(rel, 'carla_vehicle_state_project') or match(rel, 'learning'):
        prefix = p.parts[0]
        destination = '01_carla_vehicle_state' if prefix.startswith('carla') else '02_learning_scratch'
        return mapped(prefix, ARCH + '/04_parallel_projects/' + destination, 'PARALLEL/UNDETERMINED', 'LEGACY', '独立项目/学习草稿，非四代Health主线；整树保留包括虚拟环境', True)
    if match(rel, '实验安排'):
        return mapped('实验安排', ARCH + '/03_reports_and_reviews/01_experiment_plans', 'CROSS_GENERATION', 'LEGACY', '实验安排文档，不能从后缀推断实验已完成', True)
    for prefix, copy_id in [('system/Indoor_Localization_Organized_20261027/Indoor_Localization_Organized', '01_system_copy'), ('Indoor_Localization_Organized_20261027/Indoor_Localization_Organized', '02_peer_copy')]:
        if match(rel, prefix):
            suffix = rel[len(prefix):].lstrip('/')
            if match(suffix, 'E90_Figures_And_Analysis'):
                return mapped(prefix + '/E90_Figures_And_Analysis', RESULTS + '/00_gen1_and_transition_figures/01_organized_archive/' + copy_id, 'G1→G2/TRANSITION', 'OUTPUT', '已有归档中的E90分析图，非原始测量；两份副本分别保留', True)
            if match(suffix, 'E00_Static_Session_Metadata'):
                return mapped(prefix + '/E00_Static_Session_Metadata', DATA + '/02_calibration_and_maps/01_session_notes/' + copy_id, 'G1→G2', 'FROZEN', '声学坐标/GT与现场备注原件，不能当已独立验证标定', True)
            if match(suffix, 'E99_Project_Reference'):
                return mapped(prefix + '/E99_Project_Reference', DATA + '/01_schemas_and_protocols/02_historical_references/' + copy_id, 'G2/SPEC', 'FROZEN', 'RH0规格及项目参考，规格不代表已实现或验收', True)
            return mapped(prefix, DATA + '/03_raw_sessions_historical/01_organized_archive/' + copy_id, 'G1→G2/SHARED_G4', 'FROZEN', '历史原始/分段/累计前缀和派生数据按原树留存；不可合并为新实验', True)
    if 'Indoor_Localization_Organized_20261027' in p.parts:
        return mapped('', ARCH + '/06_source_containers/02_organized_archive_containers', 'G1→G2', 'LEGACY', '已拆分的外层归档目录；子项有逐条映射')
    if match(rel, V1):
        suffix = rel[len(V1):].lstrip('/')
        if match(suffix, 'results'):
            return mapped(V1 + '/results', RESULTS + '/02_gen4_mst_ablation_outputs/01_formal_results', 'G4', 'OUTPUT', '原结果字节冻结；保留每轮的manifest/config及合成标记', True)
        if match(suffix, 'diagnostics/stage_a_synthetic_input'):
            return mapped(V1 + '/diagnostics/stage_a_synthetic_input', DATA + '/05_synthetic_fixtures/01_gen4_stage_a', 'G4', 'OUTPUT', '明确合成软件输入，绝不放入实机session类别', True)
        if match(suffix, 'diagnostics'):
            return mapped(V1 + '/diagnostics', RESULTS + '/02_gen4_mst_ablation_outputs/02_failure_diagnostics', 'G4', 'OUTPUT', '第4代失效诊断，不是原始采集', True)
        if '__pycache__' in p.parts or '.pytest_cache' in p.parts:
            return mapped(V1, ARCH + '/05_environments_and_caches/02_gen4', 'G4', 'OUTPUT', '缓存仍保留，不能计作测试源代码', True)
        state = 'FROZEN' if name in {'config.yaml', 'protected_manifest.json', 'delivery_manifest.json', 'delivery_report.md'} else 'ACTIVE'
        return mapped(V1, GEN4 + '/v1_hierarchical', 'G4', state, '保留Python包名及内部相对导入；外部路径依赖另列阻断项', True)
    if match(rel, RH):
        suffix = rel[len(RH):].lstrip('/')
        data_names = {'frames_complete.csv', 'frames_incomplete.csv', 'frame_builder_summary.json'}
        if name in data_names and '/' not in suffix:
            return mapped(RH, DATA + '/03_raw_sessions_historical/02_reconstructed_1505_candidates', 'G2/SHARED_G4', 'FROZEN', '历史重建候选帧/组帧摘要，非新采设备完整调度')
        if name in {'calibration.json', 'range_health_dev.yaml', 'range_health_v0_1.yaml', 'M4_LOO校准参数.json'}:
            return mapped(RH, DATA + '/02_calibration_and_maps/02_gen2_development', 'G2', 'FROZEN', '开发标定/参数原件，禁止迁移中调参')
        if ext in {'.csv', '.png', '.pdf', '.json'} and 'tests' not in p.parts:
            return mapped(RH, RESULTS + '/01_gen2_legacy_plots/01_rh0', 'G2', 'OUTPUT', '第2代统计、诊断或哈希证据，具体角色由文件名和原路径追溯', True)
        if ext in {'.md', '.txt'} and name != 'requirements.txt':
            return mapped(RH, ARCH + '/03_reports_and_reviews/02_gen2_rh0', 'G2', 'LEGACY', '第2代报告、复现说明及清单，保留失败候选结论', True)
        if '__pycache__' in p.parts or '.pytest_cache' in p.parts:
            return mapped(RH, ARCH + '/05_environments_and_caches/03_gen2', 'G2', 'OUTPUT', 'Python缓存原件保留', True)
        return mapped(RH, GEN2 + '/01_rh0_development', 'G2', 'LEGACY', 'v0/v0.1/v0.2同一代内部演进；replay_core是本代共享WLS而非擅自移为gen1', True)
    if match(rel, 'system/PaperB_Source_Data_Audit'):
        prefix = 'system/PaperB_Source_Data_Audit'
        if ext in {'.py', '.ipynb'}:
            return mapped(prefix, GEN2 + '/02_source_data_auditor', 'G1→G2/TRANSITION', 'LEGACY', 'Health实现前的真实数据/归档审计入口，不是EXL1审计')
        return mapped(prefix, ARCH + '/03_reports_and_reviews/03_source_data_audit', 'G1→G2/TRANSITION', 'OUTPUT', '真实数据预审与来源证据，不属于设备CRC审计', True)
    if match(rel, 'system/PaperB_SiteB_Acquisition_Development'):
        prefix = 'system/PaperB_SiteB_Acquisition_Development'
        suffix = rel[len(prefix):].lstrip('/')
        if match(suffix, 'host'):
            return mapped(prefix + '/host', '02_upper_host_pc/02_siteb_usw3_candidate', 'G2→G3', 'LEGACY', 'SiteB Qt候选分支，勿覆盖现有上位机', True)
        if match(suffix, 'evidence'):
            return mapped(prefix + '/evidence', DATA + '/05_synthetic_fixtures/02_siteb_usw3', 'G2→G3', 'OUTPUT', 'SYNTHETIC_USW3软件证据，不是新采实机', True)
        if match(suffix, 'config'):
            return mapped(prefix + '/config', DATA + '/02_calibration_and_maps/03_siteb_templates', 'G2→G3', 'LEGACY', 'SiteB配置模板，不代表真实设备参数', True)
        if match(suffix, 'tools') or match(suffix, 'tests'):
            return mapped(prefix, GEN3 + '/02_siteb_usw3_transition', 'G2→G3', 'LEGACY', 'USW3过渡审计/台架测试，路径依赖待适配', True)
        return mapped(prefix, ARCH + '/03_reports_and_reviews/04_siteb_usw3', 'G2→G3', 'LEGACY', 'SiteB候选协议、测试报告和哈希清单', True)
    if match(rel, 'system/host_app'):
        prefix = 'system/host_app'
        suffix = rel[len(prefix):].lstrip('/')
        if match(suffix, 'TimeSlotSystem'):
            return mapped(prefix + '/TimeSlotSystem', '02_upper_host_pc/03_timeslot_reference', 'G1/PARALLEL', 'LEGACY', 'Windows C++ TCP/UDP网关，Winsock/ws2_32证实PC端；部署状态未证实', True)
        if '/p03_test_artifacts' in '/' + suffix or '/build-tests-usw2/p03_logs' in '/' + suffix:
            return mapped(prefix, DATA + '/05_synthetic_fixtures/03_qt_regression', 'G2→G3', 'OUTPUT', 'Qt软件回归日志，合成标签不改写', True)
        if '/p03_logs' in '/' + suffix:
            return mapped(prefix, DATA + '/03_raw_sessions_historical/03_qt_p03_unverified', 'G2→G3', 'LEGACY', 'P03日志来源/实采完整性待核实；不伪称未来实验新采', True)
        if any(part.startswith('build-') for part in p.parts):
            return mapped(prefix, ARCH + '/05_environments_and_caches/04_qt_builds', 'G2→G3', 'OUTPUT', 'Qt构建产物保留，不宣称跨路径可用', True)
        return mapped(prefix, '02_upper_host_pc/01_qt_host', 'G1→G3', 'ACTIVE', 'Qt源码/协议/P03-E2审计入口保留内部结构', True)
    if match(rel, 'system/waveform_analysis_outputs'):
        return mapped('system/waveform_analysis_outputs', RESULTS + '/00_gen1_and_transition_figures/02_waveform_analysis', 'G1→G3/TRANSITION', 'OUTPUT', '波形TOF/方法对照产物，不是Health第4代结果', True)
    if rel.startswith('system/waveform_') and ext == '.py':
        return mapped('system', GEN1 + '/03_waveform_diagnostics', 'G1→G3/TRANSITION', 'LEGACY', '波形离线诊断；硬编码Windows输入路径需显式适配')
    if rel == 'system/WAVE_STREAM_USW2.md':
        return mapped('system', DATA + '/01_schemas_and_protocols/01_usw2', 'G2→G3', 'LEGACY', 'USW2协议参考，不等同EXL1')
    if rel == 'system/CHAT_HANDOFF_P03_2026-10-15.md':
        return mapped('system', ARCH + '/03_reports_and_reviews/05_p03_handoff', 'G2→G3', 'LEGACY', 'P03历史交接证据')
    if match(rel, SIM):
        suffix = rel[len(SIM):].lstrip('/')
        for part in ('.venv', '.cache', '.playwright-browsers', '.git', '.agents', '.codex', '.vscode'):
            if match(suffix, part):
                return mapped(SIM, ARCH + '/05_environments_and_caches/05_simulation', 'G1/PARALLEL', 'LEGACY', '环境/工具原件全量保留，虚拟环境与浏览器不是项目算法', True)
        for source, destination in [('code/real_data_replay', GEN1 + '/01_real_data_replay'), ('code/acoustic_simulation', GEN1 + '/02_acoustic_simulation'), ('code/dynamic_cart_simulation', GEN1 + '/04_dynamic_cart_parallel'), ('code/maintenance', GEN1 + '/05_report_maintenance')]:
            if match(suffix, source):
                return mapped(SIM + '/' + source, destination, 'G1/PARALLEL' if 'dynamic_cart' in source else 'G1', 'LEGACY', '早期/并行仿真或回放入口；内含EKF不能概括为纯WLS，factor_sweeps是因素扫描不是因子图', True)
        if match(suffix, 'results') or match(suffix, 'reports'):
            first = suffix.split('/')[0]
            return mapped(SIM + '/' + first, RESULTS + '/00_gen1_and_transition_figures/' + ('03_simulation_runs' if first == 'results' else '04_simulation_reports'), 'G1/PARALLEL', 'OUTPUT', '仿真/早期回放结果及汇报产物，保留逐run原名', True)
        if match(suffix, 'experiments'):
            if ext == '.py':
                return mapped(SIM, GEN1 + '/06_data_conversion', 'G1', 'LEGACY', '早期硬件日志转回放CSV脚本；路径依赖需复核', True)
            if '/templates/' in '/' + suffix or '/examples/' in '/' + suffix:
                return mapped(SIM + '/experiments', DATA + '/01_schemas_and_protocols/03_gen1_templates', 'G1', 'LEGACY', '模板/示例，不可当实测session', True)
            return mapped(SIM + '/experiments', DATA + '/03_raw_sessions_historical/04_gen1_replay_inputs', 'G1', 'LEGACY', '旧回放输入含派生CSV与metadata，按原树保留', True)
        if match(suffix, 'documents'):
            return mapped(SIM + '/documents', ARCH + '/03_reports_and_reviews/06_simulation_history', 'G1/PARALLEL', 'LEGACY', '旧设计、问题审查、实验计划与命名索引', True)
        for source, destination in [('2026.9.4华理声学静态实验数据', '05_20260904_static_original'), ('两次对比数据', '06_two_run_comparison'), ('声学定位新一轮CSV', '07_followup_csv_unverified')]:
            if match(suffix, source):
                return mapped(SIM + '/' + source, DATA + '/03_raw_sessions_historical/' + destination, 'G1→G2', 'LEGACY', '旧实测/对照输入，未重新认证采集边界或GT', True)
        return mapped(SIM, ARCH + '/03_reports_and_reviews/07_simulation_root', 'G1/PARALLEL', 'LEGACY', '仿真根README/交接/依赖/规则原件，仅作为归档材料', True)
    if '__pycache__' in p.parts or '.pytest_cache' in p.parts:
        return mapped('', ARCH + '/05_environments_and_caches/06_misc', 'UNDETERMINED', 'OUTPUT', '缓存不丢弃，保留原路径', True)
    return mapped('', ARCH + '/08_unclassified_review', 'UNDETERMINED', 'LEGACY', '未匹配人工规则：必须在执行前确认，禁止臆测代际', True)


def scan(roots, excluded):
    rows, errors = [], []
    for root_id, root in roots.items():
        def error(exc):
            errors.append(str(exc))
        for base, dirs, files in os.walk(root, followlinks=False, onerror=error):
            dirs.sort(); files.sort()
            dirs[:] = [d for d in dirs if not any(under(Path(base) / d, e) for e in excluded)]
            for name in dirs + files:
                path = Path(base) / name
                if any(under(path, e) for e in excluded):
                    continue
                try:
                    before = path.lstat()
                    row = dict(root_id=root_id, source=str(path), relative_path=str(path.relative_to(root)),
                               bytes=before.st_size, mtime_ns=before.st_mtime_ns, mode=stat.S_IMODE(before.st_mode))
                    if stat.S_ISREG(before.st_mode):
                        row.update(kind='file', sha256=digest(path), link_target=None)
                    elif stat.S_ISLNK(before.st_mode):
                        target = os.readlink(path)
                        row.update(kind='symlink', sha256=hashlib.sha256(os.fsencode(target)).hexdigest(), link_target=target)
                    elif stat.S_ISDIR(before.st_mode):
                        row.update(kind='directory', sha256=None, link_target=None)
                    else:
                        raise ValueError('Unsupported special file: ' + str(path))
                    after = path.lstat()
                    if (before.st_dev, before.st_ino, before.st_mode, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_mode, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                        raise ValueError('Source changed while hashing: ' + str(path))
                    row.update(route(root_id, row['relative_path']))
                    rows.append(row)
                except (OSError, ValueError) as exc:
                    errors.append(str(exc))
    if errors:
        raise RuntimeError('Inventory incomplete; STOP:\n' + '\n'.join(errors))
    return sorted(rows, key=lambda r: (r['root_id'], r['relative_path']))


def conflicts(rows):
    problems, exact, folded = [], {}, {}
    for row in rows:
        dest = row['destination']
        parts = PurePosixPath(dest).parts
        if not parts or str(PurePosixPath(dest)) != dest or PurePosixPath(dest).is_absolute() or '..' in parts or parts[0] not in TOPS:
            problems.append('Unsafe destination: ' + dest)
        previous = exact.get(dest)
        if previous and not (previous['kind'] == row['kind'] == 'directory'):
            problems.append('Exact collision: ' + dest)
        exact[dest] = row
        key = dest.casefold()
        if key in folded and folded[key] != dest:
            problems.append('Case-fold collision (Linux can retain, Windows cannot): ' + folded[key] + ' <> ' + dest)
        folded[key] = dest
    for dest in exact:
        for parent in PurePosixPath(dest).parents:
            if str(parent) in exact and exact[str(parent)]['kind'] != 'directory':
                problems.append('Non-directory parent: ' + str(parent))
    return sorted(set(problems))


def protected_check(rows):
    lookup = {row['source']: row for row in rows}
    base = ROOTS['jrj'] / V1
    manifests = [base / 'protected_manifest.json', base / 'baseline_snapshot/preserved_sha256.json']
    result = []
    for path in manifests:
        registered = json.loads(path.read_text())
        changed = [name for name, expected in registered.items() if lookup.get(name, {}).get('sha256') != expected]
        result.append(dict(manifest=str(path), checked=len(registered), changed=changed))
    freeze = ROOTS['jrj'] / RH / 'V02_Archive_Freeze'
    path = freeze / '文件SHA256清单.csv'
    with path.open(encoding='utf-8-sig', newline='') as stream:
        registered = list(csv.DictReader(stream))
    changed = [r['path'] for r in registered if lookup.get(str(freeze / r['path']), {}).get('sha256') != r['sha256']]
    result.append(dict(manifest=str(path), checked=len(registered), changed=changed))
    return result


def reference_evidence(rows):
    refs, imports, parse_errors = [], [], []
    skipped = {'.venv', '.cache', '.playwright-browsers', '__pycache__', '.pytest_cache', '.Xil', 'node_modules'}
    pattern = re.compile(r'__file__|sys\.path|\.parents\[|/home/|[A-Za-z]:[/\\]|\$PPRDIR|\$PSRCDIR')
    suffixes = {'.py', '.sh', '.xpr', '.bd', '.cmake', '.pro', '.tcl', '.yaml', '.yml'}
    for row in rows:
        p = Path(row['source'])
        selected = p.suffix in suffixes or p.name in {'CMakeLists.txt', 'vitis-comp.json', 'compile_commands.json'}
        if row['kind'] != 'file' or not selected or set(p.parts) & skipped or row['bytes'] > 8 * 1024 * 1024:
            continue
        text = p.read_text(encoding='utf-8', errors='replace')
        for number, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                refs.append(dict(source=str(p), line=number, text=line[:1000], evidence='static_candidate_not_runtime_proof'))
        if p.suffix == '.py':
            try:
                tree = ast.parse(text, filename=str(p))
            except (SyntaxError, ValueError) as exc:
                parse_errors.append(dict(source=str(p), error=str(exc)))
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(dict(source=str(p), line=node.lineno, module=alias.name, kind='import'))
                elif isinstance(node, ast.ImportFrom):
                    imports.append(dict(source=str(p), line=node.lineno, module='.' * node.level + (node.module or ''), kind='from'))
    return dict(path_references=refs, imports=imports, parse_errors=parse_errors,
                scope='项目文本静态候选；不导入代码，不遍历venv/浏览器/cache；库存与哈希仍覆盖全部')


def git_evidence(rows):
    roots = sorted({str(Path(r['source']).parent) for r in rows if Path(r['source']).name == '.git'})
    result = []
    for root in roots:
        commands = {}
        for name, argv in [('head', ['rev-parse', '--show-toplevel', '--verify', 'HEAD']), ('log', ['log', '-5', '--format=%H|%aI|%cI|%s'])]:
            done = subprocess.run(['git', '--no-optional-locks', '-C', root, *argv], capture_output=True, text=True, timeout=30)
            commands[name] = dict(returncode=done.returncode, stdout=done.stdout, stderr=done.stderr)
        result.append(dict(root=root, commands=commands))
    return result


def write_csv(path, fields, rows):
    with path.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader(); writer.writerows(rows)


def create_plan(rows, destination):
    return dict(schema_version=1, phase='AUDIT_ONLY_AWAITING_CONFIRMATION', roots={k: str(v) for k, v in ROOTS.items()},
                excluded_audit_bundle=str(BUNDLE), destination=str(destination),
                generated_utc=datetime.now(timezone.utc).isoformat(), rows=rows,
                policy=dict(action='COPY_ONLY', source_mutation=False, follow_symlinks=False, deduplicate=False,
                            source_hash='SHA256_BYTES', symlink_hash='SHA256_LINK_TEXT_NOT_TARGET', directory_hash=None,
                            naming='新增功能目录NN_english_snake_case；完整工程、冻结包和现有Python包内部原名原样保留',
                            import_changes='禁止盲目改写；包内导入保留，路径适配须新审核方案且不得修改冻结原件'),
                blocking_issues=[
                    '尚未获得第二阶段确认；先审阅完整映射，再针对批准的方案解除此项。',
                    'v1 run_session.py:21依赖旧固件兄弟路径；replay.py:74-79的冻结manifest含绝对源路径，必须建立目标独立验证而不能继续依赖旧源。',
                    'v1 tests/test_watchdog.py:242-246依赖父目录数据和本地results；诊断依赖baseline_snapshot；拆分后的运行时路径适配未执行。',
                    'gen2/v0_1/v0_2、SiteB工具、gen1仿真脚本存在父目录/绝对路径依赖；兼容映射或经过批准的派生工作副本补丁待确认。',
                    '旧Windows路径、Vitis生成绝对路径及外部ZIP/硬件工具不可仅凭哈希宣称可用；板级编译验证不在第一阶段。',
                    '迁移后所有第一方pytest套件尚未在隔离目标验证，旧expected-failure须单列，不能伪称100%全部通过。',
                ], approved_derived_edits=[], test_commands=[], navigation={
                    '02_upper_host_pc/04_exp1_serial_capture': 'G3 ACTIVE开发入口：唯一原件为01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py；PC采集及离线EXL1解码，不启动真实串口。',
                    GEN3 + '/01_exl1_entrypoints': 'G3 ACTIVE审计入口：01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py及其tests/test_exp_*.py；不抽离工程、不建立第二份实现。',
                    DATA + '/04_raw_sessions_exp1_to_exp5': '未来真实实验①～⑤Session预留目录，当前无新增已验收实机日志，无可执行入口；SYNTHETIC输入存05_synthetic_fixtures。',
                    DATA + '/01_schemas_and_protocols/04_exl1_reference': 'G3协议原件在01_lower_firmware_ps_pl/01_active_mobile_positioning/vitis/Node/inc/exp_log.h；配套说明见06_archive_and_patches/02_stage_a_b_patches/01_delivery/experiment1_delivery.txt。',
                    DATA + '/02_calibration_and_maps/04_gen4_frozen_config': 'G4 FROZEN参数唯一原件在03_algo_python/04_gen4_v1_hierarchical_mst/v1_hierarchical/config.yaml；配置位置保留，不复制出易失同步的第二份。',
                })


def audit(destination):
    if (EVIDENCE / 'migration_plan.json').exists():
        raise FileExistsError('审计产物已存在；禁止覆盖。使用 --dry-run --plan 复核。')
    rows = scan(ROOTS, [BUNDLE])
    checks = protected_check(rows)
    issues = conflicts(rows)
    evidence = reference_evidence(rows)
    groups = collections.defaultdict(list)
    for row in rows:
        if row['kind'] == 'file':
            groups[row['sha256']].append(row['source'])
    duplicates = [dict(sha256=sha, paths=paths) for sha, paths in sorted(groups.items()) if len(paths) > 1]
    plan = create_plan(rows, destination)
    exact = [x for x in issues if not x.startswith('Case-fold')]
    if exact:
        plan['blocking_issues'].extend(exact)
    if any(c['changed'] for c in checks):
        raise RuntimeError('Protected hash differs; STOP: ' + json.dumps(checks, ensure_ascii=False))
    summary = dict(roots=plan['roots'], entries=len(rows), kinds=dict(collections.Counter(r['kind'] for r in rows)),
                   bytes=sum(r['bytes'] for r in rows if r['kind'] == 'file'),
                   by_module=dict(collections.Counter(r['destination'].split('/')[0] for r in rows)),
                   by_generation=dict(collections.Counter(r['generation'] for r in rows)),
                   unclassified=[r['source'] for r in rows if '/08_unclassified_review' in r['destination']],
                   duplicate_groups=len(duplicates), duplicate_files=sum(len(g['paths']) for g in duplicates),
                   conflicts=issues, protected_checks=checks, git=git_evidence(rows),
                   source_scan_errors=[], excluded=[str(BUNDLE)],
                   excluded_reason='仅排除本次新建审计产物，防止自引用；源环境、缓存、隐藏文件均在库存',
                   mtime_note='纳秒mtime原值及UTC展示仅是文件系统观察，不等于开发/实采/版本发布日期')
    for name, value in [('migration_plan.json', plan), ('inventory_summary.json', summary), ('dependency_evidence.json', evidence), ('duplicate_content_groups.json', duplicates)]:
        (EVIDENCE / name).write_bytes(json_bytes(value))
    write_csv(EVIDENCE / 'file_migration_map.csv', ['root_id', 'source', 'destination', 'kind', 'generation', 'status', 'bytes', 'mtime_ns', 'mode', 'sha256', 'link_target', 'intact_tree', 'reason'], rows)
    hashes = {r['source']: dict(sha256=r['sha256'], kind=r['kind'], destination=r['destination'], bytes=r['bytes'], mtime_ns=r['mtime_ns'], link_target=r['link_target']) for r in rows}
    (BUNDLE / 'WORKSPACE_HASH_MANIFEST.json').write_bytes(json_bytes(dict(scope='SOURCE_BASELINE_NOT_EXECUTED', roots=plan['roots'], manifest_self_excluded=True, entries=hashes)))
    with (EVIDENCE / 'full_mapping_appendix.md').open('x', encoding='utf-8') as stream:
        stream.write('# 全量逐文件/目录映射附录\n\n目标路径均相对拟议新根；目录行是容器位置，子文件精确行优先，不表示递归复制该目录。原始文件名、原始内部包/冻结/工程路径保留。\n\n')
        for top in TOPS:
            stream.write('\n## ' + top + '\n\n| 原路径 | 目标相对路径 | 类型 | 代际 | 状态 | SHA256 |\n|---|---|---|---|---|---|\n')
            for r in rows:
                if r['destination'].split('/')[0] == top:
                    cells = [r['source'], r['destination'], r['kind'], r['generation'], r['status'], r['sha256'] or '目录：无字节哈希']
                    stream.write('| ' + ' | '.join(str(c).replace('|', '\\|').replace('\n', '<br>') for c in cells) + ' |\n')
    print(json.dumps({k: v for k, v in summary.items() if k not in {'git', 'conflicts', 'unclassified'}}, ensure_ascii=False, indent=2))
    print('Exact conflicts:', len(exact), 'Case-fold warnings:', len(issues) - len(exact), 'Unclassified:', len(summary['unclassified']))
    print('Plan SHA256:', digest(EVIDENCE / 'migration_plan.json'))


def validate_plan(plan, destination):
    roots = {k: Path(v).resolve() for k, v in plan['roots'].items()}
    if len(set(roots.values())) != len(roots):
        raise ValueError('Duplicate roots')
    for root in roots.values():
        if under(destination, root) or under(root, destination):
            raise ValueError('Destination overlaps a source root')
    rows = plan['rows']
    exact = [x for x in conflicts(rows) if not x.startswith('Case-fold')]
    if exact:
        raise ValueError('\n'.join(exact))
    source_set = set()
    for row in rows:
        source = Path(row['source'])
        if source in source_set:
            raise ValueError('Duplicate source: ' + str(source))
        source_set.add(source)
        root = roots[row['root_id']]
        if not source.is_absolute() or not under(source, root) or '..' in source.parts:
            raise ValueError('Source outside registered root')
        for parent in source.parents:
            if parent == root:
                break
            if parent.is_symlink():
                raise ValueError('Symlink ancestor in source: ' + str(parent))
        if row['kind'] not in {'file', 'directory', 'symlink'}:
            raise ValueError('Unsupported entry type')
    return roots


def verify_sources(plan):
    roots = {k: Path(v) for k, v in plan['roots'].items()}
    current = scan(roots, [Path(plan['excluded_audit_bundle'])])
    before = {r['source']: r for r in plan['rows']}
    after = {r['source']: r for r in current}
    if before.keys() != after.keys():
        raise RuntimeError('Source entry set changed; create a new audited plan')
    keys = ('kind', 'sha256', 'link_target', 'bytes', 'mtime_ns', 'mode')
    changed = [p for p in before if any(before[p][k] != after[p][k] for k in keys if not (before[p]['kind'] == 'directory' and k in {'bytes', 'mtime_ns'}))]
    if changed:
        raise RuntimeError('Source drift; STOP: ' + '\n'.join(changed))
    return dict(checked=len(before), changed=[])


def describe(plan):
    print(json.dumps(dict(mode='DRY_RUN_NO_WRITES', destination=plan['destination'], entries=len(plan['rows']),
                          files=sum(r['kind'] == 'file' for r in plan['rows']),
                          bytes=sum(r['bytes'] for r in plan['rows'] if r['kind'] == 'file'),
                          conflicts=conflicts(plan['rows']), blocking_issues=plan['blocking_issues'],
                          execute_ready='NOT_VERIFIED_REQUIRES_APPROVAL_SOURCE_REHASH_ISOLATED_TESTS'), ensure_ascii=False, indent=2))


def safe_new_path(root, relative):
    path = root / relative
    if not under(path, root) or '..' in path.parts:
        raise ValueError('Generated path escapes destination')
    for candidate in (path, *path.parents):
        if candidate == root:
            break
        if candidate.is_symlink():
            raise ValueError('Symlink in generated path: ' + str(candidate))
    return path


def tree_identity(root):
    result = {}
    def fail(error):
        raise error
    for base, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        for name in sorted(dirs + files):
            p = Path(base) / name
            mode = p.lstat().st_mode
            if stat.S_ISLNK(mode):
                identity = ('symlink', os.readlink(p))
            elif stat.S_ISREG(mode):
                identity = ('file', digest(p), stat.S_IMODE(mode))
            elif stat.S_ISDIR(mode):
                identity = ('directory',)
            else:
                raise ValueError('Unsupported target entry: ' + str(p))
            result[str(p.relative_to(root))] = identity
    return result


def sandbox_command(destination, roots, cwd, command):
    executable = shutil.which('bwrap')
    if executable is None:
        raise RuntimeError('bubblewrap required: no fallback to unsandboxed project tests')
    arguments = [executable, '--die-with-parent', '--new-session', '--unshare-all', '--ro-bind', '/', '/',
                 '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--tmpfs', '/run']
    for root in roots:
        arguments += ['--tmpfs', str(root), '--remount-ro', str(root)]
    arguments += ['--bind', str(destination), str(destination), '--chdir', str(cwd), '--', *command]
    return arguments


def generate_indexes(destination, plan):
    groups = collections.defaultdict(list)
    intact_roots = {r['destination'] for r in plan['rows'] if r['kind'] == 'directory' and r.get('intact_tree')}
    for row in plan['rows']:
        parts = PurePosixPath(row['destination']).parts
        groups[parts[0]].append(row)
        if len(parts) >= 2 and re.fullmatch(r'\d{2}_[a-z][a-z0-9_]*', parts[1]):
            groups['/'.join(parts[:2])].append(row)
    for top in TOPS:
        groups.setdefault(top, [])
    for relative in plan.get('navigation', {}):
        groups.setdefault(relative, [])
    for relative, entries in sorted(groups.items()):
        protected = any(match(relative, prefix) for prefix in intact_roots)
        index_dir = ARCH + '/07_navigation_indexes/' + relative if protected else relative
        readme = safe_new_path(destination, index_dir + '/README.md')
        readme.parent.mkdir(parents=True, exist_ok=True)
        if readme.exists():
            continue
        generations = ', '.join(sorted({r['generation'] for r in entries})) or '跨代际'
        states = ', '.join(sorted({r['status'] for r in entries})) or '导航容器'
        candidates = [r['destination'] for r in entries if Path(r['source']).name in {'main.c', 'main.cpp', 'run_session.py', 'replay.py', 'exp_capture.py', 'run_ablation.py', 'run_v0_2.py', 'gcc_srp_room_sim.py', 'organize_workspace.py'}]
        if relative in plan.get('navigation', {}):
            with readme.open('x', encoding='utf-8') as stream:
                stream.write(f'# {relative}\n\n' + plan['navigation'][relative] + '\n')
            continue
        with readme.open('x', encoding='utf-8') as stream:
            stream.write(f'# {relative}\n\n{TOPS[relative.split("/")[0]]}\n\n代际：{generations}。\n\n状态：{states}；LEGACY不等于已停用，FROZEN不等于已验证。\n\n核心入口：\n' + ('\n'.join('- `' + x + '`' for x in candidates[:20]) or '- 本目录是数据/证据容器，无可执行入口。') + '\n\n原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。\n')
    with safe_new_path(destination, '00_README_WORKSPACE_MAP.md').open('x', encoding='utf-8') as stream:
        stream.write('# 工作区总索引\n\n原件COPY_ONLY；新工作区尚须通过隔离测试与目标哈希验收，不能凭复制成功宣布可运行。\n\n' + '\n'.join(f'- [{key}]({key}/README.md)：{value}' for key, value in TOPS.items()) + '\n\n完整时间线和映射见第一阶段审计报告；文件身份见WORKSPACE_HASH_MANIFEST.json。\n')


def execute(plan, destination, approval, reviewed_digest):
    from migration_phase2 import copy_workspace
    copy_workspace(sys.modules[__name__], plan, destination, approval, reviewed_digest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='只读检查计划和路径冲突（默认）')
    mode.add_argument('--execute', action='store_true', help='逐字节复制到全新根并备份获准适配代码；测试在 finalize 阶段执行')
    mode.add_argument('--finalize', action='store_true', help='核验派生副本、隔离运行全量测试并完成验收')
    mode.add_argument('--verify-workspace', action='store_true', help='只读核验相对路径清单及全部原映射')
    parser.add_argument('--write-audit', action='store_true', help='只在独立审计目录生成全量盘点，不搬迁源文件')
    parser.add_argument('--plan', type=Path, default=EVIDENCE / 'migration_plan.json')
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--verify-source', action='store_true', help='再次全量哈希并检查源文件集合漂移')
    parser.add_argument('--approve-plan-sha256', help='第二阶段明确批准的计划文件SHA256')
    args = parser.parse_args(argv)
    if args.write_audit:
        if args.execute:
            parser.error('--write-audit cannot be combined with --execute')
        audit((args.destination or DEFAULT_DESTINATION).resolve())
        return 0
    plan_bytes = args.plan.read_bytes()
    plan = json.loads(plan_bytes)
    reviewed_digest = hashlib.sha256(plan_bytes).hexdigest()
    destination = Path(plan['destination']).resolve()
    if args.destination and args.destination.resolve() != destination:
        raise ValueError('Destination differs from reviewed plan; regenerate/review the plan')
    validate_plan(plan, destination)
    if args.execute:
        execute(plan, destination, args.approve_plan_sha256, reviewed_digest)
    elif args.finalize:
        from migration_phase2 import finalize_workspace
        finalize_workspace(sys.modules[__name__], plan, destination, args.approve_plan_sha256, reviewed_digest)
    elif args.verify_workspace:
        from migration_phase2 import verify_workspace
        print(json.dumps(verify_workspace(sys.modules[__name__], plan, destination), ensure_ascii=False, indent=2))
    else:
        describe(plan)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError('Proposed destination already exists')
        if args.verify_source:
            print(json.dumps(verify_sources(plan), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        print('STOP: ' + str(error), file=sys.stderr)
        raise SystemExit(2)
