---
name: ffxiv-animation-port
description: Retarget FBX, Unity/VRChat or MMD VMD motion to FFXIV (FF14) characters, creatures, weapons and accessories. Use for emote and pose refinement, secondary motion, staged model handoff, multi-target PAP/SKLB authoring, and diagnosis of missing events, binding errors, playback crashes or Penumbra PMP animation conflicts.
---

# FF14 通用动画移植

从源动作的实际求值结果出发，适配目标骨架、模型和游戏容器，交付所需的 FBX、PAP 或配套 SKLB。适用于人体、怪物、武器及附属物；不以某个动作、种族、骨名、项目路径或工具版本作为模板。视频可用于动作参考与验收；从视频重建骨骼运动是另一项重建工作，不能把视频直接当作完整骨骼动画。

先检查当前源文件／场景和已存在的原生资源，给出能否直接用及具体缺口。已有合用模型、目标原生 SKLB 或已认可烘焙时复用，不先重造资产。工具按当前机器发现并确认；支持某个 FBX/Unity 工作流不等于支持所有源格式或源引擎行为。

## 按当前任务读取

只读需要的参考，不为简单局部修订重跑整条管线。

| 当前任务 | 参考与起点 |
|---|---|
| 仅有源工程，需要准备可编辑蒙皮模型 | [模型准备](references/model-preparation.md)；先判断源模型是否已可用 |
| 用户已完成 Blender 模型编辑，或交来最终文件 | [交接](references/handoff.md)与[骨架／XAT](references/skeleton-xat.md)；用户选择当前场景时检查含未保存编辑的真实场景 |
| 已有动作和目标骨架，直接移植 | [重定向与空间](references/animation-retargeting.md)；无需先经过模型编辑阶段 |
| MMD 舞蹈、VMD／PMX、Unity Humanoid 或 VRChat 的手势、待机和叠加层 | [源动作求值](references/source-evaluation.md)，先分清动作、表情、相机与实际控制器状态 |
| 人体／类人动作、手势、脚底接触或关键姿势精修 | 加读[人体与动作精修](references/humanoid-retargeting.md) |
| 裙摆、尾巴、头发、链条等需要离线解算并烘焙 | [二级运动与碰撞](references/secondary-motion.md)；先定主动作和最终时长 |
| 制作／修改完整 PAP，保留声音、表情、脚步或延长动作 | [PAP 组装](references/pap-authoring.md)与[原生事件和时间](references/events-and-timing.md) |
| 身体动作正常，声音、表情或特效消失 | [逐槽对比时间轴](references/events-and-timing.md#逐槽对比时间轴)，再检查事件引用的外部资源与实际播放状态 |
| 入场被截、循环跳动、第二轮丢表情或眼球偏移 | [入场、循环与面部叠加](references/emote-transitions.md)，核对实际过渡、播放窗口和叠加后的姿态 |
| 同一动作适配多个体型或骨架，换体型后缩小，补齐工作区 | [多目标复用与交付](references/multi-target-and-delivery.md)，比例异常先查[实际路径和骨长](references/multi-target-and-delivery.md#换体型后四肢缩短或整体变小) |
| Penumbra 动作包里两个开关只能生效一个 | 查[PMP 选项覆盖](references/multi-target-and-delivery.md#pmp-选项相互覆盖)和各选项引用的包内文件 |
| PAP 导入／替换后崩溃 | [索引与容器检查](references/pap-authoring.md#动作复用与索引越界崩溃)；先查实际应用文件与原版布局 |
| 工具预览全动、游戏只有部分骨链动 | [SKLB 动画层](references/sklb-animation-layers.md)；同时查 PAP 绑定和外层 `hpla` |
| Blender 正常、游戏散开，涉及非等比缩放 | [运行时缩放／剪切](references/runtime-scale-shear.md)；以实际蒙皮和目标合成为证据 |

按任务选读[角色动作与多目标适配示例](references/case-character-motion.md)或[武器 PAP 示例](references/weapon-pap-cases.md)。事件表、碰撞装备、采样率和目标数量取自当前任务。

## 确定本轮基准

- **源骨架**表达原动作，**目标原生骨架**提供游戏接口，**最终骨架**是实际模型／SKLB 使用的参考。明确三者及其文件指纹，不能只凭骨名相同认定兼容。
- 用户选定的当前场景、最终模型、已保存工作区和已认可结果优先于历史导出。工作区内嵌文档可能比旁边同名文件更新；按真实资源位置读取。已有文件身份不明时先核对内容、引用与实际替换路径。
- 纯动作移植到原生人物骨架时，原生 SKLB 可以直接作为最终目标，不要求用户另造模型或骨架。需要检查蒙皮／碰撞时再查实际身体、装备与体型；缺网格不妨碍先做确定的动作转换，但不能声称无穿模。
- 动画任务默认保留最终骨名、顺序、父级、局部 rest T/Q/S、对象层级及绑定。通过动画映射适配；不为归零显示旋转、统一轴向或迁就源骨而更改已工作的 SKLB。
- 只有测得目标 TRS 表达能力或运行时空间确有问题时，才制作独立命名的配套骨架修复，记录原因与模型影响，保留已认可组合。见运行时缩放／剪切参考。

## 执行闭环

1. **盘点动作与目标。** 记录实际 clip、时间范围、单位／轴、根运动／原地策略、循环或单次、关键姿态和交付范围。解析源状态的默认值、层、约束与程序行为；区分骨骼运动、形态键、材质、VFX 和声音。
2. **建立映射并试关键姿态。** 对齐完整路径、骨骼语义与静置基；先验证参考姿态、动作幅度最大的姿态和用户最在意的瞬间。人体需处理比例与接触，机械同拓扑可采用相对变形映射；不能只复制同名欧拉角。
3. **完成主动作和时间。** 保留未要求改动的通道，精修接触、手指和转折。区分“延长最后姿势”“放慢全片”“增加循环”；按请求处理，最后再确定物理解算的时间轴。
4. **按需求值与烘焙。** 约束／驱动／源引擎物理必须先求值才能成为普通动画轨道。对目标骨链解算裙摆、尾巴等，使用真实衣物蒙皮检查；复用已认可烘焙时按新目标 rest、比例及接触适配，并核对残差。
5. **按目标容器组装。** 使用该目标原生／当前 PAP，维护独立状态槽、动画／绑定、原生事件及其启用引用。动作内容复用不授权容器去重，事件块存在不证明事件仍会执行。同步受改动影响的时段，保留其他数据。
6. **验证最终产物。** 从最终 PAP 提取实际载荷检查目标绑定、时长、有限 T/Q/S、四元数、关键姿态、接触及事件图；必要时检查 `hpla`。以工具转换后的采样验证，不能只验证烘焙前数据。
7. **交付并记录。** 给出所需文件、准确映射和证据范围。多目标逐项记录结果；少数目标已实机确认不等于全部通过。局部修订只重复与新变化有关的检查。

## 高影响故障优先排除

- **崩溃：** 核对实际接收方 info 表、每个会被调用的 HavokIndex、动画和绑定数组，不因动作一样删掉原生独立槽。错误预览骨架可能在编辑器保存时把超界绑定写成 `−1`；先载入匹配 SKLB 并回读。
- **NaN／失稳：** 某些转换器从精确零缩放取旋转会产生非有限四元数；小正缩放也须按父子链和可见尺寸验证。不能在坏数值后仅做归一化掩盖原因。
- **源文件“无法导入”：** 查用户当前场景及当前版本的可用导入器；某一旧导入器不支持形态键不证明 FBX 本身不可用。后台 Blender 用 `--python-exit-code 2` 暴露脚本异常。
- **轴向／散开／局部不动：** FBX 元数据、对象矩阵、局部 rest、模型绑定、XAT 结果和 `hpla` 分别验证。Preserve Compatibility 主要保留加载骨架的骨名和骨序，不修复旧 rest、轴向、层级或动画层名单。
- **“有物理但穿模”：** 骨端／胶囊不过界不证明整片衣物不过界；实际衣物由多骨加权蒙皮，需检查完整表面及高速中间采样。

## 工具与证据

使用可用的源格式求值器、Blender CLI/MCP、XAT 和资源解析器；先查版本和参数，不固定本机安装路径或猜测转换命令。现有只读工具：

- `scripts/inspect_fbx_raw.py`：原始 FBX 元数据、节点属性、绑定和动画通道清单；不是姿态求值器。
- `scripts/inspect_vmd.py` 可[盘点 VMD 的各类轨道](references/source-evaluation.md#mmd-动作和相机分开盘点)，列出时间范围、形态键权重和 IK 开关。
- `scripts/compare_havok_skeletons.py`：XAT tag XML 的骨名、索引、父级及参考 T/Q/S；不验证蒙皮。
- `scripts/inspect_sklb_layers.py`：SKLB 外层 `hpla` 与实际骨号覆盖；不替代目标动画层语义。
- `scripts/inspect_pap.py` 可逐槽[比较事件引用](references/events-and-timing.md#逐槽对比时间轴)，配合 XAT [回读实际载荷](references/pap-authoring.md#回读实际载荷)，核对索引、绑定和未压缩采样。
- `scripts/inspect_pmp.py` 可列出 PMP 内缺失的文件，以及能同时选中却替换同一路径的选项。

用法与限制见[交接](references/handoff.md)和[动画层](references/sklb-animation-layers.md)。工具缺失时保留输入并完成可执行的部分，不把普通转换扩成无关环境改造。

在此目录试用脚本时，可把本地输入和诊断报告放在 Git 已忽略的 `private/` 下。报告保留文件名、骨骼／节点名和部分资产指纹，公开示例请使用合成素材。

分别报告：文件／数值检查、实际工具回读、所用网格与采样上的接触检查、用户或获授权观察的游戏结果。记录采样间隔、体型／装备和未知项；离线无交叉不等于任意装备或实时物理都无穿插。创建本地文件不等于安装 Mod；按用户请求完成 FBX、PAP、工作区或配套交接，不自动修改游戏配置。
