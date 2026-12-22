import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from scripts import inspect_pap


def timeline(name='clip', linked=(4, 5, 6, 7)):
    """One actor, one track, motion, a face window and two cues for the same sound."""
    data = bytearray(12)

    def entry(tag, fmt, *values):
        start = len(data)
        payload = struct.pack('<' + fmt, *values)
        data.extend(struct.pack('<4sI', tag, 8 + len(payload)) + payload)
        return start

    def attach(start, field, value):
        struct.pack_into('<I', data, start + field, len(data) - start - 8)
        data.extend(value)

    entry(b'TMDH', '4h', 1, 0, 75, 3)
    actors = entry(b'TMAL', '2I', 0, 1)
    actor = entry(b'TMAC', 'hh4I', 2, 0, 0, 0, 0, 1)
    track = entry(b'TMTR', 'hh3I', 3, 0, 0, len(linked), 0)
    motion = entry(b'C009', 'hh3I', 4, 0, 75, 0, 0)
    face = entry(b'C010', 'hh3Iff2I', 5, 2, 30, 0, 1, 2.25, 17.5, 0, 0)
    sound1 = entry(b'C063', 'hh5I', 6, 5, 1, 0, 0, 0, 1)
    sound2 = entry(b'C063', 'hh5I', 7, 28, 1, 0, 0, 0, 1)
    attach(actors, 8, struct.pack('<h', 2))
    attach(actor, 20, struct.pack('<h', 3))
    attach(track, 12, struct.pack(f'<{len(linked)}h', *linked))
    attach(motion, 20, name.encode() + b'\0')
    attach(face, 32, b'blink\0')
    attach(sound1, 20, b'a.scd\0')
    attach(sound2, 20, b'a.scd\0')
    struct.pack_into('<4sII', data, 0, b'TMLB', len(data), 8)
    return data


def pap(blocks, indices=None, payload=b'opaque payload'):
    # Leave a gap before and after the table. Readers must honor the actual offsets.
    indices = list(range(len(blocks))) if indices is None else indices
    table = b''.join(struct.pack('<32shhi', b'clip', 7, index, 1) for index in indices)
    data = bytearray(32) + table + b'\0\0' + payload
    data.extend(bytes(-len(data) % 4))
    struct.pack_into('<4sIhhBBiii', data, 0, b'pap ', 0x20001, len(blocks), 312, 3, 2,
                     32, 34 + len(table), len(data))
    for block in blocks:
        data.extend(bytes(-len(data) % 4))
        data.extend(block)
    return data


class PapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'two slots.pap'

    def read(self, data):
        self.path.write_bytes(data)
        return inspect_pap.inspect(self.path)

    def test_keeps_shared_havok_indices_and_per_slot_timelines(self):
        r = self.read(pap([timeline(), timeline('other')], [0, 0]))
        self.assertEqual((r['model_id'], r['skeleton_type'], r['variant']), (312, 3, 2))
        self.assertEqual([s['havok_index'] for s in r['slots']], [0, 0])
        t = r['slots'][1]['timeline']
        self.assertEqual(t['offset'] % 4, 0)
        self.assertEqual(t['other_c009_paths'], ['other'])
        face = t['entries'][5]
        self.assertEqual((face['time'], face['animation_start'], face['animation_end']), (2, 2.25, 17.5))

    def test_lost_repeated_cue_still_in_file(self):
        old = self.read(pap([timeline(), timeline()]))
        new = self.read(pap([timeline(), timeline(linked=[4, 5, 6])]))
        diff = inspect_pap.changes(old, new)
        self.assertTrue(diff['prefix_unchanged'])
        self.assertEqual(len(diff['slot_changes']), 1)
        slot = diff['slot_changes'][0]
        self.assertEqual(slot['slot'], 1)
        self.assertEqual(slot['lost_links'], [{'tag': 'C063', 'path': 'a.scd', 'count': 1}])
        self.assertEqual(new['slots'][1]['timeline']['unlinked_command_ids'], [7])

    def test_unlinked_actor_disconnects_all_descendants(self):
        block = timeline()
        struct.pack_into('<I', block, block.index(b'TMAL') + 12, 0)
        t = self.read(pap([block]))['slots'][0]['timeline']
        self.assertEqual(t['unlinked_command_ids'], [4, 5, 6, 7])

    def test_bad_references_and_sizes_cannot_read_into_the_next_slot(self):
        for tag, field, fmt, value in [(b'C063', 20, 'i', len(timeline())), (b'C010', 32, 'i', -8),
                                       (b'TMTR', 16, 'I', 0xffffffff), (b'C009', 4, 'I', 12),
                                       (b'C010', 8, 'h', 4), (b'C010', 24, 'f', float('nan')),
                                       (b'TMLB', 8, 'I', 9)]:
            block = timeline()
            struct.pack_into('<' + fmt, block, block.index(tag) + field, value)
            with self.subTest(tag=tag, field=field), self.assertRaisesRegex(ValueError, 'slot 0'):
                self.read(pap([block, timeline()]))
        for block in (timeline(linked=[20]), timeline(linked=[2]), timeline()[:-1] + b'X'):
            with self.assertRaises(ValueError):
                self.read(pap([block, timeline()]))

    def test_truncated_or_misplaced_sections_are_rejected(self):
        data = pap([timeline()])
        for variant in (data[:20], data[:-1], data + b'TMLB', data[:18] + bytes(4) + data[22:]):
            with self.assertRaises(ValueError):
                self.read(variant)

    def test_output_never_replaces_the_reference(self):
        original = pap([timeline()])
        self.path.write_bytes(original)
        other = self.path.with_name('new.pap')
        other.write_bytes(pap([timeline(linked=[5])]))
        tool = Path(__file__).resolve().parents[1] / 'scripts/inspect_pap.py'
        command = [sys.executable, '-B', tool, other, '--reference', self.path, '--output']
        self.assertEqual(subprocess.run(command + [self.path], capture_output=True).returncode, 2)
        self.assertEqual(self.path.read_bytes(), original)
        output = self.path.with_suffix('.json')
        result = subprocess.run(command + [output], capture_output=True, check=True)
        self.assertTrue(json.loads(result.stdout)['comparison']['prefix_unchanged'])
        report = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(len(report['slots'][0]['timeline']['entries']), 8)
