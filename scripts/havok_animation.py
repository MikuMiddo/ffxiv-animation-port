"""Read the animation and binding arrays from XAT tagfile XML."""

from collections import Counter, defaultdict
import math
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

if __package__:
    from .compare_havok_skeletons import check_size, member, real, vector
else:
    from compare_havok_skeletons import check_size, member, real, vector


def array_refs(container, name):
    array = container.find(f"array[@name='{name}']")
    if array is None:
        return []
    check_size(array, len(array))
    if any(item.tag != 'ref' for item in array):
        raise ValueError(f'Expected references in {name}')
    return [(item.text or '').strip() for item in array]


def animation_info(obj):
    key, kind = obj.get('id'), obj.get('type', '')
    if not kind.startswith('hka') or not kind.endswith('Animation'):
        raise ValueError(f'{key} is not an animation')
    duration = real(obj.findtext("real[@name='duration']", '0').strip())
    tracks = int(obj.findtext("int[@name='numberOfTransformTracks']", '0'))
    float_tracks = int(obj.findtext("int[@name='numberOfFloatTracks']", '0'))
    if min(duration, tracks, float_tracks) < 0:
        raise ValueError(f'{key}: negative duration or track count')
    info = dict(id=key, type=kind, duration_seconds=duration, transform_tracks=tracks,
                float_tracks=float_tracks, transform_samples_checked=False)
    if kind != 'hkaInterleavedUncompressedAnimation' or not tracks:
        return info
    transforms = member(obj, 'transforms')
    check_size(transforms, len(transforms))
    if not len(transforms) or len(transforms) % tracks:
        raise ValueError(f'{key}: incomplete transform sample')
    worst = 0.0
    zero_scales = 0
    for number, transform in enumerate(transforms):
        try:
            pose = vector(transform)
            norm = math.hypot(*pose['quaternion_xyzw'])
            if norm < 1e-10:
                raise ValueError('zero quaternion')
        except ValueError as error:
            raise ValueError(f'{key} frame {number // tracks} track {number % tracks}: {error}') from error
        worst = max(worst, abs(norm - 1))
        zero_scales += 0 in pose['scale']
    info.update(transform_samples_checked=True, frames=len(transforms) // tracks,
                max_quaternion_norm_error=worst, zero_scale_samples=zero_scales)
    return info


def inspect_xml(path, slots, skeleton=None):
    root = ET.parse(path).getroot()
    containers = [o for o in root.iter('object') if o.get('type') == 'hkaAnimationContainer']
    if len(containers) != 1:
        raise ValueError('Expected exactly one hkaAnimationContainer in the animation XML')
    objects = {}
    for obj in root.iter('object'):
        key = obj.get('id')
        if not key or key in objects:
            raise ValueError(f'Missing or duplicate XML object ID {key!r}')
        objects[key] = obj
    animations = array_refs(containers[0], 'animations')
    bindings = array_refs(containers[0], 'bindings')
    for ref in animations + bindings:
        if ref not in objects:
            raise ValueError(f'Dangling container reference {ref!r}')
    details = {ref: animation_info(objects[ref]) for ref in dict.fromkeys(animations)}
    names = skeleton['names'] if skeleton is not None else None
    errors, warnings, binding_rows = [], [], []
    by_animation = defaultdict(list)
    for number, ref in enumerate(bindings):
        binding = objects[ref]
        if binding.get('type') != 'hkaAnimationBinding':
            raise ValueError(f'{ref} is not an animation binding')
        target = (member(binding, 'animation').text or '').strip()
        if target not in details:
            errors.append(f'binding {number}: animation {target!r} is outside the animation array')
        by_animation[target].append(number)
        row = dict(id=ref, animation=target,
                   skeleton_name=binding.findtext("string[@name='originalSkeletonName']"),
                   blend_hint=binding.findtext("int[@name='blendHint']"))
        for field, count_key in [('transformTrackToBoneIndices', 'transform_tracks'),
                                 ('floatTrackToFloatSlotIndices', 'float_tracks')]:
            array = binding.find(f"array[@name='{field}']")
            count = details.get(target, {}).get(count_key)
            if array is None:
                if count:
                    warnings.append(f'binding {number}: no explicit {field}, mapping unverified')
                continue
            indices = [int(token) for token in (array.text or '').split()]
            check_size(array, len(indices))
            row[field] = indices
            if count is not None and count != len(indices):
                errors.append(f'binding {number}: {field} has {len(indices)} indices for {count} tracks')
            bound = len(names) if names is not None and count_key == 'transform_tracks' else None
            invalid = sorted({i for i in indices if i < 0 or (bound is not None and i >= bound)})
            if invalid:
                errors.append(f'binding {number}: {field} out of range {invalid}')
            repeated = sorted(i for i, n in Counter(indices).items() if n > 1)
            if repeated:
                warnings.append(f'binding {number}: repeated {field} {repeated}')
            if bound is not None:
                row['bone_names'] = [names[i] if 0 <= i < bound else None for i in indices]
        binding_rows.append(row)

    resolved = []
    for slot in slots:
        i = slot['havok_index']
        target = animations[i] if 0 <= i < len(animations) else None
        matches = by_animation.get(target, [])
        if target is None:
            errors.append(f"slot {slot['slot']}: HavokIndex {i} outside {len(animations)} animations")
        elif not matches:
            errors.append(f"slot {slot['slot']}: no binding references animation {target}")
        elif matches != [i]:
            warnings.append(f"slot {slot['slot']}: check binding order or sharing against the original")
        resolved.append(dict(slot=slot['slot'], havok_index=i, animation=target, binding_indices=matches))
    return dict(animation_count=len(animations), binding_count=len(bindings), animation_ids=animations,
                animations=details, bindings=binding_rows, resolved_slots=resolved,
                skeleton_xml=skeleton['path'] if skeleton else None,
                skeleton_id=skeleton.get('skeleton_id') if skeleton else None,
                errors=errors, warnings=warnings,
                scope='Array references and explicit mappings. Only interleaved transform samples are decoded.')


def inspect_payload(executable, payload, slots, skeleton=None):
    """Convert this exact PAP section in a private temporary directory."""
    exe = Path(executable).resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        hkx = Path(tmp).resolve() / 'payload.hkx'
        xml = hkx.with_suffix('.xml')
        hkx.write_bytes(payload)
        result = subprocess.run([str(exe), 'toXMLFile', str(hkx), str(xml)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        if result.returncode or not xml.is_file():
            raise ValueError(f'XAT toXMLFile failed (exit {result.returncode}), no verified readback')
        return inspect_xml(xml, slots, skeleton)
