"""Find PMP file overrides that can be selected together. Never installs or extracts a mod."""

import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys
import zipfile


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key!r}')
        result[key] = value
    return result


def inspect(path):
    with zipfile.ZipFile(path) as archive:
        files = [entry.filename.replace('\\', '/') for entry in archive.infolist() if not entry.is_dir()]
        names = set(files)
        if len(names) != len(files):
            raise ValueError('Ambiguous duplicate archive paths')
        if 'meta.json' not in names:
            raise ValueError('Expected meta.json at the root of the PMP')
        meta = json.loads(archive.read('meta.json').decode('utf-8-sig'), object_pairs_hook=unique_fields)
    if not isinstance(meta, dict) or not isinstance(meta.get('DefaultData'), dict):
        raise ValueError('Expected the embedded DefaultData layout in meta.json')
    groups = meta.get('Groups', [])
    if not isinstance(groups, list):
        raise ValueError('Expected a Groups array')
    missing, skipped, overlaps = [], [], []
    by_path = defaultdict(list)

    def mappings(owner, label):
        entries = owner.get('Files', {})
        if not isinstance(entries, dict):
            raise ValueError(f'{label}: expected Files to be an object')
        values = {}
        for key, value in entries.items():
            game = key.replace('\\', '/').casefold()
            if not game or game in values:
                raise ValueError(f'{label}: empty or duplicate game path {game!r}')
            if not isinstance(value, str) or not value:
                raise ValueError(f'{label}: invalid file for {game!r}')
            inner = value.replace('\\', '/')
            values[game] = inner
            if inner not in names:
                missing.append(dict(source=label, game_path=game, file=inner))
        return values

    base = mappings(meta['DefaultData'], 'DefaultData')
    for gi, group in enumerate(groups):
        label = f'Groups[{gi}]'
        if not isinstance(group, dict):
            raise ValueError(f'{label}: expected an object')
        kind = group.get('Type')
        if kind not in ('Single', 'Multi'):
            skipped.append(dict(group=gi, type=kind))
            continue
        options, default = group.get('Options'), group.get('DefaultSettings', 0)
        if not isinstance(options, list) or not options:
            raise ValueError(f'{label}: expected nonempty Options')
        limit = len(options) if kind == 'Single' else 1 << len(options)
        if type(default) is not int or not 0 <= default < limit:
            raise ValueError(f'{label}: {kind} DefaultSettings out of range')
        for oi, option in enumerate(options):
            source = f'{label}.Options[{oi}]'
            if not isinstance(option, dict):
                raise ValueError(f'{source}: expected an object')
            selected = default == oi if kind == 'Single' else bool(default & (1 << oi))
            for game, inner in mappings(option, source).items():
                by_path[game].append(dict(group=gi, group_name=group.get('Name'), option=oi,
                                          option_name=option.get('Name'), file=inner, selected=selected))

    # A Single group's alternatives exclude one another. Different groups may coexist.
    for game, entries in by_path.items():
        for a, b in combinations(entries, 2):
            if a['group'] == b['group'] and groups[a['group']]['Type'] == 'Single':
                continue
            if a['file'] != b['file']:
                overlaps.append(dict(game_path=game, options=[a, b],
                                     active_by_default=a['selected'] and b['selected']))
    return dict(path=Path(path).name, file_version=meta.get('FileVersion'), default_files=base,
                option_files=dict(by_path), missing_files=missing, overlaps=overlaps,
                unchecked_groups=skipped,
                scope='Embedded Files only. No priority resolution, swaps, content checks or game playback.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pmp', type=Path)
    parser.add_argument('--strict-overlaps', action='store_true', help='Also fail on potential option overlaps')
    parser.add_argument('--output', type=Path, help='Write a full file map and print a summary')
    args = parser.parse_args()
    try:
        if args.output and args.output.exists() and args.output.samefile(args.pmp):
            raise ValueError('Report must not overwrite the PMP')
        report = inspect(args.pmp)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            del report['default_files'], report['option_files']
        print(json.dumps(report, indent=2))
        if report['missing_files'] or report['unchecked_groups'] or (args.strict_overlaps and report['overlaps']):
            return 1
        return 0
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
