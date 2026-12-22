from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.inspect_pap import inspect as inspect_pap
from scripts.inspect_sklb_layers import inspect as inspect_layers
from scripts.xat_xml import converted_xml, protect_inputs
from test_havok_animation import XML
from test_pap import pap, timeline
from test_skeletons import skeleton_xml
from test_sklb_layers import sklb


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def test_readback_uses_exact_sections_and_discards_temporary_xml(self):
        rig = self.directory / 'target.sklb'
        motion = self.directory / 'target.pap'
        rig.write_bytes(sklb([(1, [0])]))
        motion.write_bytes(pap([timeline()], payload=b'motion data'))
        outputs = []

        def convert(args, **kwargs):
            exe, command, source, dest = args
            self.assertEqual(command, 'toXMLFile')
            self.assertEqual(Path(exe), Path(sys.executable).resolve())
            self.assertTrue(Path(source).is_absolute())
            outputs.append(Path(dest))
            if len(outputs) == 1:
                self.assertEqual(Path(source).read_bytes(), b'opaque payload')
                skeleton_xml(Path(dest), {'#1': ['source'], '#2': ['root']}, ['#2'])
            else:
                self.assertEqual(Path(source).read_bytes(), b'motion data\0\0\0')
                Path(dest).write_text(XML, encoding='utf-8')
            return subprocess.CompletedProcess(args, 0)

        with patch('scripts.xat_xml.subprocess.run', side_effect=convert):
            self.assertEqual(inspect_layers(rig, xat=sys.executable)['skeleton_id'], '#2')
            self.assertEqual(inspect_pap(motion, xat=sys.executable)['havok']['animation_count'], 2)
        self.assertTrue(all(not p.exists() for p in outputs))

    def test_missing_output_does_not_reuse_stale_xml(self):
        with patch('scripts.xat_xml.subprocess.run', return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaises(ValueError), converted_xml(sys.executable, b'data'):
                self.fail('missing output should not reach the reader')

    def test_report_cannot_write_through_a_hard_link_to_an_input(self):
        original = self.directory / 'source.xml'
        original.write_bytes(b'original')
        alias = self.directory / 'report.json'
        try:
            alias.hardlink_to(original)
        except (OSError, AttributeError):
            self.skipTest('Hard links unavailable')
        with self.assertRaises(ValueError):
            protect_inputs(alias, None, original)
