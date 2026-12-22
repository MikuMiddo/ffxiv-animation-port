import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from scripts.inspect_sklb_layers import compare_memberships, inspect
from test_skeletons import skeleton_xml


def sklb(layers, legacy=False):
    offset = 12 if legacy else 32
    table = bytearray(struct.pack('<4sh', b'hpla', len(layers)) + bytes(2 * len(layers)))
    for number, (layer_id, indices) in enumerate(layers):
        struct.pack_into('<h', table, 6 + 2 * number, len(table))
        table.extend(struct.pack(f'<ih{len(indices)}h', layer_id, len(indices), *indices))
    if legacy:
        header = struct.pack('<4s4sHH', b'blks', b'0021', offset, offset + len(table))
    else:
        header = struct.pack('<4s4sII', b'blks', b'0031', 24, offset + len(table)).ljust(offset, b'\0')
    return header + table + b'opaque payload'


class LayerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'target.sklb'

    def read(self, layers, names=None, legacy=False):
        self.path.write_bytes(sklb(layers, legacy))
        return inspect(self.path, {'path': 'test.xml', 'names': names} if names else None)

    def test_missing_xml_reports_unknown_upper_bound_but_still_detects_negative(self):
        self.assertIsNone(self.read([(1, [999])])['index_range_pass'])
        report = self.read([(1, [-1, 999])], legacy=True)
        self.assertFalse(report['index_range_pass'])
        self.assertEqual(report['invalid_indices'], [-1])

    def test_reordered_bones_preserve_memberships_only_if_indices_follow(self):
        old = self.read([(7, [0, 0]), (9, [0, 1])], ['a', 'b'], legacy=True)
        moved = self.read([(9, [1, 0]), (7, [1])], ['b', 'a'])
        self.assertEqual(compare_memberships(old, moved), [])
        stale = self.read([(7, [0]), (9, [0, 1])], ['b', 'a', 'new'])
        self.assertEqual(compare_memberships(old, stale), [
            {'name': 'a', 'reference': [7, 9], 'candidate': [9]},
            {'name': 'b', 'reference': [9], 'candidate': [7, 9]},
            {'name': 'new', 'reference': None, 'candidate': []},
        ])
        self.assertEqual(old['layers'][0]['duplicate_indices'], [0])
        self.assertTrue(old['index_range_pass'])

    def test_cannot_use_broken_layer_offset(self):
        data = bytearray(sklb([(1, [0])]))
        struct.pack_into('<h', data, 32 + 6, 1)
        self.path.write_bytes(data)
        with self.assertRaises(ValueError):
            inspect(self.path)

    def test_strict_mode_returns_failure_and_full_report_for_invalid_index(self):
        self.path.write_bytes(sklb([(1, [0, -1, 2])]))
        xml = skeleton_xml(self.path.with_suffix('.xml'), {'#1': ['root', 'tip']})
        report = self.path.with_suffix('.json')
        tool = Path(__file__).resolve().parents[1] / 'scripts/inspect_sklb_layers.py'
        cmd = [sys.executable, '-B', tool, self.path, '--skeleton-xml', xml, '--output', report]
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        result = subprocess.run(cmd + ['--strict-indices'], capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['invalid_indices'], [-1, 2])
        layer = json.loads(report.read_text(encoding='utf-8'))['layers'][0]
        self.assertEqual(layer['bone_names'], ['root', None, None])
