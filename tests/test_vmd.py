import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from scripts.inspect_vmd import inspect


HEADER = struct.pack('<30s20s', b'Vocaloid Motion Data 0002', b'test')


def motion():
    samples = [('左足ＩＫ', 12), ('左足ＩＫ', 0), ('指', 20)]
    data = HEADER + struct.pack('<I', len(samples))
    for name, frame in samples:
        data += struct.pack('<15sI7f64x', name.encode('cp932'), frame, 0, 0, 0, 0, 0, 0, 1)
    data += struct.pack('<I', 2)
    for frame, value in [(9, 1.0), (25, 0.0)]:
        data += struct.pack('<15sIf', '笑い'.encode('cp932'), frame, value)
    data += struct.pack('<II57xII24xII5x', 1, 90, 1, 50, 1, 45)
    data += struct.pack('<IIBI20sB', 1, 17, 1, 1, '左足ＩＫ'.encode('cp932'), 0)
    return data


class VmdTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'motion.vmd'

    def read(self, data):
        self.path.write_bytes(data)
        return inspect(self.path)

    def test_ranges_do_not_depend_on_key_order_or_camera_length(self):
        sections = self.read(motion())['sections']
        self.assertEqual([sections[k]['last'] for k in ('bones', 'morphs', 'camera', 'light', 'shadow')],
                         [20, 25, 90, 50, 45])
        foot, finger = sections['bones']['tracks']
        self.assertEqual((foot['name'], foot['first'], foot['last']), ('左足ＩＫ', 0, 12))
        self.assertEqual(finger['last'], 20)
        self.assertEqual(sections['morphs']['tracks'][0]['max_weight'], 1)
        self.assertEqual(sections['display_ik']['tracks'][0]['switches'], [[17, 0]])

    def test_omitted_and_empty_sections_are_distinct(self):
        report = self.read(HEADER + struct.pack('<III', 0, 0, 0))
        self.assertEqual(report['sections']['camera'], {'keys': 0})
        self.assertNotIn('light', report['sections'])
        self.assertEqual(self.read(motion() + b'extra')['unparsed_tail_bytes'], 5)

    def test_truncated_multibyte_names_stay_separate(self):
        names = [b'a' * 14 + last_byte for last_byte in (b'\x81', b'\x82')]
        data = HEADER + struct.pack('<I', 2)
        for frame, name in enumerate(names):
            data += struct.pack('<15sI92x', name, frame)
        tracks = self.read(data)['sections']['bones']['tracks']
        self.assertEqual([t['name_hex'] for t in tracks], [name.hex() for name in names])
        self.assertEqual(tracks[0]['name'], tracks[1]['name'])

    def test_nonfinite_weight_and_incomplete_ik_list_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'weight at frame 42'):
            self.read(HEADER + struct.pack('<II15sIf', 0, 1, b'blink', 42, float('nan')))
        with self.assertRaisesRegex(ValueError, 'IK switches at frame 17'):
            self.read(motion()[:-1])

    def test_rejects_unsupported_version_and_incomplete_counted_records(self):
        for sample in (motion().replace(b'0002', b'0001'), motion().replace(b'0002\0', b'00020'),
                       HEADER + b'\xff' * 4, HEADER + bytes(7)):
            with self.assertRaises(ValueError):
                self.read(sample)

    def test_cli_recognizes_camera_only_file_and_protects_input(self):
        data = HEADER + struct.pack('<IIII57x', 0, 0, 1, 60)
        self.path.write_bytes(data)
        tool = Path(__file__).resolve().parents[1] / 'scripts/inspect_vmd.py'
        cmd = [sys.executable, '-B', tool, self.path, '--output']
        result = subprocess.run(cmd + [self.path.with_suffix('.json')], check=True, capture_output=True)
        sections = json.loads(result.stdout)['sections']
        self.assertEqual((sections['bones']['keys'], sections['camera']['last']), (0, 60))
        self.assertEqual(subprocess.run(cmd + [self.path], capture_output=True).returncode, 2)
        self.assertEqual(self.path.read_bytes(), data)
