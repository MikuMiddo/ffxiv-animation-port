"""Small XAT-shaped fixtures. No game data or Blender required."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from scripts.compare_havok_skeletons import compare, read_skeleton


def skeleton_xml(path, rigs, refs=None):
    root = ET.Element("hktagfile")
    for object_id, names in rigs.items():
        skeleton = ET.SubElement(root, "object", type="hkaSkeleton", id=object_id)
        size = str(len(names))
        parents = ET.SubElement(skeleton, "array", name="parentIndices", size=size)
        parents.text = "-1" + " 0" * (len(names) - 1)
        bones = ET.SubElement(skeleton, "array", name="bones", size=size)
        poses = ET.SubElement(skeleton, "array", name="referencePose", size=size)
        for name in names:
            ET.SubElement(ET.SubElement(bones, "struct"), "string", name="name").text = name
            ET.SubElement(poses, "vec12").text = "0 0 0 1 0 0 0 1 1 1 1 0"
    if refs is not None:
        container = ET.SubElement(root, "object", type="hkaAnimationContainer", id="#99")
        members = ET.SubElement(container, "array", name="skeletons", size=str(len(refs)))
        for ref in refs:
            ET.SubElement(members, "ref").text = ref
    ET.ElementTree(root).write(path, encoding="utf-8")
    return path


class SkeletonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.xml = Path(tmp.name) / "rig.xml"
        self.rigs = {"#7": ["source"], "#3": ["root", "tip"]}

    def test_container_selects_target_even_when_mapper_source_is_first(self):
        skeleton_xml(self.xml, self.rigs, ["#3"])
        target = read_skeleton(self.xml)
        self.assertEqual(target["names"], ["root", "tip"])
        self.assertEqual(target["skeleton_index"], 1)
        self.assertEqual(read_skeleton(self.xml, 0)["names"], ["source"])

    def test_ambiguous_and_dangling_refs_do_not_silently_pick_a_rig(self):
        for refs in (None, [], ["#7", "#3"], ["#missing"]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                read_skeleton(skeleton_xml(self.xml, self.rigs, refs))

    def test_cli_accepts_different_xml_indices(self):
        reference = skeleton_xml(self.xml, {"#2": ["root", "tip"]})
        candidate = skeleton_xml(self.xml.with_name("new.xml"), self.rigs)
        tool = Path(__file__).resolve().parents[1] / "scripts/compare_havok_skeletons.py"
        command = [sys.executable, "-B", tool, reference, candidate, "--candidate-index", "1"]
        result = subprocess.run(command, check=True, capture_output=True)
        self.assertTrue(json.loads(result.stdout)["pass"])
        conflict = subprocess.run(command + ["--skeleton-index", "0"], capture_output=True)
        self.assertEqual(conflict.returncode, 2)

    def test_declared_size_is_checked_even_if_all_three_arrays_look_consistent(self):
        skeleton_xml(self.xml, {"#1": ["root"]})
        doc = ET.parse(self.xml)
        doc.find(".//array[@name='referencePose']").set("size", "2")
        doc.write(self.xml)
        with self.assertRaises(ValueError):
            read_skeleton(self.xml)

    def test_allow_extra_keeps_prefix_and_quaternion_sign_equivalence(self):
        a = read_skeleton(skeleton_xml(self.xml, {"#1": ["root", "tip"]}))
        b = read_skeleton(skeleton_xml(self.xml, {"#2": ["root", "tip", "extra"]}))
        b["poses"][1]["quaternion_xyzw"][-1] = -1
        self.assertFalse(compare(a, b)["pass"])
        self.assertTrue(compare(a, b, allow_extra=True)["pass"])
        b["names"][1:] = ["extra", "tip"]
        self.assertFalse(compare(a, b, allow_extra=True)["pass"])
