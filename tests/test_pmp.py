import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from scripts.inspect_pmp import inspect


LOOP = 'chara/demo/loop.pap'


def group(kind, *files, default=0):
    return dict(Type=kind, DefaultSettings=default,
                Options=[dict(Name=name, Files={LOOP: name}) for name in files])


class PackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'demo.pmp'
        self.cmd = [sys.executable, '-B', Path(__file__).resolve().parents[1] / 'scripts/inspect_pmp.py', self.path]

    def write(self, *groups, raw=None):
        meta = dict(FileVersion=4, DefaultData={'Files': {LOOP: 'base.pap'}}, Groups=groups)
        with zipfile.ZipFile(self.path, 'w') as z:
            z.writestr('meta.json', raw or json.dumps(meta))
            for name in ['base.pap', 'face.pap', 'ears.pap', 'both.pap', 'audio/on.scd']:
                z.writestr(name, b'fixture')

    def test_alternatives_in_one_single_group_and_a_separate_audio_option(self):
        variants = group('Single', 'base.pap', 'ears.pap', 'face.pap', 'both.pap', default=3)
        audio = group('Multi', 'on.scd', default=1)
        audio['Options'][0]['Files'] = {'sound/song.scd': 'audio\\on.scd'}
        self.write(variants, audio)
        result = inspect(self.path)
        self.assertFalse(result['missing_files'] or result['overlaps'])
        self.assertEqual([r['selected'] for r in result['option_files'][LOOP]], [False, False, False, True])
        self.assertEqual(result['default_files'], {LOOP: 'base.pap'})

    def test_same_game_path_across_groups_even_with_different_slashes_and_case(self):
        face = group('Single', 'face.pap', 'both.pap')
        ears = group('Multi', 'ears.pap', default=1)
        ears['Options'][0]['Files'] = {LOOP.upper().replace('/', '\\'): 'ears.pap'}
        self.write(face, ears)
        report = inspect(self.path)
        self.assertEqual([item['active_by_default'] for item in report['overlaps']], [True, False])
        self.assertEqual(subprocess.run(self.cmd, capture_output=True).returncode, 0)
        output = self.path.with_suffix('.json')
        proc = subprocess.run(self.cmd + ['--strict-overlaps', '--output', output], capture_output=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(output.read_text(encoding='utf-8')), report)

    def test_multi_uses_a_bitmask_and_same_file_is_not_a_conflict(self):
        self.write(group('Multi', 'face.pap', 'ears.pap', 'face.pap', default=6))
        result = inspect(self.path)
        self.assertEqual([r['selected'] for r in result['option_files'][LOOP]], [False, True, True])
        self.assertEqual([r['active_by_default'] for r in result['overlaps']], [False, True])

    def test_missing_file_and_unsupported_group_do_not_silently_pass(self):
        self.write(group('Single', 'missing.pap'), group('Other', 'base.pap'))
        proc = subprocess.run(self.cmd, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertEqual(report['unchecked_groups'], [{'group': 1, 'type': 'Other'}])
        self.assertEqual(report['missing_files'][0]['file'], 'missing.pap')

    def test_invalid_defaults_and_ambiguous_json_are_rejected(self):
        for kind, default in [('Single', 2), ('Multi', 4), ('Multi', -1), ('Single', False)]:
            self.write(group(kind, 'base.pap', 'face.pap', default=default))
            with self.subTest(kind=kind, default=default), self.assertRaisesRegex(ValueError, 'DefaultSettings'):
                inspect(self.path)
        for raw in ['{}', '{"DefaultData":{},"DefaultData":{}}', '{"DefaultData":{},"Groups":{}}']:
            self.write(raw=raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                inspect(self.path)

    def test_cli_protects_original_and_does_not_extract_members(self):
        self.write(group('Single', 'base.pap'))
        before = self.path.read_bytes()
        self.assertEqual(subprocess.run(self.cmd + ['--output', self.path], capture_output=True).returncode, 2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
