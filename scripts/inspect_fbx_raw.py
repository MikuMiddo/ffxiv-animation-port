"""Run with Blender --background --python this.py -- --input file.fbx --output report.json.

Read binary FBX without importing a scene. Reports properties, NOT evaluated transforms.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

import bpy
from io_scene_fbx import parse_fbx


def child(element, key):
    return next((x for x in element.elems if x.id == key), None)


def decoded(value):
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value


def object_name(element):
    return decoded(element.props[1].split(b"\x00")[0])


def properties(element):
    block = child(element, b"Properties70")
    if block is None:
        return {}
    result = {}
    for p in block.elems:
        if p.id == b"P" and len(p.props) >= 5:
            result[decoded(p.props[0])] = [decoded(v) for v in p.props[4:]]
    return result


def array_property(element, key):
    prop = child(element, key)
    return list(prop.props[0]) if prop is not None and prop.props else None


def inspect(path):
    root, version = parse_fbx.parse(str(path))
    settings = child(root, b"GlobalSettings")
    objects = child(root, b"Objects")
    connections = child(root, b"Connections")
    if objects is None:
        raise ValueError("FBX has no Objects section")
    by_id = {int(x.props[0]): x for x in objects.elems if x.props and isinstance(x.props[0], int)}
    models = {k: x for k, x in by_id.items() if x.id == b"Model"}
    model_names = {k: object_name(x) for k, x in models.items()}
    edges = [list(x.props) for x in connections.elems if x.id == b"C"] if connections else []
    parents, children, links = defaultdict(list), defaultdict(list), defaultdict(list)
    for edge in edges:
        if len(edge) >= 3 and edge[0] == b"OO":
            source, target = int(edge[1]), int(edge[2])
            parents[source].append(target)
            children[target].append(source)
        elif len(edge) >= 4 and edge[0] == b"OP":
            links[int(edge[2])].append((int(edge[1]), decoded(edge[3])))
    model_parents = {}
    for key in models:
        targets = {p for p in parents[key] if p in models or p == 0}
        if len(targets) > 1:
            raise ValueError(f"Ambiguous parents for FBX Model {key}")
        if targets:
            model_parents[key] = targets.pop()

    def full_path(key):
        parts, seen = [], set()
        while key in models:
            if key in seen:
                raise ValueError("Cyclic FBX Model hierarchy")
            seen.add(key)
            parts.append(model_names[key])
            key = model_parents.get(key)
        return "/".join(reversed(parts))

    paths = {key: full_path(key) for key in models}
    transform_names = ("Lcl Translation", "Lcl Rotation", "Lcl Scaling", "PreRotation", "PostRotation",
                       "RotationOrder", "RotationActive", "InheritType", "RotationPivot", "RotationOffset",
                       "ScalingPivot", "ScalingOffset", "GeometricTranslation", "GeometricRotation",
                       "GeometricScaling")
    nodes = []
    for key, element in models.items():
        props = properties(element)
        nodes.append({"id": key, "name": model_names[key], "path": paths[key],
                      "type": decoded(element.props[2]), "parent_id": model_parents.get(key),
                      "parent_path": paths.get(model_parents.get(key)),
                      "transform_properties": {n: props[n] for n in transform_names if n in props}})
    bindings = []
    for key, element in by_id.items():
        if element.id != b"Deformer" or len(element.props) < 3 or element.props[2] != b"Cluster":
            continue
        linked = [source for source in children[key] if source in models]
        indices = array_property(element, b"Indexes") or []
        weights = array_property(element, b"Weights") or []
        bindings.append({"id": key, "linked_models": [paths[x] for x in linked],
                         "skin_parent_ids": parents[key],
                         "index_count": len(indices), "weight_count": len(weights),
                         "weight_range": [min(weights), max(weights)] if weights else None,
                         "Transform_raw": array_property(element, b"Transform"),
                         "TransformLink_raw": array_property(element, b"TransformLink"),
                         "TransformAssociateModel_raw": array_property(element, b"TransformAssociateModel")})
    # A single Model property can be keyed by different clips, or by several layers of one clip.
    stacks = {k: v for k, v in by_id.items() if v.id == b"AnimationStack"}
    layers = {k: v for k, v in by_id.items() if v.id == b"AnimationLayer"}
    stack_rows = []
    for key, element in stacks.items():
        props = properties(element)
        stack_rows.append({"id": key, "name": object_name(element),
                           "layer_ids": [k for k in children[key] if k in layers],
                           "time_properties": {k: props[k] for k in ("LocalStart", "LocalStop",
                                                                    "ReferenceStart", "ReferenceStop") if k in props}})
    layer_rows = [{"id": key, "name": object_name(layer), "stack_ids": [k for k in parents[key] if k in stacks]}
                  for key, layer in layers.items()]
    curve_nodes = {k for k, v in by_id.items() if v.id == b"AnimationCurveNode"}
    animations = []
    for target_id, property_links in links.items():
        for node_id, prop in property_links:
            if node_id not in curve_nodes:
                continue
            layer_ids = [k for k in parents[node_id] if k in layers]
            stack_ids = sorted({k for layer in layer_ids for k in parents[layer] if k in stacks})
            curves = []
            for curve_id, axis in links.get(node_id, []):
                curve = by_id.get(curve_id)
                if curve is None or curve.id != b"AnimationCurve":
                    continue
                times = array_property(curve, b"KeyTime") or []
                curves.append({"id": curve_id, "axis": axis, "keys": len(times),
                               "time_ticks": [min(times), max(times)] if times else None})
            animations.append({"target_id": target_id, "target_path": paths.get(target_id),
                               "curve_node_id": node_id, "layer_ids": layer_ids, "stack_ids": stack_ids,
                               "property": prop, "curves": curves})
    meshes = []
    for key, element in by_id.items():
        if element.id == b"Geometry" and len(element.props) > 2 and element.props[2] == b"Mesh":
            verts = array_property(element, b"Vertices") or []
            bounds = [[min(verts[i::3]), max(verts[i::3])] for i in range(3)] if verts else None
            meshes.append({"id": key, "name": object_name(element),
                           "vertex_count": len(verts)//3, "raw_geometry_bounds_xyz": bounds})
    duplicates = [n for n, count in Counter(model_names.values()).items() if count > 1]
    return {"input": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "fbx_version": version, "blender_version": bpy.app.version_string,
            "global_settings": properties(settings) if settings else {},
            "model_count": len(nodes), "duplicate_model_names": duplicates,
            "object_type_counts": dict(Counter(decoded(x.id) for x in objects.elems)),
            "models": nodes, "skin_clusters": bindings, "animation_bindings": animations,
            "animation_stacks": stack_rows, "animation_layers": layer_rows,
            "unassigned_animation_bindings": sum(not a["stack_ids"] for a in animations),
            "meshes": meshes,
            "limits": ["Raw properties only: no FBX SDK pivot/pre-post/inheritance evaluation",
                       "No scene import, unit conversion, or axis normalization was performed",
                       "Raw cluster arrays retain FBX storage order; do not assume matrix convention",
                       "Does not establish XAT bone selection/order, final SKLB values or game correctness"]}


def main():
    arguments = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(arguments)
    try:
        if args.output.exists() and args.output.samefile(args.input):
            raise ValueError("Output must not overwrite input FBX")
        report = inspect(args.input)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        print(json.dumps({"output": args.output.name, "models": report["model_count"],
                          "skin_clusters": len(report["skin_clusters"]),
                          "animation_bindings": len(report["animation_bindings"]),
                          "animation_stacks": [s["name"] for s in report["animation_stacks"]],
                          "unassigned_animation_bindings": report["unassigned_animation_bindings"]}, ensure_ascii=True))
        return 0
    except OSError as error:
        filename = Path(error.filename).name if error.filename else args.input.name
        print(f"ERROR: Could not read or write {filename} ({type(error).__name__}).", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"ERROR: Could not inspect {args.input.name} ({type(error).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
