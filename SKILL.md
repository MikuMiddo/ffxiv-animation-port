---
name: ffxiv-animation-port
description: Retarget FBX, Unity/VRChat or MMD VMD motion to FFXIV (FF14) characters, creatures, weapons and accessories. Use for emote and pose refinement, secondary motion, staged model handoff, multi-target PAP/SKLB authoring, and diagnosis of missing events, binding errors, playback crashes or Penumbra PMP animation conflicts.
---

# FF14 通用动画移植

先确认本轮要查明的问题或交付的文件。检查用户指定的源文件、当前场景和已有原生资源，复用合用的模型、骨架和已认可的烘焙。按当前工程确认动作、骨名、路径、工具版本和格式支持。

只做诊断时，从下表对应的文件开始，报告具体差异、影响和未验证项。只盘点 FBX 或 VMD 时无需目标骨架。只比较 PAP 事件引用时无需模型、Blender 或 XAT。需要制作动作时，先取得源动作的实际求值结果。视频可用于姿势参考和验收，从视频重建骨骼运动需另行处理。

## 按当前任务读取

| 当前任务 | 参考与起点 |
|---|---|
| 仅有源工程，需要准备可编辑蒙皮模型 | 先判断现有模型是否可用，再按需[准备模型](references/model-preparation.md) |
| FBX 有多个动作，导入后播错片段 | [查看原始片段和曲线](references/handoff.md#原始-fbx-检查脚本)，核对 stack 名称、层、目标路径和实际导入下标 |
| 用户已完成 Blender 模型编辑，或交来最终文件 | [交接](references/handoff.md)与[骨架／XAT](references/skeleton-xat.md)，选择当前场景时要包含未保存的编辑 |
| 已有动作和目标骨架，直接移植 | 从[重定向与空间](references/animation-retargeting.md)开始，跳过模型准备 |
| MMD 舞蹈、VMD／PMX、Unity Humanoid 或 VRChat 的手势、待机和叠加层 | [源动作求值](references/source-evaluation.md)，先分清动作、表情、相机与实际控制器状态 |
| 人体／类人动作、手势、脚底接触或关键姿势精修 | 加读[人体与动作精修](references/humanoid-retargeting.md) |
| 裙摆、尾巴、头发、链条需要解算，或避让后开始抖动 | 先定主动作和时长，再查[二级运动与碰撞](references/secondary-motion.md)及[连续修正](references/secondary-motion.md#避让后出现抖动) |
| 制作／修改完整 PAP，保留声音、表情、脚步或延长动作 | [PAP 组装](references/pap-authoring.md)与[原生事件和时间](references/events-and-timing.md) |
| 身体动作正常，声音、表情或特效消失 | [逐槽对比时间轴](references/events-and-timing.md#逐槽对比时间轴)，再检查事件引用的外部资源与实际播放状态 |
| 入场被截、循环跳动、第二轮丢表情或眼球偏移 | [入场、循环与面部叠加](references/emote-transitions.md)，核对实际过渡、播放窗口和叠加后的姿态 |
| 同一动作适配多个体型或骨架，换体型后缩小，补齐工作区 | [多目标复用与交付](references/multi-target-and-delivery.md)，比例异常先查[实际路径和骨长](references/multi-target-and-delivery.md#换体型后四肢缩短或整体变小) |
| Penumbra 动作包里两个开关只能生效一个 | 查[PMP 选项覆盖](references/multi-target-and-delivery.md#pmp-选项相互覆盖)和各选项引用的包内文件 |
| PAP 导入或替换后崩溃 | 对照实际应用文件与原版布局查[索引与容器](references/pap-authoring.md#动作复用与索引越界崩溃) |
| 工具预览全动、游戏只有部分骨链动 | 先查[PAP 的局部运动与绑定](references/pap-authoring.md#有绑定却看不出动作)，再查[SKLB 动画层](references/sklb-animation-layers.md) |
| Blender 正常、游戏散开，涉及非等比缩放 | 用实际蒙皮和目标合成规则核对[运行时缩放与剪切](references/runtime-scale-shear.md) |

按任务选读[角色动作与多目标适配示例](references/case-character-motion.md)或[武器 PAP 示例](references/weapon-pap-cases.md)。事件表、碰撞装备、采样率和目标数量取自当前任务。

## 确定本轮基准

- **源骨架**表达原动作，**目标原生骨架**提供游戏接口，**最终骨架**是实际模型／SKLB 使用的参考。明确三者及其文件指纹，不能只凭骨名相同认定兼容。
- 用户选定的当前场景、最终模型、已保存工作区和已认可结果优先于历史导出。工作区内嵌文档可能比旁边同名文件更新；按真实资源位置读取。已有文件身份不明时先核对内容、引用与实际替换路径。
- 纯动作移植到原生人物骨架时，原生 SKLB 可以直接作为最终目标，不要求用户另造模型或骨架。需要检查蒙皮／碰撞时再查实际身体、装备与体型；缺网格不妨碍先做确定的动作转换，但不能声称无穿模。
- 动画任务默认保留最终骨名、顺序、父级、局部 rest T/Q/S、对象层级及绑定。通过动画映射适配；不为归零显示旋转、统一轴向或迁就源骨而更改已工作的 SKLB。
- 只有测得目标 TRS 表达能力或运行时空间确有问题时，才制作独立命名的配套骨架修复，记录原因与模型影响，保留已认可组合。见运行时缩放／剪切参考。

## 制作与交付

按实际产物选用以下步骤。局部修订只重复与变化有关的检查。

1. **盘点动作与目标。** 记录实际 clip、时间范围、单位／轴、根运动／原地策略、循环或单次、关键姿态和交付范围。解析源状态的默认值、层、约束与程序行为；区分骨骼运动、形态键、材质、VFX 和声音。
2. **建立映射并试关键姿态。** 对齐完整路径、骨骼语义与静置基；先验证参考姿态、动作幅度最大的姿态和用户最在意的瞬间。人体需处理比例与接触，机械同拓扑可采用相对变形映射；不能只复制同名欧拉角。
3. **完成主动作和时间。** 保留未要求改动的通道，精修接触、手指和转折。区分“延长最后姿势”“放慢全片”“增加循环”；按请求处理，最后再确定物理解算的时间轴。
4. **按需求值与烘焙。** 约束／驱动／源引擎物理必须先求值才能成为普通动画轨道。对目标骨链解算裙摆、尾巴等，使用真实衣物蒙皮检查；复用已认可烘焙时按新目标 rest、比例及接触适配，并核对残差。
5. **需要 PAP 时组装容器。** 使用目标原生或用户当前的 PAP。保留独立状态槽、动画绑定、原生事件及其引用，复用动作时仍遵循接收方的槽布局。只重定时受影响的段。
6. **回读最终产物。** FBX 核对片段、原始节点、绑定和重新求值后的关键姿势。PAP 从成品提取载荷，查目标绑定、时长、有限 T/Q/S、四元数和事件图。SKLB 分别查骨架和 `hpla`。对受影响的动作，用转换后采样复验姿态与接触。
7. **交付并记录。** 给出所需文件、准确映射和验证范围。多目标逐项标注实测结果与尚未验证的部分。

## 高影响故障优先排除

- **崩溃：** 核对实际接收方 info 表、每个会被调用的 HavokIndex、动画和绑定数组，不因动作一样删掉原生独立槽。错误预览骨架可能在编辑器保存时把超界绑定写成 `−1`；先载入匹配 SKLB 并回读。
- **NaN／失稳：** 某些转换器从精确零缩放取旋转会产生非有限四元数；小正缩放也须按父子链和可见尺寸验证。不能在坏数值后仅做归一化掩盖原因。
- **源文件“无法导入”：** 查用户当前场景及当前版本的可用导入器；某一旧导入器不支持形态键不证明 FBX 本身不可用。后台 Blender 用 `--python-exit-code 2` 暴露脚本异常。
- **轴向／散开／局部不动：** FBX 元数据、对象矩阵、局部 rest、模型绑定、XAT 结果和 `hpla` 分别验证。Preserve Compatibility 主要保留加载骨架的骨名和骨序，不修复旧 rest、轴向、层级或动画层名单。
- **“有物理但穿模”：** 骨端／胶囊不过界不证明整片衣物不过界；实际衣物由多骨加权蒙皮，需检查完整表面及高速中间采样。

## 工具与证据

下表链接指向用法。脚本位于 `scripts/`，从技能根目录运行。除 FBX 检查使用 Blender 外，脚本只需 Python 标准库。直接回读二进制 Havok 载荷另需明确指定可信的 XAT。工具缺失时保留原件，先做可完成的检查。

| 工具 | 输入与检查范围 |
|---|---|
| [inspect_fbx_raw.py](references/handoff.md#原始-fbx-检查脚本) | 二进制 FBX 的原始节点、绑定和片段归属，不求值姿态 |
| [inspect_vmd.py](references/source-evaluation.md#mmd-动作和相机分开盘点) | VMD 0002 的轨道时段、形态键权重和 IK 开关 |
| [compare_havok_skeletons.py](references/handoff.md#xat-转换后的骨架比对) | 两份 XAT XML 的骨名、索引、父级及参考 T/Q/S |
| [inspect_sklb_layers.py](references/sklb-animation-layers.md#只读检查脚本) | SKLB 外层 `hpla` 成员，可配合骨架按骨名比较 |
| [inspect_pap.py](references/events-and-timing.md#逐槽对比时间轴) | PAP 槽位与事件引用，可加[载荷回读](references/pap-authoring.md#回读实际载荷)查绑定及未压缩采样 |
| [inspect_pmp.py](references/multi-target-and-delivery.md#pmp-选项相互覆盖) | PMP 内嵌清单的缺失文件和选项覆盖 |

在此目录试用脚本时，可把本地输入和诊断报告放在 Git 已忽略的 `private/` 下。报告保留文件名、骨骼／节点名和部分资产指纹，公开示例请使用合成素材。

分别说明文件与数值检查、工具回读、网格接触检查和实际游戏观察的结果。接触结论限于本次采样间隔、体型和装备。只有用户反馈或获授权的实机观察才能确认游戏效果。按请求交付文件或工作区，不自动安装 Mod 或修改游戏配置。
