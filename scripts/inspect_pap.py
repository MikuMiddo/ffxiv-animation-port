"""Inspect a PAP's info slots and embedded TMLB timelines without editing assets."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET

if __package__:
    from . import havok_animation
    from .compare_havok_skeletons import read_skeleton
    from .inspect_sklb_layers import embedded_skeleton
    from .xat_xml import converted_xml, protect_inputs
else:
    import havok_animation
    from compare_havok_skeletons import read_skeleton
    from inspect_sklb_layers import embedded_skeleton
    from xat_xml import converted_xml, protect_inputs


HEADER = struct.Struct('<4sIhhBBiii')
INFO = struct.Struct('<32shhi')
# Offset of the (relative pointer, item count) pair within each entry.
LIST_FIELDS = {'TMAL': 8, 'TMAC': 20, 'TMTR': 12}
PATH_FIELDS = {'TMPP': 8, 'C009': 20, 'C010': 32, 'C012': 20, 'C063': 20}
MIN_SIZES = {'TMDH': 16, 'TMPP': 12, 'TMAL': 16, 'TMAC': 28, 'TMTR': 24,
             'C009': 24, 'C010': 40, 'C012': 24, 'C042': 28, 'C063': 32}
EXACT_SIZES = {'C012': 72, 'C031': 24, 'C198': 40}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_command(tag):
    return tag.startswith('C') and tag[1:].isdigit()


def read_effect(block, start, data_start):
    """C012 stores its vectors outside the fixed 72-byte command body."""
    effect = {'bind': list(struct.unpack_from('<4h', block, start + 24))}
    for field, name, expected in [(32, 'scale', 3), (40, 'rotation', 3), (48, 'position', 3), (56, 'color', 4)]:
        offset, count = struct.unpack_from('<iI', block, start + field)
        pos = start + 8 + offset
        if count != expected or not data_start <= pos <= len(block) - 4 * count:
            raise ValueError(f'C012 at {start}: invalid {name} offset or count')
        values = struct.unpack_from(f'<{count}f', block, pos)
        if not all(math.isfinite(v) for v in values):
            raise ValueError(f'C012 at {start}: non-finite {name}')
        effect[name] = list(values)
    effect['visibility_raw'], = struct.unpack_from('<i', block, start + 64)
    return effect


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
        if tag in EXACT_SIZES and row['size'] != EXACT_SIZES[tag]:
            row['unsupported_layout'] = True
            continue
        if tag == 'C012':
            row.update(read_effect(block, start, cursor))
        if tag in ('C031', 'C198'):
            row['duration'], = struct.unpack_from('<i', block, start + 12)
        if tag == 'C031':
            row['parameters_raw'] = list(struct.unpack_from('<2H', block, start + 20))
        if tag == 'C198':
            row['model_raw'] = list(struct.unpack_from('<hhi', block, start + 32))
        if tag == 'C042':
            row['enabled_raw'], _, row['foot_id'], row['sound_id'] = struct.unpack_from('<4i', block, start + 12)
        if tag == 'C063':
            row['enabled_raw'], = struct.unpack_from('<i', block, start + 12)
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
    known = MIN_SIZES.keys() | EXACT_SIZES.keys()
    unparsed = {r['tag'] for r in rows if r['tag'] not in known or r.get('unsupported_layout')}
    return dict(offset=start, bytes=size, sha256=digest(block), entries=rows,
                linked_command_ids=[r['id'] for r in commands if r['linked']],
                unlinked_command_ids=[r['id'] for r in commands if not r['linked']],
                other_c009_paths=[r['path'] for r in commands if r['tag'] == 'C009' and r['path'] != name],
                unparsed_tags=sorted(unparsed))


def inspect(path, *, xat=None, havok_xml=None, skeleton=None, track_stats=False):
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
    report = dict(path=path.name, sha256=digest(data), version=f'0x{version:08x}',
                  model_id=model, skeleton_type=kind, variant=variant, info_offset=info,
                  havok_offset=havok, timeline_offset=timeline, slot_count=count, slots=slots,
                  prefix_sha256=digest(data[:timeline]), havok_section_sha256=digest(data[havok:timeline]),
                  scope='Info and embedded TMLB links. Event execution and playback unverified.')
    if xat:
        with converted_xml(xat, data[havok:timeline]) as xml:
            payload = havok_animation.inspect_xml(xml, slots, skeleton, track_stats=track_stats)
        report['havok'] = dict(payload, source='XAT readback of this PAP')
    elif havok_xml:
        payload = havok_animation.inspect_xml(havok_xml, slots, skeleton, track_stats=track_stats)
        report['havok'] = dict(payload, source=Path(havok_xml).name,
                               provenance='External XML, correspondence to PAP unverified')
    else:
        report['havok'] = None
    return report


def entry_changes(old, new):
    """Compare decoded values, including ordered reference lists, independently of relocation."""
    def index(slot):
        result = {}
        occurrences = Counter()
        for row in slot.get('timeline', {}).get('entries', []):
            tag = row['tag']
            if 'id' in row:
                key = (tag, 'id', row['id'])
            else:
                key = (tag, 'occurrence', occurrences[tag])
                occurrences[tag] += 1
            result[key] = {k: v for k, v in row.items()
                           if k not in ('tag', 'id', 'offset', 'sha256', 'extra_offset')}
        return result

    before, after = index(old), index(new)
    result = []
    for key in dict.fromkeys([*before, *after]):
        a, b = before.get(key, {}), after.get(key, {})
        fields = {k: [a.get(k), b.get(k)] for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)}
        if fields:
            tag, identifier, number = key
            result.append({'tag': tag, identifier: number, 'fields': fields})
    return result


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
                                    entry_changes=entry_changes(old, new) if changed else [],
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
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--xat', type=Path, help='Trusted XATHavokInterop executable for direct payload readback')
    source.add_argument('--havok-xml', type=Path, help='Existing XAT animation XML for the candidate PAP')
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--skeleton-xml', type=Path, help='XAT XML of the matching target skeleton')
    target.add_argument('--sklb', type=Path, help='Read the target skeleton with --xat')
    parser.add_argument('--skeleton-index', type=int, help='Zero-based skeleton object index in the skeleton XML')
    parser.add_argument('--track-stats', action='store_true',
                        help='Report local changes, largest steps and end differences for uncompressed tracks')
    parser.add_argument('--output', type=Path, help='Save full JSON, including event IDs and reference lists')
    args = parser.parse_args()
    if args.skeleton_index is not None and not (args.skeleton_xml or args.sklb):
        parser.error('--skeleton-index requires --skeleton-xml or --sklb')
    if args.sklb and not args.xat:
        parser.error('--sklb requires --xat')
    if args.skeleton_xml and not (args.xat or args.havok_xml):
        parser.error('--skeleton-xml requires --xat or --havok-xml')
    if args.track_stats and not (args.xat or args.havok_xml):
        parser.error('--track-stats requires --xat or --havok-xml')
    try:
        protect_inputs(args.output, args.pap, args.reference, args.xat, args.havok_xml, args.skeleton_xml, args.sklb)
        skeleton = read_skeleton(args.skeleton_xml, args.skeleton_index) if args.skeleton_xml else None
        if args.sklb:
            skeleton = embedded_skeleton(args.sklb.read_bytes(), args.xat, args.skeleton_index)
        report = inspect(args.pap, xat=args.xat, havok_xml=args.havok_xml, skeleton=skeleton,
                         track_stats=args.track_stats)
        payload = report['havok']
        if args.sklb:
            payload.update(sklb=args.sklb.name, skeleton_payload_sha256=skeleton['havok_payload_sha256'])
        if args.reference:
            report['comparison'] = changes(inspect(args.reference), report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            for slot in report['slots']:
                del slot['timeline']['entries']
            if payload:
                payload['transform_clips_checked'] = sum(a['transform_samples_checked']
                                                         for a in payload['animations'].values())
                for key in ('animations', 'bindings', 'animation_ids', 'resolved_slots'):
                    del payload[key]
            report['report'] = args.output.name
        print(json.dumps(report, indent=2, allow_nan=False))
        return 1 if payload and payload['errors'] else 0
    except OSError as error:
        filename = Path(error.filename).name if error.filename else 'input file'
        print(f'ERROR: Could not read or write {filename} ({type(error).__name__}).', file=sys.stderr)
    except (ValueError, struct.error, ET.ParseError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
