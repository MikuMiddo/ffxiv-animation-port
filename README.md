# FF14 Animation Port

**A Codex skill for retargeting and refining skeletal animation for Final Fantasy XIV.**

FF14 Animation Port helps adapt evaluated animation from FBX, Unity/VRChat, MMD VMD, and other supported sources to FFXIV characters, creatures, weapons, and accessories. It guides the work from source and target inspection through retargeting, native PAP/SKLB authoring, and validation.

This skill is designed to work from the assets available for the current task. It does not assume a particular project, rig, action, tool version, or target layout.

## What it covers

- Retargeting motion to a target skeleton while preserving its required bone hierarchy and reference pose
- Refining humanoid poses, hands, timing, and contacts
- Baking offline secondary motion for chains such as cloth, hair, tails, and accessories
- Preparing and handing off editable skinned models
- Building or repairing PAP files while preserving native state entries, bindings, and event references
- Adapting animation to multiple skeletons and diagnosing SKLB animation-layer, coordinate, scale, and shear issues

The skill includes focused references and read-only diagnostics for these workflows.

- `scripts/inspect_vmd.py` lists [VMD 0002 tracks](references/source-evaluation.md), morph weights, camera ranges and IK switches. Evaluating the motion still requires a compatible model and evaluator.
- `scripts/inspect_fbx_raw.py` lists raw FBX metadata, model nodes, skin bindings, and [channels by layer and animation stack](references/handoff.md#原始-fbx-检查脚本). It does not evaluate poses.
- `scripts/compare_havok_skeletons.py` compares bone names, order, hierarchy, and reference transforms in XAT tag XML.
- `scripts/inspect_sklb_layers.py` checks SKLB `hpla` layer indices and compares layer membership by bone name.
- `scripts/inspect_pap.py` lists PAP slots and embedded events. [Compare against the original](references/events-and-timing.md#逐槽对比时间轴) to locate disconnected tracks. [Optional XAT readback](references/pap-authoring.md#回读实际载荷) checks animation references, explicit bindings and uncompressed transform samples.
- `scripts/inspect_pmp.py` lists [PMP options that can replace the same path](references/multi-target-and-delivery.md#pmp-选项相互覆盖) and missing files in packages with embedded `DefaultData` and `Groups`.

## Install

Place the `ffxiv-animation-port` folder in your Codex skills directory. The installed folder should contain `SKILL.md`, `agents/`, `references/` and `scripts/` directly.

```text
~/.codex/skills/ffxiv-animation-port/
```

On Windows the equivalent location is usually under your user profile.

```text
%USERPROFILE%\.codex\skills\ffxiv-animation-port\
```

Restart or refresh Codex if needed, then invoke the skill with `$ffxiv-animation-port`.

To keep local assets and reports out of the installation, archive only the committed skill files. Run the following command in the repository root with an unused output filename, then extract the archive into the skills directory.

```sh
git archive --format=zip --prefix=ffxiv-animation-port/ --output=../ffxiv-animation-port.zip HEAD SKILL.md agents references scripts LICENSE README.md
```

## Use

For a diagnosis, describe the symptom and provide the affected files. To retarget an animation, identify the source motion, target and desired output.

> Use $ffxiv-animation-port to compare the original and edited PAP. Find out why the second slot lost its sound without changing either file.

> Use $ffxiv-animation-port to inspect this source FBX and target skeleton, retarget the motion, and prepare a PAP while preserving the target's native events.

The skill routes to relevant references as needed. The scripts are optional diagnostics and do not replace Blender evaluation, tool readback, mesh/contact checks, or in-game testing.

## Scope and validation

File parsing, numerical checks, editor previews, and in-game behavior are separate levels of evidence. The skill asks the workflow to report which checks were actually performed. It does not install mods or modify game configuration by default.

Input assets and generated diagnostic reports can contain local paths, custom bone or node names, and file hashes. Keep private work files out of public commits. The repository's `.gitignore` excludes a root-level `private/` folder and Python bytecode, but it does not filter files from manual archives.

Run the synthetic checks from a source checkout containing `tests/`. The first command uses the Python standard library. The optional Blender check exports two clips to a temporary FBX and verifies the reported channels for each clip.

```sh
python -B -m unittest discover -s tests
blender --background --factory-startup --python-exit-code 2 --python tests/blender_fbx_stacks.py
```

## License

Released under the [MIT License](LICENSE).

## 简介

这是一个用于 FFXIV 骨骼动画移植与精修的 Codex skill，涵盖从 FBX、Unity/VRChat、MMD 等来源重定向动画、烘焙二级运动、制作或修复 PAP/SKLB。可按任务查阅参考文档，使用只读脚本检查源片段、骨架、动画层和事件引用。文件回读、网格检查和游戏测试结果分别说明。
