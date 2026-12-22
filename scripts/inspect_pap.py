"""Inspect a PAP's info slots and embedded TMLB timelines without editing assets."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
import sys


HEADER = struct.Struct('<4sIhhBBiii')
INFO = struct.Struct('<32shhi')
# Offset of the (relative pointer, item count) pair within each entry.
LIST_FIELDS = {'TMAL': 8, 'TMAC': 20, 'TMTR': 12}
PATH_FIELDS = {'TMPP': 8, 'C009': 20, 'C010': 32, 'C012': 20, 'C063': 20}
MIN_SIZES = {'TMDH': 16, 'TMPP': 12, 'TMAL': 16, 'TMAC': 28, 'TMTR': 24,
             'C009': 24, 'C010': 40, 'C012': 24, 'C042': 28, 'C063': 32}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_command(tag):
    return tag.startswith('C') and tag[1:].isdigit()


def read_entries(block, count):
    """Locate all bodies first. Pointers are relative to their own entry + 8."""
    rows = []
    cursor = 12
    for number in range(count):
        if cursor + 8 > len(block):
            raise ValueError(f'truncated TMB entry {number}')
        code, size = struct.unpack_from('<4sI', block, cursor)
        tag = code.decode('ascii')
        minimum = MIN_SIZES.get(tag, 12 if is_command(tag) else 8)
        if not tag.isprintable() or size < minimum or cursor + size > len(block):
            raise ValueError(f'invalid TMB entry {number} ({tag!r}, size {size})')
        rows.append(dict(tag=tag, offset=cursor, size=size, sha256=digest(block[cursor:cursor + size])))
        cursor += size

    for row in rows:
        tag, start = row['tag'], row['offset']
        if tag == 'TMDH':
            row['fields'] = list(struct.unpack_from('<4h', block, start + 8))
        if tag in ('TMAC', 'TMTR') or is_command(tag):
            row['id'], row['time'] = struct.unpack_from('<hh', block, start + 8)
        if tag in LIST_FIELDS:
            offset, n = struct.unpack_from('<iI', block, start + LIST_FIELDS[tag])
            pos = start + 8 + offset
            if n and not cursor <= pos <= len(block) - 2 * n:
                raise ValueError(f'{tag} at {start}: ID list outside TMB data')
            row['refs'] = list(struct.unpack_from(f'<{n}h', block, pos)) if n else []
        if tag == 'TMTR':
            extra, = struct.unpack_from('<i', block, start + 20)
            if extra and not cursor <= start + 8 + extra < len(block):
                raise ValueError(f'TMTR at {start}: extra data outside TMB')
            row['extra_offset'] = extra
        if tag in PATH_FIELDS:
            offset, = struct.unpack_from('<i', block, start + PATH_FIELDS[tag])
            pos = start + 8 + offset
            if not cursor <= pos < len(block):
                raise ValueError(f'{tag} at {start}: path outside TMB data')
            end = block.find(b'\0', pos)
            if end == -1:
                raise ValueError(f'{tag} at {start}: unterminated path')
            row['path'] = block[pos:end].decode('utf-8')
        if tag in ('C009', 'C010', 'C012'):
            row['duration'], = struct.unpack_from('<i', block, start + 12)
        if tag == 'C010':
            flags, first, last = struct.unpack_from('<Iff', block, start + 20)
            if not math.isfinite(first) or not math.isfinite(last):
                raise ValueError(f'C010 at {start}: non-finite animation window')
            row.update(flags=flags, animation_start=first, animation_end=last)
        if tag == 'C042':
            row['enabled_raw'], _, row['foot_id'], row['sound_id'] = struct.unpack_from('<4i', block, start + 12)
    return rows


def trace_commands(rows):
    """Validate references, including those on disconnected tracks, then walk from TMAL."""
    by_id = {}
    for row in rows:
        if 'id' in row:
            if row['id'] in by_id:
                raise ValueError(f"duplicate TMB ID {row['id']}")
            by_id[row['id']] = row
    for row in rows:
        for ref in row.get('refs', []):
            target = by_id.get(ref)
            tag = row['tag']
            if target is None:
                raise ValueError(f'{tag} references missing ID {ref}')
            expected = {'TMAL': 'TMAC', 'TMAC': 'TMTR'}.get(tag)
            valid = target['tag'] == expected if expected else is_command(target['tag'])
            if not valid:
                raise ValueError(f"{tag} references {target['tag']} ID {ref} at the wrong level")
    linked = set()
    for tag in ('TMAL', 'TMAC', 'TMTR'):
        for row in rows:
            if row['tag'] == tag and (tag == 'TMAL' or row['id'] in linked):
                linked.update(row['refs'])
    for row in rows:
        if 'id' in row:
            row['linked'] = row['id'] in linked


def read_timeline(data, start, name):
    if start + 12 > len(data) or data[start:start + 4] != b'TMLB':
        raise ValueError(f'expected TMLB at PAP offset {start}')
    size, count = struct.unpack_from('<II', data, start + 4)
    if size < 12 or start + size > len(data):
        raise ValueError(f'TMLB at {start} extends outside PAP')
    block = data[start:start + size]
    rows = read_entries(block, count)
    trace_commands(rows)
    commands = [r for r in rows if is_command(r['tag'])]
    return dict(offset=start, bytes=size, sha256=digest(block), entries=rows,
                linked_command_ids=[r['id'] for r in commands if r['linked']],
                unlinked_command_ids=[r['id'] for r in commands if not r['linked']],
                other_c009_paths=[r['path'] for r in commands if r['tag'] == 'C009' and r['path'] != name],
                unparsed_tags=sorted({r['tag'] for r in rows if r['tag'] not in MIN_SIZES}))


def inspect(path):
    path = Path(path)
    data = path.read_bytes()
    if len(data) < HEADER.size or data[:4] != b'pap ':
        raise ValueError('expected a PAP with a 26-byte header')
    _, version, count, model, kind, variant, info, havok, timeline = HEADER.unpack_from(data)
    if count <= 0 or not HEADER.size <= info <= info + count * INFO.size <= havok < timeline <= len(data):
        raise ValueError('invalid PAP slot count or section offsets')
    cursor = timeline
    slots = []
    for number in range(count):
        raw_name, slot_type, index, flags = INFO.unpack_from(data, info + number * INFO.size)
        name = raw_name.split(b'\0', 1)[0].decode('utf-8')
        # Accept both packed blocks and zero padding up to the next absolute 4-byte boundary.
        if number and data[cursor:cursor + 4] != b'TMLB':
            aligned = (cursor + 3) & ~3
            if not any(data[cursor:aligned]):
                cursor = aligned
        try:
            block = read_timeline(data, cursor, name)
        except ValueError as error:
            raise ValueError(f'slot {number} ({name}): {error}') from error
        slots.append(dict(slot=number, name=name, type=slot_type, havok_index=index,
                          flags=flags, timeline=block))
        cursor += block['bytes']
    if len(data) - cursor > 3 or any(data[cursor:]):
        raise ValueError('unexpected data after the last TMLB, check the PAP layout')
    return dict(path=path.name, sha256=digest(data), version=f'0x{version:08x}',
                model_id=model, skeleton_type=kind, variant=variant, info_offset=info,
                havok_offset=havok, timeline_offset=timeline, slot_count=count, slots=slots,
                prefix_sha256=digest(data[:timeline]), havok_section_sha256=digest(data[havok:timeline]),
                scope='Info and embedded TMLB links only. Havok payload, event execution and playback unverified.')


def changes(reference, candidate):
    """Match by receiving slot. Keep repeated events, even when their paths coincide."""
    def links(slot):
        if not slot:
            return Counter()
        return Counter((r['tag'], r.get('path')) for r in slot['timeline']['entries']
                       if is_command(r['tag']) and r['linked'])

    def describe(counts):
        return [dict(tag=tag, path=path, count=n) for (tag, path), n in counts.items()]

    differences = []
    for i in range(max(reference['slot_count'], candidate['slot_count'])):
        old, new = [r['slots'][i] if i < r['slot_count'] else {} for r in (reference, candidate)]
        fields = {k: [old.get(k), new.get(k)] for k in ('name', 'type', 'havok_index', 'flags')
                  if old.get(k) != new.get(k)}
        changed = old.get('timeline', {}).get('sha256') != new.get('timeline', {}).get('sha256')
        if changed or fields:
            before, after = links(old), links(new)
            differences.append(dict(slot=i, info_changes=fields, timeline_changed=changed,
                                    lost_links=describe(before - after), added_links=describe(after - before)))
    metadata = {k: [reference[k], candidate[k]] for k in ('version', 'model_id', 'skeleton_type', 'variant')
                if reference[k] != candidate[k]}
    return dict(reference=reference['path'], reference_sha256=reference['sha256'], metadata_changes=metadata,
                prefix_unchanged=reference['prefix_sha256'] == candidate['prefix_sha256'],
                havok_section_unchanged=reference['havok_section_sha256'] == candidate['havok_section_sha256'],
                slot_changes=differences)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pap', type=Path)
    parser.add_argument('--reference', type=Path, help='Original PAP to compare by info slot')
    parser.add_argument('--output', type=Path, help='Save full JSON, including event IDs and reference lists')
    args = parser.parse_args()
    try:
        report = inspect(args.pap)
        if args.reference:
            report['comparison'] = changes(inspect(args.reference), report)
        if args.output:
            for path in (args.pap, args.reference):
                if path and args.output.exists() and args.output.samefile(path):
                    raise ValueError('Report must not overwrite an input')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            for slot in report['slots']:
                del slot['timeline']['entries']
            report['report'] = args.output.name
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except OSError as error:
        filename = Path(error.filename).name if error.filename else 'input file'
        print(f'ERROR: Could not read or write {filename} ({type(error).__name__}).', file=sys.stderr)
    except (ValueError, struct.error) as error:
        print(f'ERROR: {error}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
