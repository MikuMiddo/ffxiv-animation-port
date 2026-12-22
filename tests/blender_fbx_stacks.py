"""Run in a background Blender process with factory startup. Creates no persistent assets."""

from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from inspect_fbx_raw import inspect


def check(path):
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Use a background session with --factory-startup and no blend file')
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.object.armature_add()
    rig = bpy.context.object
    rig.name = 'Rig'
    bone = rig.pose.bones[0]
    bone.name = 'Joint'
    for name, first, end in [('Hold', 1, 16), ('Move', 13, 43)]:
        if rig.animation_data:
            rig.animation_data.action = None
        bone.location.x = 0
        bone.keyframe_insert('location', frame=first)
        rig.animation_data.action.name = name
        rig.animation_data.action.use_fake_user = True
        bone.location.x = 0.5
        bone.keyframe_insert('location', frame=end)
    result = bpy.ops.export_scene.fbx(filepath=str(path), use_selection=True, bake_anim=True,
                                      bake_anim_use_all_actions=True, bake_anim_use_nla_strips=False,
                                      bake_anim_simplify_factor=0, add_leaf_bones=False)
    assert 'FINISHED' in result
    report = inspect(path)
    assert report['unassigned_animation_bindings'] == 0
    stacks = {s['id']: s for s in report['animation_stacks']}
    assert len(stacks) == 2
    observed = {}
    for binding in report['animation_bindings']:
        if binding['target_path'] == 'Rig/Joint' and binding['property'] == 'Lcl Translation':
            stack_id, = binding['stack_ids']
            stack = stacks[stack_id]
            assert binding['layer_ids'] == stack['layer_ids']
            observed[stack['name'].split('|')[-1]] = {c['keys'] for c in binding['curves']}
    assert observed == {'Hold': {16}, 'Move': {31}}, observed
    print('FBX stack check passed:', observed)


with tempfile.TemporaryDirectory() as tmp:
    check(Path(tmp) / 'two actions.fbx')
