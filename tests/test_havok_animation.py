import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts import inspect_pap
from test_pap import pap, timeline
from test_skeletons import skeleton_xml


# XML object order, animation slot order and binding order deliberately differ.
XML = '''<hktagfile>
 <object type="hkaAnimationContainer" id="#1">
  <array name="animations" size="2"><ref>#7</ref><ref>#3</ref></array>
  <array name="bindings" size="2"><ref>#9</ref><ref>#5</ref></array>
 </object>
 <object type="hkaSplineCompressedAnimation" id="#3">
  <real name="duration">0.5</real><int name="numberOfTransformTracks">1</int>
 </object>
 <object type="hkaInterleavedUncompressedAnimation" id="#7">
  <real name="duration">x3f800000</real><int name="numberOfTransformTracks">1</int>
  <array name="transforms" size="2">
   <vec12>0 0 0 1 0 0 0 1 1 1 1 0</vec12>
   <vec12>x00000000 0 0 0 0 0 0 xbf800000 1 1 1 0</vec12>
  </array>
 </object>
 <object type="hkaAnimationBinding" id="#5">
  <ref name="animation">#7</ref><array name="transformTrackToBoneIndices" size="1">1</array>
 </object>
 <object type="hkaAnimationBinding" id="#9">
  <ref name="animation">#3</ref><array name="transformTrackToBoneIndices" size="1">0</array>
 </object>
</hktagfile>'''


class AnimationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pap = Path(tmp.name) / 'clip.pap'
        self.xml = Path(tmp.name) / 'payload.xml'
        self.pap.write_bytes(pap([timeline(), timeline()], indices=[0, 0]))
        self.xml.write_text(XML, encoding='utf-8')
        self.skeleton = skeleton_xml(Path(tmp.name) / 'rig.xml', {'#2': ['root', 'tip']})

    def inspect(self):
        return inspect_pap.inspect(self.pap, havok_xml=self.xml,
                                   skeleton=inspect_pap.read_skeleton(self.skeleton))['havok']

    def test_binding_reference_takes_priority_over_object_order(self):
        result = self.inspect()
        self.assertEqual(result['errors'], [])
        self.assertTrue(result['warnings'])
        self.assertEqual(result['animations']['#7']['frames'], 2)
        self.assertEqual(result['animations']['#7']['duration_seconds'], 1.0)
        self.assertEqual(result['animations']['#7']['max_quaternion_norm_error'], 0)
        self.assertFalse(result['animations']['#3']['transform_samples_checked'])
        self.assertEqual(result['bindings'][1]['bone_names'], ['tip'])
        self.assertEqual([s['binding_indices'] for s in result['resolved_slots']], [[1], [1]])

    def test_negative_or_missing_slots_are_never_resolved_by_python_indexing(self):
        self.pap.write_bytes(pap([timeline(), timeline()], indices=[-1, 2]))
        report = self.inspect()
        self.assertEqual(len(report['errors']), 2)
        self.assertTrue(all(r['animation'] is None for r in report['resolved_slots']))

    def test_cli_writes_details_on_binding_error(self):
        self.xml.write_text(XML.replace('>1</array>', '>2</array>'), encoding='utf-8')
        tool = Path(__file__).resolve().parents[1] / 'scripts/inspect_pap.py'
        output = self.xml.with_suffix('.json')
        result = subprocess.run([sys.executable, '-B', tool, self.pap, '--havok-xml', self.xml,
                                 '--skeleton-xml', self.skeleton, '--output', output], capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(json.loads(result.stdout)['havok']['errors'])
        self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['havok']['bindings'][1]['bone_names'], [None])

    def test_broken_xml_arrays_bad_values_and_missing_bindings(self):
        for old, new in [('xbf800000', 'x7fc00000'), ('xbf800000', '0'),
                         ('x00000000', 'x00000000 NaN'), ('size="2"', 'size="9"'), ('#7</ref>', '#55</ref>')]:
            self.xml.write_text(XML.replace(old, new), encoding='utf-8')
            with self.subTest(value=new), self.assertRaises(ValueError):
                self.inspect()
        self.xml.write_text(XML.replace('name="animation">#7', 'name="animation">#3'), encoding='utf-8')
        self.assertTrue(self.inspect()['errors'])
