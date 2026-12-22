"""Compare reference skeletons in XAT Havok tagfile XML. Never edits inputs."""

import argparse
import json
import math
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET

if __package__:
    from .xat_xml import protect_inputs
else:
    from xat_xml import protect_inputs


def member(element, name):
    result = next((x for x in element if x.get("name") == name), None)
    if result is None:
        raise ValueError(f"Missing XML member: {name}")
    return result


def real(token):
    if token.startswith('x') and len(token) == 9:
        value = struct.unpack('>f', bytes.fromhex(token[1:]))[0]
    else:
        value = float(token)
    if not math.isfinite(value):
        raise ValueError("Non-finite Havok real")
    return value


def vector(element):
    text = " ".join(element.itertext()).translate(str.maketrans("(),", "   "))
    values = [real(token) for token in text.split()]
    if len(values) != 12:
        raise ValueError("Expected one finite vec12 entry")
    return {"translation": values[:3], "quaternion_xyzw": values[4:8],
            "scale": values[8:11]}


def select_skeleton(document, index, display_path):
    """Keep explicit indices in XML order, including skeletons used only by mappers."""
    skeletons = [x for x in document.iter("object") if x.get("type") == "hkaSkeleton"]
    if not skeletons:
        raise ValueError(f"{display_path}: no hkaSkeleton in XAT tagfile XML; convert HKX to XML first")
    if index is not None:
        if not 0 <= index < len(skeletons):
            raise ValueError(f"{display_path}: skeleton index out of range")
        return index, skeletons[index], "explicit"

    containers = [x for x in document.iter("object") if x.get("type") == "hkaAnimationContainer"]
    if not containers and len(skeletons) == 1:
        return 0, skeletons[0], "single_object"
    if len(containers) == 1:
        # A mapper may introduce several other hkaSkeleton objects before the real one.
        refs = member(containers[0], "skeletons")
        check_size(refs, len(refs))
        if len(refs) == 1 and refs[0].tag == "ref":
            target = (refs[0].text or "").strip()
            matches = [i for i, s in enumerate(skeletons) if target and s.get("id") == target]
            if len(matches) != 1:
                raise ValueError(f"{display_path}: invalid skeleton reference {target!r}")
            return matches[0], skeletons[matches[0]], "container"
    choices = ", ".join(f"{i}={s.get('id', '?')}" for i, s in enumerate(skeletons))
    raise ValueError(f"{display_path}: select a skeleton by XML index ({choices}) with --skeleton-index")


def check_size(array, actual):
    declared = array.get("size")
    if declared is not None and int(declared) != actual:
        raise ValueError(f"{array.get('name')}: size {declared} does not match {actual} entries")


def read_skeleton(path, index=None):
    display_path = Path(path).name
    selected, skeleton, selection = select_skeleton(ET.parse(path).getroot(), index, display_path)
    bones = member(skeleton, "bones")
    parent_indices = member(skeleton, "parentIndices")
    reference_pose = member(skeleton, "referencePose")
    names = [(member(x, "name").text or "") for x in bones]
    parents = [int(x) for x in (parent_indices.text or "").split()]
    check_size(bones, len(names))
    check_size(parent_indices, len(parents))
    check_size(reference_pose, len(reference_pose))
    poses = [vector(x) for x in reference_pose]
    if not names or len(names) != len(parents) or len(names) != len(poses):
        raise ValueError(f"{display_path}: mismatched or empty bones, parents, referencePose")
    if any(not n for n in names) or len(set(names)) != len(names):
        raise ValueError(f"{display_path}: empty or duplicate bone names")
    for i, parent in enumerate(parents):
        if parent < -1 or parent >= len(names) or parent == i:
            raise ValueError(f"{display_path}: invalid parent for {names[i]}")
        seen = {i}
        cursor = parent
        while cursor != -1:
            if cursor in seen:
                raise ValueError(f"{display_path}: cyclic parent hierarchy")
            if not 0 <= cursor < len(parents):
                raise ValueError(f"{display_path}: parent index out of range")
            seen.add(cursor)
            cursor = parents[cursor]
    for name, pose in zip(names, poses):
        norm = math.sqrt(sum(x*x for x in pose["quaternion_xyzw"]))
        if norm < 1e-10:
            raise ValueError(f"{display_path}: zero quaternion for {name}")
    return {"path": display_path, "skeleton_index": selected,
            "skeleton_id": skeleton.get("id"), "selection": selection,
            "names": names, "parents": parents, "poses": poses}


def compare(reference, candidate, allow_extra=False, tolerance=1e-5):
    a, b = reference, candidate
    lookup = {n: i for i, n in enumerate(b["names"])}
    missing = [n for n in a["names"] if n not in lookup]
    reference_names = set(a["names"])
    added = [n for n in b["names"] if n not in reference_names]
    order_pass = (b["names"][:len(a["names"])] == a["names"]
                  and (allow_extra or len(a["names"]) == len(b["names"])))
    index_changes, hierarchy_changes, changes = [], [], []
    maxima = {"translation": 0.0, "quaternion_component": 0.0, "scale": 0.0}
    for i, name in enumerate(a["names"]):
        if name not in lookup:
            continue
        j = lookup[name]
        if i != j:
            index_changes.append({"name": name, "reference": i, "candidate": j})
        pa = a["names"][a["parents"][i]] if a["parents"][i] != -1 else None
        pb = b["names"][b["parents"][j]] if b["parents"][j] != -1 else None
        if pa != pb:
            hierarchy_changes.append({"name": name, "reference": pa, "candidate": pb})
        x, y = a["poses"][i], b["poses"][j]
        qa, qb = x["quaternion_xyzw"], y["quaternion_xyzw"]
        dot = sum(u*v for u, v in zip(qa, qb))
        qb_aligned = [-v for v in qb] if dot < 0 else qb
        errors = {
            "translation": max(abs(u-v) for u, v in zip(x["translation"], y["translation"])),
            "quaternion_component": max(abs(u-v) for u, v in zip(qa, qb_aligned)),
            "scale": max(abs(u-v) for u, v in zip(x["scale"], y["scale"]))}
        for key, error in errors.items():
            maxima[key] = max(maxima[key], error)
        if any(v > tolerance for v in errors.values()):
            norm_product = math.sqrt(sum(v*v for v in qa) * sum(v*v for v in qb))
            angle = 2*math.acos(min(1.0, abs(dot)/norm_product))
            changes.append({"name": name, "max_abs_errors": errors,
                            "rotation_error_degrees": math.degrees(angle),
                            "reference": x, "candidate": y})
    hierarchy_pass = not missing and not hierarchy_changes
    pose_pass = not missing and not changes
    return {
        "reference": a["path"], "candidate": b["path"], "allow_extra": allow_extra,
        "skeletons": {side: {k: sk.get(k) for k in ("skeleton_index", "skeleton_id", "selection")}
                      for side, sk in (("reference", a), ("candidate", b))},
        "tolerance": tolerance, "reference_bones": len(a["names"]),
        "candidate_bones": len(b["names"]), "missing_bones": missing, "added_bones": added,
        "index_changes": index_changes, "hierarchy_changes": hierarchy_changes,
        "reference_pose_changes": changes, "max_abs_errors": maxima,
        "name_order_pass": order_pass, "hierarchy_pass": hierarchy_pass,
        "reference_pose_pass": pose_pass,
        "pass": order_pass and hierarchy_pass and pose_pass,
        "scope": "Local reference T/Q/S, names, order and parents only; not mesh, animation or game validation"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("candidate")
    parser.add_argument("--skeleton-index", type=int, help="Zero-based XML skeleton object index for both files")
    parser.add_argument("--reference-index", type=int, help="XML skeleton object index in the reference")
    parser.add_argument("--candidate-index", type=int, help="XML skeleton object index in the candidate")
    parser.add_argument("--allow-extra", action="store_true",
                        help="Allow new bones appended after the unchanged reference prefix")
    parser.add_argument("--tolerance", type=float, default=1e-5,
                        help="Absolute component tolerance in the XML's existing units (default 1e-5)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.tolerance < 0 or not math.isfinite(args.tolerance):
        parser.error("--tolerance must be finite and non-negative")
    if args.skeleton_index is not None:
        if args.reference_index is not None or args.candidate_index is not None:
            parser.error("use --skeleton-index or per-file indices, not both")
        args.reference_index = args.candidate_index = args.skeleton_index
    try:
        report = compare(read_skeleton(args.reference, args.reference_index),
                         read_skeleton(args.candidate, args.candidate_index),
                         args.allow_extra, args.tolerance)
        if args.output:
            protect_inputs(args.output, args.reference, args.candidate)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        summary = {k: report[k] for k in ("pass", "skeletons", "name_order_pass", "hierarchy_pass",
                   "reference_pose_pass", "max_abs_errors", "missing_bones", "added_bones")}
        summary.update(index_change_count=len(report['index_changes']),
                       index_change_examples=report['index_changes'][:20])
        print(json.dumps(summary, ensure_ascii=True, indent=2))
        return 0 if report["pass"] else 1
    except OSError as error:
        filename = Path(error.filename).name if error.filename else "input file"
        print(f"ERROR: Could not read or write {filename} ({type(error).__name__}).", file=sys.stderr)
        return 2
    except (ValueError, ET.ParseError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
