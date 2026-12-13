from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path, PurePosixPath

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
HISTORICAL_INPUT = WORKSPACE_ROOT / '04_data_and_schemas/03_raw_sessions_historical/02_reconstructed_1505_candidates'
FORMAL_RESULTS = WORKSPACE_ROOT / '05_results_and_figures/02_gen4_mst_ablation_outputs/01_formal_results'
DIAGNOSTICS = WORKSPACE_ROOT / '05_results_and_figures/02_gen4_mst_ablation_outputs/02_failure_diagnostics'
BASELINE = WORKSPACE_ROOT / '06_archive_and_patches/01_frozen_snapshots/03_gen4_pre_watchdog'
CAPTURE_TOOL = WORKSPACE_ROOT / '01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py'


@lru_cache(maxsize=1)
def _original_index():
    manifest = json.loads((WORKSPACE_ROOT / 'WORKSPACE_HASH_MANIFEST.json').read_bytes())
    roots = json.loads((WORKSPACE_ROOT / 'MIGRATION_STATE.json').read_bytes())['original_roots']
    index = {}
    for entry in manifest.values():
        if not entry['mapped_original'] or entry['kind'] != 'file':
            continue
        alias, relative = entry['orig_rel_path'].split('/', 1)
        old_path = str(PurePosixPath(roots[alias]) / relative)
        if old_path in index:
            raise ValueError('Duplicate original provenance: ' + old_path)
        index[old_path] = entry['original_copy_rel_path']
    return index


def preserved_original(old_path: str) -> Path:
    relative = PurePosixPath(_original_index()[old_path])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Unsafe original-copy provenance')
    path = WORKSPACE_ROOT / relative
    for candidate in (path, *path.parents):
        if candidate == WORKSPACE_ROOT:
            break
        if candidate.is_symlink():
            raise ValueError('Symlink in preserved original path: ' + str(candidate))
    return path
