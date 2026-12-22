"""List VMD 0002 source tracks and independent key ranges without evaluating a pose."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys


SECTIONS = {
    'bones': struct.Struct('<15sI92x'),
    'morphs': struct.Struct('<15sIf'),
    'camera': struct.Struct('<I57x'),
    'light': struct.Struct('<I24x'),
    'shadow': struct.Struct('<I5x'),
    'display_ik': struct.Struct('<IBI'),
}
IK_SWITCH = struct.Struct('<20sB')


def name_info(raw):
    # A name can end in a truncated multibyte character. Do not merge it with another name.
    return {'name': raw.decode('cp932', errors='replace'), 'name_hex': raw.hex()}


def record(track, frame):
    track['keys'] = track.get('keys', 0) + 1
    track['first'] = min(frame, track.get('first', frame))
    track['last'] = max(frame, track.get('last', frame))


def inspect(path):
    path = Path(path)
    data = path.read_bytes()
    version = data[:30].split(b'\0', 1)[0].rstrip(b' ')
    if len(data) < 54 or version != b'Vocaloid Motion Data 0002':
        raise ValueError('Expected VMD 0002 with a model name and bone-key count')
    report = dict(path=path.name, sha256=hashlib.sha256(data).hexdigest(),
                  model=name_info(data[30:50].split(b'\0', 1)[0]), sections={},
                  scope='Raw frame numbers and keys only. No IK, interpolation or mesh evaluation.')
    cursor = 50
    for section, layout in SECTIONS.items():
        if cursor == len(data):
            break  # Some writers omit trailing sections entirely.
        if cursor + 4 > len(data):
            raise ValueError(f'Truncated {section} count')
        count, = struct.unpack_from('<I', data, cursor)
        cursor += 4
        if count > (len(data) - cursor) // layout.size:
            raise ValueError(f'Truncated {section} data ({count} keys declared)')
        summary = {'keys': 0}
        tracks = {}
        for _ in range(count):
            if cursor + layout.size > len(data):
                raise ValueError(f'Truncated {section} key')
            values = layout.unpack_from(data, cursor)
            cursor += layout.size
            if section in ('bones', 'morphs'):
                raw, frame = values[:2]
                key = raw.split(b'\0', 1)[0]
                track = tracks.setdefault(key, {})
                record(track, frame)
                if section == 'morphs':
                    weight = values[2]
                    if not math.isfinite(weight):
                        raise ValueError(f'Non-finite morph weight at frame {frame}')
                    track['min_weight'] = min(weight, track.get('min_weight', weight))
                    track['max_weight'] = max(weight, track.get('max_weight', weight))
            else:
                frame = values[0]
            if section == 'display_ik':
                _, visible, switches = values
                if switches > (len(data) - cursor) // IK_SWITCH.size:
                    raise ValueError(f'Truncated IK switches at frame {frame}')
                summary.setdefault('visibility', []).append([frame, visible])
                for _ in range(switches):
                    raw, enabled = IK_SWITCH.unpack_from(data, cursor)
                    cursor += IK_SWITCH.size
                    key = raw.split(b'\0', 1)[0]
                    track = tracks.setdefault(key, {})
                    track.setdefault('switches', []).append([frame, enabled])
                    record(track, frame)
            record(summary, frame)
        if tracks:
            summary['tracks'] = [dict(name_info(name), **track) for name, track in tracks.items()]
        report['sections'][section] = summary
    report['unparsed_tail_bytes'] = len(data) - cursor
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vmd', type=Path)
    parser.add_argument('--output', type=Path, help='Write full JSON and print only the section ranges')
    args = parser.parse_args()
    try:
        report = inspect(args.vmd)
        if args.output:
            if args.output.exists() and args.output.samefile(args.vmd):
                raise ValueError('Report must not overwrite the VMD')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            for section in report['sections'].values():
                section.pop('tracks', None)
                section.pop('visibility', None)
        print(json.dumps(report, indent=2))
        return 0
    except OSError as error:
        filename = Path(error.filename).name if error.filename else args.vmd.name
        print(f'ERROR: Could not read or write {filename} ({type(error).__name__}).', file=sys.stderr)
    except ValueError as error:
        print(f'ERROR: {error}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
