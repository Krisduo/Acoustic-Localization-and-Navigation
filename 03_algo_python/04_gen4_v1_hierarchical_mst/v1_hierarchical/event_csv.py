from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

FIELDS = (
    'event_id', 'session_id', 'round_id', 'event_type', 'target_bs_idx',
    'target_bs_addr', 'start_ts_pc_us', 'end_ts_pc_us', 'confirm_source',
    'time_uncert_ms', 'notes',
)
EVENT_TYPES = {'OCCLUSION', 'STOP_TX', 'POWER_OFF', 'COMM_DROP', 'NODE_REBOOT', 'BIAS', 'DROPOUT'}
INDEPENDENT_SOURCES = {'MANUAL_BTN', 'VIDEO_REVIEW', 'EXTERNAL_TRIGGER'}


def integer(value, field, minimum=0, maximum=2**63 - 1):
    text = str(value)
    if not re.fullmatch(r'[0-9]+', text) or not minimum <= int(text) <= maximum:
        raise ValueError(f'{field} requires an integer in [{minimum}, {maximum}]')
    return int(text)


def nonnegative(value, field):
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f'{field} requires finite nonnegative milliseconds') from exc
    if not number.is_finite() or number < 0 or number > Decimal('1e12'):
        raise ValueError(f'{field} requires finite nonnegative milliseconds')
    return number


def address(value):
    if not isinstance(value, str) or not re.fullmatch(r'0x[0-9A-Fa-f]{2,4}', value) or not 1 <= int(value, 16) <= 65535:
        raise ValueError('target_bs_addr requires a nonzero 16-bit hex address, e.g. 0x02')
    return int(value, 16)


def validate_rows(rows):
    identities, mappings, reverse = set(), {}, {}
    result = []
    for row in rows:
        if set(row) != set(FIELDS) or any(not isinstance(row[field], str) for field in FIELDS):
            raise ValueError('events.csv requires exactly the 11 standard fields and complete rows')
        for field in FIELDS[:-1]:
            if row[field] != row[field].strip():
                raise ValueError(f'{field} cannot contain surrounding whitespace')
        integer(row['event_id'], 'event_id', minimum=1)
        for field in ('session_id', 'round_id', 'confirm_source'):
            if not row[field] or any(ord(c) < 32 for c in row[field]):
                raise ValueError(f'{field} must be nonempty text without control characters')
        if row['event_type'] not in EVENT_TYPES:
            raise ValueError('event_type must be one of: ' + ', '.join(sorted(EVENT_TYPES)))
        idx = integer(row['target_bs_idx'], 'target_bs_idx', minimum=1, maximum=255)
        addr = address(row['target_bs_addr'])
        start = integer(row['start_ts_pc_us'], 'start_ts_pc_us', minimum=1)
        end = integer(row['end_ts_pc_us'], 'end_ts_pc_us', minimum=1) if row['end_ts_pc_us'] else None
        if end is not None and end < start:
            raise ValueError('end_ts_pc_us precedes start_ts_pc_us')
        nonnegative(row['time_uncert_ms'], 'time_uncert_ms')
        key = (row['session_id'], row['round_id'], int(row['event_id']))
        if key in identities:
            raise ValueError('Duplicate event identity: ' + repr(key))
        identities.add(key)
        scope = (row['session_id'], row['round_id'])
        if mappings.setdefault((*scope, idx), addr) != addr or reverse.setdefault((*scope, addr), idx) != idx:
            raise ValueError('Conflicting target_bs_idx/target_bs_addr mapping')
        result.append(dict(row))
    return result


def read_events(path):
    with Path(path).open(newline='', encoding='utf-8-sig') as stream:
        try:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames != list(FIELDS):
                raise ValueError('events.csv header must be exactly: ' + ','.join(FIELDS))
            return validate_rows(list(reader))
        except csv.Error as exc:
            raise ValueError('Malformed events.csv quoting') from exc


def write_events(path, rows):
    numeric_fields = {'event_id', 'target_bs_idx', 'start_ts_pc_us', 'end_ts_pc_us', 'time_uncert_ms'}
    rows = validate_rows([
        {key: str(value) if key in numeric_fields and isinstance(value, (int, float, Decimal))
         and not isinstance(value, bool) else value for key, value in row.items()}
        for row in rows
    ])
    with Path(path).open('x', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate event-context key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def _context_mappings(context_path, metadata, anchors):
    if context_path is None:
        raise ValueError('PC event timestamps require --event-context; device-to-PC clock alignment is never inferred')
    payload = read_json(context_path)
    contexts = payload if isinstance(payload, list) else [payload]
    fields = {'session_id', 'round_id', 'timestamp_origin_pc_us', 'timestamp_origin_us', 'boot_id',
              'anchor_addresses', 'alignment_source', 'alignment_uncert_ms'}
    if not contexts:
        raise ValueError('event-context requires at least one explicit session/round context')
    mappings = {}
    bounds_fields = {'round_start_ts_pc_us', 'round_end_ts_pc_us'}
    for context in contexts:
        if not isinstance(context, dict) or set(context) not in (fields, fields | bounds_fields):
            raise ValueError('event-context requires exactly: ' + ','.join(sorted(fields)) + '; optional paired round_start_ts_pc_us/round_end_ts_pc_us')
        for key in ('session_id', 'round_id', 'alignment_source'):
            if (not isinstance(context[key], str) or not context[key].strip()
                    or context[key] != context[key].strip() or any(ord(c) < 32 for c in context[key])):
                raise ValueError('Invalid event-context ' + key)
        pc_origin = integer(context['timestamp_origin_pc_us'], 'timestamp_origin_pc_us', minimum=1)
        origin = integer(context['timestamp_origin_us'], 'timestamp_origin_us')
        boot = integer(context['boot_id'], 'boot_id', minimum=1, maximum=2**32 - 1)
        if origin != metadata.get('timestamp_origin_us') or boot != metadata.get('boot_id'):
            raise ValueError('event-context clock origin/boot does not match replay metadata')
        clock_uncert = nonnegative(context['alignment_uncert_ms'], 'alignment_uncert_ms')
        addresses = context['anchor_addresses']
        if not isinstance(addresses, dict) or set(addresses) != set(anchors):
            raise ValueError('event-context anchor_addresses must match configured anchors')
        parsed_addresses = {anchor: address(value) for anchor, value in addresses.items()}
        if len(set(parsed_addresses.values())) != len(parsed_addresses):
            raise ValueError('event-context anchor addresses must be unique')
        scope = (context['session_id'], context['round_id'])
        if scope in mappings:
            raise ValueError('Duplicate event-context session/round')
        bounds = None
        if bounds_fields <= set(context):
            start = integer(context['round_start_ts_pc_us'], 'round_start_ts_pc_us', minimum=1)
            end = integer(context['round_end_ts_pc_us'], 'round_end_ts_pc_us', minimum=1)
            if end <= start:
                raise ValueError('Round end must follow round start')
            bounds = ((start - pc_origin) / 1e6, (end - pc_origin) / 1e6)
        mappings[scope] = (pc_origin, clock_uncert, parsed_addresses, bounds)
    bounded = sorted((scope[0], item[3][0], item[3][1]) for scope, item in mappings.items() if item[3] is not None)
    for left, right in zip(bounded, bounded[1:]):
        if left[0] == right[0] and left[2] > right[1]:
            raise ValueError('Explicit round intervals overlap')
    return mappings


def load_round_scopes(context_path, metadata, anchors):
    return [dict(session_id=scope[0], round_id=scope[1],
                 round_start_s=item[3][0] if item[3] is not None else None,
                 round_end_s=item[3][1] if item[3] is not None else None)
            for scope, item in _context_mappings(context_path, metadata, anchors).items()]


def align_events(rows, context_path, metadata, anchors):
    rows = validate_rows(rows)
    mappings = _context_mappings(context_path, metadata, anchors)
    if len({row['session_id'] for row in rows}) > 1:
        raise ValueError('Mixed event sessions require separately aligned replays')
    events = []
    for row in rows:
        scope = (row['session_id'], row['round_id'])
        if scope not in mappings:
            raise ValueError('Event session_id/round_id differs from event-context; provide every round explicitly')
        pc_origin, clock_uncert, parsed_addresses, bounds = mappings[scope]
        anchor = 'BS' + str(int(row['target_bs_idx']))
        if anchor not in parsed_addresses or address(row['target_bs_addr']) != parsed_addresses[anchor]:
            raise ValueError('Unknown or mismatched event target index/address')
        event = dict(row)
        event.update(anchor_id=anchor, event_type=row['event_type'].lower(),
                     start_s=(int(row['start_ts_pc_us']) - pc_origin) / 1e6,
                     end_s=(int(row['end_ts_pc_us']) - pc_origin) / 1e6 if row['end_ts_pc_us'] else None,
                     aligned_time_uncert_ms=float(nonnegative(row['time_uncert_ms'], 'time_uncert_ms') + clock_uncert))
        if bounds is not None:
            if not bounds[0] <= event['start_s'] < bounds[1] or (event['end_s'] is not None and event['end_s'] > bounds[1]):
                raise ValueError('Event lies outside its explicitly declared round')
            event.update(round_start_s=bounds[0], round_end_s=bounds[1])
        events.append(event)
    synthetic = metadata.get('evidence', '').startswith('DETERMINISTIC_SYNTHETIC')
    trusted = INDEPENDENT_SOURCES | ({'SYNTHETIC'} if synthetic else set())
    if any(row['confirm_source'] not in trusted for row in rows):
        return [], 'Event metrics disabled: independent confirm_source required for EVERY row; SYNTHETIC requires synthetic replay evidence.'
    return events, ''


ALIASES = {
    'id': 'event_id', 'session': 'session_id', 'round': 'round_id', 'type': 'event_type',
    'event': 'event_type', 'target_idx': 'target_bs_idx', 'anchor_idx': 'target_bs_idx',
    'anchor_addr': 'target_bs_addr', 'bs_addr': 'target_bs_addr',
    'target_anchor': 'anchor_id', 'target_bs': 'anchor_id',
    'start_us': 'start_ts_pc_us', 'end_us': 'end_ts_pc_us',
    'start_pc_us': 'start_ts_pc_us', 'end_pc_us': 'end_ts_pc_us',
    'source': 'confirm_source', 'uncertainty_ms': 'time_uncert_ms',
    'time_uncertainty_ms': 'time_uncert_ms', 'note': 'notes',
}


def _legacy_seconds(value, field):
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError('Invalid legacy seconds: ' + field) from exc
    if not result.is_finite() or abs(result) > Decimal('1e12'):
        raise ValueError('Invalid legacy seconds: ' + field)
    return result


def load_evaluation_events(path, context_path, metadata, anchors):
    with Path(path).open(newline='', encoding='utf-8-sig') as stream:
        try:
            reader = csv.DictReader(stream, strict=True)
            columns = reader.fieldnames or []
            raw = list(reader)
        except csv.Error as exc:
            raise ValueError('Malformed events.csv quoting') from exc
    if columns == list(FIELDS):
        rows = validate_rows(raw)
        if not rows and context_path is None:
            return [], ''
        return align_events(rows, context_path, metadata, anchors)
    if len(columns) != len(set(columns)) or any(None in row or None in row.values() for row in raw):
        raise ValueError('Malformed legacy events header or row width')
    renamed = [ALIASES.get(key, key) for key in columns]
    if len(renamed) != len(set(renamed)):
        raise ValueError('Conflicting event aliases for the same field')
    extras = {'anchor_id', 'independent_truth', 'start_s', 'end_s', 'event_uncertainty_s',
              'start_ts_pc_ms', 'end_ts_pc_ms'}
    allowed = set(FIELDS) | extras
    if not set(renamed) <= allowed or 'event_type' not in renamed:
        raise ValueError('Unsupported event columns; P03 operation logs require convert-p03')
    if 'time_uncert_ms' in renamed and 'event_uncertainty_s' in renamed:
        raise ValueError('Conflicting uncertainty aliases/units')
    relative = 'start_s' in renamed or 'end_s' in renamed
    if relative and ({'start_s', 'end_s'} - set(renamed) or set(renamed) & {'start_ts_pc_us', 'end_ts_pc_us', 'start_ts_pc_ms', 'end_ts_pc_ms'}):
        raise ValueError('Legacy relative seconds cannot be mixed with PC timestamps')
    for prefix in ('start', 'end'):
        if f'{prefix}_ts_pc_us' in renamed and f'{prefix}_ts_pc_ms' in renamed:
            raise ValueError('Conflicting PC timestamp aliases/units')
    if not relative and not ({'start_ts_pc_us', 'start_ts_pc_ms'} & set(renamed)):
        raise ValueError('Events require PC timestamps or explicit legacy start_s/end_s')
    if context_path is not None:
        align_events([], context_path, metadata, anchors)
    payload = read_json(context_path) if context_path is not None else None
    contexts = payload if isinstance(payload, list) else [payload] if payload is not None else []
    canonical, unknown_uncertainty, sources, identities = [], [], [], set()
    for number, source in enumerate(raw, 1):
        row = dict(zip(renamed, (source[key] for key in columns)))
        context = None
        if contexts:
            matches = [item for item in contexts if all(not row.get(key) or item.get(key) == row[key] for key in ('session_id', 'round_id'))]
            if len(matches) != 1:
                raise ValueError('Legacy event must identify an unambiguous session/round context')
            context = matches[0]
        event = {field: row.get(field, '') for field in FIELDS}
        event['event_id'] = row.get('event_id', str(number))
        integer(event['event_id'], 'event_id', minimum=1)
        for field in ('session_id', 'round_id'):
            event[field] = row.get(field, context.get(field, '') if context else 'LEGACY_UNSPECIFIED')
            if not event[field] or event[field] != event[field].strip() or any(ord(c) < 32 for c in event[field]):
                raise ValueError('Malformed legacy ' + field)
        key = (event['session_id'], event['round_id'], int(event['event_id']))
        if key in identities:
            raise ValueError('Duplicate legacy event identity')
        identities.add(key)
        kind = row['event_type'].upper()
        if kind not in EVENT_TYPES:
            raise ValueError('Unknown legacy event_type: ' + row['event_type'])
        event['event_type'] = kind
        anchor = row.get('anchor_id')
        if anchor is not None:
            if not re.fullmatch(r'BS[1-9][0-9]*', anchor):
                raise ValueError('Legacy anchor_id must be a one-based BS label')
            if event['target_bs_idx'] and integer(event['target_bs_idx'], 'target_bs_idx', minimum=1, maximum=255) != int(anchor[2:]):
                raise ValueError('Legacy target index disagrees with anchor_id')
            event['target_bs_idx'] = anchor[2:]
        idx = integer(event['target_bs_idx'], 'target_bs_idx', minimum=1, maximum=255)
        anchor = 'BS' + str(idx)
        if anchor not in anchors:
            raise ValueError('Unknown legacy anchor: ' + anchor)
        if context:
            mapped = context.get('anchor_addresses', {}).get(anchor)
            if not mapped or (event['target_bs_addr'] and address(event['target_bs_addr']) != address(mapped)):
                raise ValueError('Legacy target address disagrees with context')
            event['target_bs_addr'] = event['target_bs_addr'] or mapped
        elif event['target_bs_addr']:
            raise ValueError('Legacy address cross-validation requires --event-context')
        if 'independent_truth' in row:
            if row['independent_truth'] not in {'0', '1'}:
                raise ValueError('Legacy independent_truth requires 0 or 1')
            if row['independent_truth'] == '0':
                event['confirm_source'] = 'UNVERIFIED'
            elif not event['confirm_source']:
                event['confirm_source'] = 'LEGACY_INDEPENDENT_TRUTH'
        if not event['confirm_source']:
            raise ValueError('Legacy events require confirm_source or independent_truth')
        if event['confirm_source'] != event['confirm_source'].strip() or any(ord(c) < 32 for c in event['confirm_source']):
            raise ValueError('Malformed legacy confirm_source')
        sources.append(event['confirm_source'])
        if 'event_uncertainty_s' in row and row['event_uncertainty_s'] not in ('', 'UNKNOWN'):
            event['time_uncert_ms'] = str(nonnegative(row['event_uncertainty_s'], 'event_uncertainty_s') * 1000)
        unknown = event['time_uncert_ms'] in ('', 'UNKNOWN')
        if not unknown:
            nonnegative(event['time_uncert_ms'], 'time_uncert_ms')
        unknown_uncertainty.append(unknown)
        annotation = []
        if 'event_id' not in row:
            annotation.append('legacy_event_id_generated_from_row')
        if not context:
            annotation.append('legacy_address_and_session_binding_unverified')
        if unknown:
            annotation.append('legacy_time_uncertainty_unknown')
        event['notes'] = ';'.join(filter(None, [event['notes'], *annotation]))
        if relative:
            start = _legacy_seconds(row['start_s'], 'start_s')
            end = _legacy_seconds(row['end_s'], 'end_s') if row['end_s'] else None
            if end is not None and end < start:
                raise ValueError('Legacy end_s precedes start_s')
            if context:
                origin = integer(context['timestamp_origin_pc_us'], 'timestamp_origin_pc_us', minimum=1)
                for field, seconds in (('start_ts_pc_us', start), ('end_ts_pc_us', end)):
                    ticks = seconds * 1_000_000 if seconds is not None else None
                    if ticks is not None and ticks != ticks.to_integral_value():
                        raise ValueError('Legacy relative timestamp has sub-microsecond precision')
                    event[field] = str(origin + int(ticks)) if ticks is not None else ''
            else:
                event.update(anchor_id=anchor, event_type=kind.lower(), start_s=float(start),
                             end_s=float(end) if end is not None else None,
                             time_uncert_ms='' if unknown else event['time_uncert_ms'],
                             aligned_time_uncert_ms=None if unknown else float(Decimal(event['time_uncert_ms'])))
        else:
            for prefix in ('start', 'end'):
                if f'{prefix}_ts_pc_ms' in row:
                    value = row[f'{prefix}_ts_pc_ms']
                    event[f'{prefix}_ts_pc_us'] = str(integer(value, f'{prefix}_ts_pc_ms', minimum=1) * 1000) if value else ''
        canonical.append(event)
    trusted = INDEPENDENT_SOURCES | {'LEGACY_INDEPENDENT_TRUTH'}
    if metadata.get('evidence', '').startswith('DETERMINISTIC_SYNTHETIC'):
        trusted.add('SYNTHETIC')
    trusted_rows = all(source in trusted for source in sources)
    if not relative or context_path is not None:
        # 旧独立性声明与未知误差单独保留，临时校验值不成为输出证据。
        for event, unknown in zip(canonical, unknown_uncertainty):
            if event['confirm_source'] == 'LEGACY_INDEPENDENT_TRUTH':
                event['confirm_source'] = 'MANUAL_BTN'
            if unknown:
                event['time_uncert_ms'] = '0'
        canonical, reason = align_events(canonical, context_path, metadata, anchors)
        if reason:
            return [], reason
        for event, source, unknown in zip(canonical, sources, unknown_uncertainty):
            event['confirm_source'] = source
            if unknown:
                event.update(time_uncert_ms='', aligned_time_uncert_ms=None)
    if not trusted_rows:
        return [], 'Event metrics disabled: independent confirm_source required for EVERY row.'
    if len({event['session_id'] for event in canonical}) > 1:
        raise ValueError('Mixed event sessions require separate replay')
    return canonical, ''


P03_FIELDS = (
    'session_id', 'round_id', 'event_id', 't_mono_ns', 't_wall_iso',
    'event', 'target_anchor', 'elapsed_s',
)
P03_CONFIRMATION_FIELDS = ('operator_confirmed', 'event_time_semantics', 'event_uncertainty_s')
P03_LIFECYCLE = {
    'ACQUISITION_START', 'ACQUISITION_END', 'ACQUISITION_END_ON_EXIT',
    'ROUND_START', 'ROUND_END', 'ROUND_END_INCOMPLETE',
}


def convert_p03(path, *, anchor_addresses, confirm_source, time_uncert_ms=None, notes=''):
    if not isinstance(anchor_addresses, dict) or not anchor_addresses:
        raise ValueError('Explicit nonempty P03 anchor address map required')
    mapped = {}
    for anchor, value in anchor_addresses.items():
        if not isinstance(anchor, str) or not re.fullmatch(r'BS[1-9][0-9]*', anchor):
            raise ValueError('P03 anchor map keys must be one-based BS labels')
        integer(anchor[2:], 'target_bs_idx', minimum=1, maximum=255)
        mapped[anchor] = address(value)
    if len(set(mapped.values())) != len(mapped):
        raise ValueError('P03 anchor addresses must be unique')
    if confirm_source not in INDEPENDENT_SOURCES:
        raise ValueError('P03 conversion requires an explicit independent confirm_source')
    supplied_uncert = nonnegative(time_uncert_ms, 'time_uncert_ms') if time_uncert_ms is not None else None
    with Path(path).open(newline='', encoding='utf-8-sig') as stream:
        try:
            reader = csv.DictReader(stream, strict=True)
            fields = reader.fieldnames
            if fields not in (list(P03_FIELDS), list(P03_FIELDS + P03_CONFIRMATION_FIELDS)):
                raise ValueError('convert-p03 accepts only the explicit P03 8/11-column operation schema')
            points = list(reader)
        except csv.Error as exc:
            raise ValueError('Malformed P03 CSV quoting') from exc
    if not points:
        raise ValueError('P03 log has no operation points')
    sessions, identities, closed_scopes = set(), set(), set()
    previous_mono = previous_wall = origin_mono = origin_wall = None
    previous_scope = None
    pending, converted = {}, []
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    for row in points:
        if set(row) != set(fields) or any(not isinstance(value, str) for value in row.values()):
            raise ValueError('Malformed P03 CSV width')
        session, round_id = row['session_id'], row['round_id']
        if not session or not round_id or not re.fullmatch(r'E2E[0-9]+', row['event_id']):
            raise ValueError('Missing or malformed P03 event identity')
        sessions.add(session)
        identity = (session, row['event_id'])
        if len(sessions) != 1 or identity in identities:
            raise ValueError('Mixed P03 sessions or duplicate operation event ID')
        identities.add(identity)
        mono = integer(row['t_mono_ns'], 't_mono_ns')
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z', row['t_wall_iso']):
            raise ValueError('P03 wall time requires UTC ISO milliseconds')
        stamp = datetime.fromisoformat(row['t_wall_iso'].replace('Z', '+00:00')) - epoch
        wall = (stamp.days * 86400 + stamp.seconds) * 1_000_000 + stamp.microseconds
        if previous_mono is not None and (mono < previous_mono or wall < previous_wall):
            raise ValueError('P03 clock regression; conversion never repairs clock jumps')
        if origin_mono is None:
            origin_mono, origin_wall = mono, wall
        # 两端毫秒量化最多相差1ms；更大偏差不能当作物理遮挡时长。
        if abs((wall - origin_wall) * 1000 - (mono - origin_mono)) > 1_000_000:
            raise ValueError('P03 wall/monotonic disagreement exceeds 1ms resolution; review clock jumps or delayed clock reads')
        elapsed = nonnegative(row['elapsed_s'], 'elapsed_s')
        if abs(elapsed - Decimal(mono - origin_mono) / Decimal(1_000_000_000)) > Decimal('0.000002'):
            raise ValueError('P03 elapsed_s does not match monotonic time')
        previous_mono, previous_wall = mono, wall
        scope = (session, round_id)
        if previous_scope is not None and scope != previous_scope:
            if pending or scope in closed_scopes:
                raise ValueError('P03 round changed with unclosed blocking or revisited an earlier round')
            closed_scopes.add(previous_scope)
        previous_scope = scope
        if 'operator_confirmed' in row:
            if row['operator_confirmed'] != 'true' or row['event_time_semantics'] != 'operator_confirmation_after_physical_action':
                raise ValueError('P03 operation lacks operator confirmation semantics')
        operation, anchor = row['event'], row['target_anchor']
        if operation in P03_LIFECYCLE:
            if anchor:
                raise ValueError('P03 lifecycle event cannot target an anchor')
            continue
        if operation not in {'BLOCK_ON', 'BLOCK_OFF'}:
            raise ValueError('Unknown P03 operation: ' + operation)
        if anchor not in mapped:
            raise ValueError('P03 target missing from explicit anchor address map: ' + anchor)
        recorded = row.get('event_uncertainty_s')
        if recorded not in (None, '', 'UNKNOWN'):
            uncert = nonnegative(recorded, 'event_uncertainty_s') * 1000
            if supplied_uncert is not None:
                uncert = max(uncert, supplied_uncert)
        elif supplied_uncert is not None:
            uncert = supplied_uncert
        else:
            raise ValueError('Unknown P03 uncertainty requires explicit --time-uncert-ms')
        if operation == 'BLOCK_ON':
            if anchor in pending:
                raise ValueError('Duplicate P03 BLOCK_ON without BLOCK_OFF')
            event = dict(
                event_id=str(len(converted) + 1), session_id=session, round_id=round_id,
                event_type='OCCLUSION', target_bs_idx=anchor[2:], target_bs_addr=anchor_addresses[anchor],
                start_ts_pc_us=str(wall), end_ts_pc_us='', confirm_source=confirm_source,
                time_uncert_ms=str(uncert), notes=(notes + ';' if notes else '') + 'p03_start_event=' + row['event_id'],
            )
            converted.append(event)
            pending[anchor] = event
        else:
            if anchor not in pending:
                raise ValueError('Orphan P03 BLOCK_OFF without BLOCK_ON')
            event = pending.pop(anchor)
            event['end_ts_pc_us'] = str(wall)
            event['time_uncert_ms'] = str(max(Decimal(event['time_uncert_ms']), uncert))
            event['notes'] += ';p03_end_event=' + row['event_id']
    return validate_rows(converted)


def main(argv=None):
    parser = argparse.ArgumentParser(description='11-column PC-clock events.csv validator/writer; never infers clock or station mapping')
    modes = parser.add_subparsers(dest='command', required=True)
    check = modes.add_parser('check')
    check.add_argument('path', type=Path)
    create = modes.add_parser('write')
    create.add_argument('--output', type=Path, required=True)
    for field in FIELDS:
        create.add_argument('--' + field.replace('_', '-'), required=field not in {'end_ts_pc_us', 'notes'}, default='' if field in {'end_ts_pc_us', 'notes'} else None)
    convert = modes.add_parser('convert-p03', help='Explicitly pair P03 operation points; never infer a missing BLOCK_OFF')
    convert.add_argument('--input', type=Path, required=True)
    convert.add_argument('--output', type=Path, required=True)
    convert.add_argument('--anchor-map', type=Path, required=True, help='JSON object: BS label to verified hex address')
    convert.add_argument('--confirm-source', choices=sorted(INDEPENDENT_SOURCES), required=True)
    convert.add_argument('--time-uncert-ms', help='Required when source uncertainty is unknown; never reduces recorded uncertainty')
    convert.add_argument('--notes', default='')
    args = parser.parse_args(argv)
    try:
        if args.command == 'check':
            print(json.dumps({'schema': list(FIELDS), 'rows': len(read_events(args.path)), 'clock_alignment': 'NOT_CHECKED'}, ensure_ascii=False))
        elif args.command == 'convert-p03':
            rows = convert_p03(args.input, anchor_addresses=read_json(args.anchor_map),
                               confirm_source=args.confirm_source, time_uncert_ms=args.time_uncert_ms, notes=args.notes)
            write_events(args.output, rows)
            print(json.dumps({'rows': len(rows), 'open_intervals': sum(not row['end_ts_pc_us'] for row in rows),
                              'clock_alignment': 'NOT_CHECKED'}, ensure_ascii=False))
        else:
            write_events(args.output, [{field: getattr(args, field) for field in FIELDS}])
    except (OSError, ValueError) as exc:
        parser.exit(2, str(exc) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
