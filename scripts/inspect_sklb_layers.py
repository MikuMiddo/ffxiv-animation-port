"""Read SKLB hpla animation-layer membership without modifying the input.

Optional XAT skeleton XML must come from the same Havok payload. Reported
unassigned/overlapping bones need target-specific interpretation; this tool
does not choose layers or claim that the game will animate every member.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET

if __package__:
    from .compare_havok_skeletons import read_skeleton
    from .xat_xml import converted_xml, protect_inputs
else:
    from compare_havok_skeletons import read_skeleton
    from xat_xml import converted_xml, protect_inputs


def sklb_header(data):
    if len(data) < 16 or data[:4] != b'blks':
        raise ValueError('Not a supported SKLB (expected on-disk magic blks)')
    version1, version2 = struct.unpack_from('<HH', data, 4)
    if version2 == 0x3133:
        header_size, havok_offset = struct.unpack_from('<II', data, 8)
        if header_size < 24:
            raise ValueError('Invalid new SKLB data-header size')
        layer_offset = (header_size + 15) // 16 * 16
    elif version2 == 0x3132:
        layer_offset, havok_offset = struct.unpack_from('<HH', data, 8)
        header_size = None
    else:
        raise ValueError(f'Unsupported SKLB Version2 0x{version2:04x}')
    if not 12 <= layer_offset < havok_offset < len(data):
        raise ValueError('Layer/Havok offset outside valid file bounds')
    return version1, version2, header_size, layer_offset, havok_offset


def embedded_skeleton(data, xat, index=None):
    offset = sklb_header(data)[-1]
    with converted_xml(xat, data[offset:]) as xml:
        result = read_skeleton(xml, index)
    result['path'] = None  # the temporary XML is no longer present
    result['havok_payload_sha256'] = hashlib.sha256(data[offset:]).hexdigest()
    return result


def inspect(path, skeleton=None, *, xat=None, skeleton_index=None):
    data = Path(path).read_bytes()
    version1, version2, header_size, layer_offset, havok_offset = sklb_header(data)
    if xat:
        skeleton = embedded_skeleton(data, xat, skeleton_index)

    def unpack(fmt, at, end=havok_offset):
        size = struct.calcsize(fmt)
        if at < layer_offset or at + size > end:
            raise ValueError(f'Layer field out of bounds at {at}')
        return struct.unpack_from(fmt, data, at)

    if data[layer_offset:layer_offset + 4] != b'hpla':
        raise ValueError('Declared layer location does not contain hpla')
    count, = unpack('<h', layer_offset + 4)
    if count < 0:
        raise ValueError('Negative layer count')
    offsets = unpack(f'<{count}h', layer_offset + 6)
    table_end = layer_offset + 6 + 2 * count
    names = skeleton['names'] if skeleton else None
    layers, ranges = [], []
    assigned = set()
    memberships = defaultdict(list)
    for number, relative in enumerate(offsets):
        start = layer_offset + relative
        if start < table_end:
            raise ValueError(f'Layer {number} overlaps its offset table')
        layer_id, bone_count = unpack('<ih', start)
        if bone_count < 0:
            raise ValueError(f'Negative bone count in layer {number}')
        indices = list(unpack(f'<{bone_count}h', start + 6))
        end = start + 6 + 2 * bone_count
        if any(start < old_end and end > old_start for old_start, old_end in ranges):
            raise ValueError(f'Layer {number} storage overlaps another layer block')
        ranges.append((start, end))
        duplicates = sorted(i for i, n in Counter(indices).items() if n > 1)
        item = dict(number=number, id=layer_id, relative_offset=relative,
                    count=bone_count, bone_indices=indices,
                    duplicate_indices=duplicates,
                    negative_indices=sorted({i for i in indices if i < 0}))
        if names is not None:
            item['bone_names'] = [names[i] if 0 <= i < len(names) else None for i in indices]
            item['out_of_range_indices'] = sorted({i for i in indices if not 0 <= i < len(names)})
        layers.append(item)
        for i in set(indices):
            assigned.add(i)
            memberships[i].append(dict(number=number, id=layer_id))
    section_end = max([table_end] + [end for _, end in ranges])
    invalid = sorted(i for i in assigned if i < 0 or (names is not None and i >= len(names)))
    report = dict(path=Path(path).name, bytes=len(data),
                  sha256=hashlib.sha256(data).hexdigest(),
                  version1=f'0x{version1:04x}', version2=f'0x{version2:04x}',
                  data_header_size=header_size, layer_offset=layer_offset,
                  layer_section_end=section_end, havok_offset=havok_offset,
                  trailing_layer_padding_bytes=havok_offset - section_end,
                  havok_payload_bytes=len(data) - havok_offset,
                  havok_payload_sha256=hashlib.sha256(data[havok_offset:]).hexdigest(),
                  layer_count=count, layers=layers,
                  invalid_indices=invalid,
                  index_range_pass=False if invalid else (True if names is not None else None),
                  overlapping_memberships=[dict(index=i, layers=ms) for i, ms in sorted(memberships.items()) if len(ms) > 1],
                  structural_parse_pass=True,
                  scope='Read-only SKLB layer structure; membership semantics and game playback are not validated')
    if names is not None:
        missing = sorted(set(range(len(names))) - assigned)
        report.update(skeleton_xml=skeleton['path'], skeleton_bones=len(names),
                      skeleton_source='SKLB readback' if xat else 'External XML, correspondence unverified',
                      skeleton_index=skeleton.get('skeleton_index'), skeleton_id=skeleton.get('skeleton_id'),
                      selection=skeleton.get('selection'),
                      unassigned_indices=missing, unassigned_names=[names[i] for i in missing])
    return report


def compare_memberships(reference, candidate):
    """Compare the layer IDs of each named bone, independently of storage order."""
    def memberships(report):
        if report['index_range_pass'] is not True:
            raise ValueError('Comparing layer membership requires in-range indices in both skeletons')
        layers = report['layers']
        if len(set(layer['id'] for layer in layers)) != len(layers):
            raise ValueError('Duplicate layer IDs make a comparison by ID ambiguous')
        result = {name: [] for name in report['unassigned_names']}
        for layer in layers:
            for name in set(layer['bone_names']):
                result.setdefault(name, []).append(layer['id'])
        return {name: sorted(ids) for name, ids in result.items()}

    before, after = memberships(reference), memberships(candidate)
    return [dict(name=name, reference=before.get(name), candidate=after.get(name))
            for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sklb', type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--skeleton-xml', type=Path)
    source.add_argument('--xat', type=Path, help='Trusted XATHavokInterop executable to read each SKLB directly')
    parser.add_argument('--skeleton-index', type=int, help='Zero-based XML skeleton object index')
    parser.add_argument('--strict-indices', action='store_true',
                        help='Exit 1 if a member index is outside the selected skeleton')
    parser.add_argument('--reference-sklb', type=Path, help='Previous SKLB for comparison by bone name')
    parser.add_argument('--reference-xml', type=Path, help='XAT XML for the previous SKLB')
    parser.add_argument('--reference-index', type=int, help='XML skeleton object index in the reference')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if (args.skeleton_index is not None or args.strict_indices) and not (args.skeleton_xml or args.xat):
        parser.error('--skeleton-index and --strict-indices require --skeleton-xml or --xat')
    if args.reference_xml and args.xat:
        parser.error('--xat reads both SKLB files directly, omit --reference-xml')
    if args.reference_sklb or args.reference_xml or args.reference_index is not None:
        if not args.reference_sklb or not (args.xat or (args.skeleton_xml and args.reference_xml)):
            parser.error('comparison requires --reference-sklb plus --xat or both skeleton XML files')
    try:
        protect_inputs(args.output, args.sklb, args.skeleton_xml, args.reference_sklb, args.reference_xml, args.xat)
        skeleton = read_skeleton(args.skeleton_xml, args.skeleton_index) if args.skeleton_xml else None
        report = inspect(args.sklb, skeleton, xat=args.xat, skeleton_index=args.skeleton_index)
        if args.reference_sklb:
            original = read_skeleton(args.reference_xml, args.reference_index) if args.reference_xml else None
            reference = inspect(args.reference_sklb, original, xat=args.xat, skeleton_index=args.reference_index)
            report['reference'] = reference
            report['same_payload'] = report['havok_payload_sha256'] == reference['havok_payload_sha256']
            if reference['index_range_pass'] and report['index_range_pass']:
                report['membership_changes'] = compare_memberships(reference, report)
            else:
                report['membership_changes'] = None
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        summary = {k: report[k] for k in ['path', 'version2', 'layer_offset', 'havok_offset',
                                        'havok_payload_sha256', 'structural_parse_pass',
                                        'index_range_pass', 'invalid_indices']}
        summary['layers'] = [dict(id=layer['id'], count=layer['count'],
                                  min_index=min(layer['bone_indices'], default=None),
                                  max_index=max(layer['bone_indices'], default=None),
                                  duplicate_indices=layer['duplicate_indices']) for layer in report['layers']]
        if 'skeleton_bones' in report:
            summary.update(skeleton_bones=report['skeleton_bones'], skeleton_source=report['skeleton_source'],
                           skeleton_index=report['skeleton_index'], skeleton_id=report['skeleton_id'],
                           selection=report['selection'],
                           unassigned_count=len(report['unassigned_indices']),
                           unassigned_name_examples=report['unassigned_names'][:20],
                           out_of_range_indices=report['invalid_indices'])
        if args.reference_sklb:
            changes = report['membership_changes']
            summary.update(same_payload=report['same_payload'], reference_invalid_indices=reference['invalid_indices'],
                           membership_change_count=len(changes) if changes is not None else None,
                           membership_change_examples=changes[:20] if changes is not None else None)
        if args.output:
            summary['report'] = args.output.name
        print(json.dumps(summary, ensure_ascii=True, indent=2))
        if args.strict_indices and (report['invalid_indices'] or summary.get('reference_invalid_indices')):
            return 1
        return 0
    except OSError as error:
        filename = Path(error.filename).name if error.filename else "input file"
        print(f"ERROR: Could not read or write {filename} ({type(error).__name__}).", file=sys.stderr)
        return 1
    except (ValueError, struct.error, ET.ParseError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
