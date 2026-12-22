# SKLB 动画层名单：预览正常，游戏只有部分骨链运动

适用于骨架增删或重排后，PAP 轨道完整、工具预览正常，而游戏只动部分骨链的情况。可搜索的字段和症状包括 `hpla`、SKLB Layers、动画层、旧层成员和局部不动。

## 三类数据分别检查

| 数据 | 作用 | 不能据此证明什么 |
|---|---|---|
| SKLB 内的 Havok 骨架 | 骨名、顺序、父子关系、参考 T/Q/S 等 | 外层动画层名单已随骨架更新 |
| PAP 内的 Havok 动画和绑定 | 各轨道的运动，以及轨道对应的骨索引 | 游戏会让所有这些骨参与当前动画层 |
| SKLB 外层 `hpla` | 层 ID 与该层的骨索引名单 | 名单中的数值仍对应本次期望的骨名／分层 |

`compare_havok_skeletons.py` 只读 Havok XML，不检查 SKLB 外层。动画实际采样、完整绑定与 CPU 蒙皮都通过，仍可能漏掉外层层成员的问题。不要再把“原版前缀逐字节保留”作为增删骨后的完整兼容性判据。

工具预览可能直接按 PAP 与 Havok 骨架求姿态。用预览结果推断游戏表现前，确认工具是否应用了相同的动画层筛选。

## 示例：追加骨链后遗漏层成员

设一个双链骨架的旧运动层记录了第一条骨链的运动根骨。第二条骨链是后来追加的，PAP 有其动画轨道，但旧运动层没有登记它的根骨。若运行时按该层筛选，只有第一条链直接受到根骨的动画驱动。第一条链的子骨和网格可以继承运动，即使没有自己的独立轨道。第二条链仍可按静置姿态显示。

可分别用旧名单与候选名单筛选姿态，对同一个模型使用相同的采样做 CPU 蒙皮，比较两条骨链影响的顶点位移。若差异随候选层成员出现，先只更换 SKLB 外层名单并验证游戏表现。另行核对 MDL 局部骨表是否有 byte 索引截断或回绕。判断每个问题时，分别验证它对同一症状的影响。

## 定向诊断顺序

1. 读取当前实际使用的 MDL、SKLB、PAP 和替换路径，核对文件指纹。用户新导出的测试 FBX、当前 Blender 及后续编辑优先于最初交付。
2. 检查 PAP 的[实际动态采样和轨道绑定](pap-authoring.md#有绑定却看不出动作)，确认不动部件的运动是否真的存在。根运动可能通过父级传递，不能只统计直接权重骨有没有独立关键帧。
3. 读取 SKLB 的实际 `hpla`。将层内每个索引按**当前 Havok 骨序**解析成骨名，与原生层分工和目标动作比较。尤其检查新增骨、删骨后复用的旧编号、每条不动骨链的运动根骨。
4. 判断原版哪些层承担根／附属装备／叠加运动，再为当前骨架维护相应成员。PAP 条目的 Type、HavokIndex、MotionTimeline Blend Group 和 `hpla` 层 ID 不能未经核实直接等同；保留目标的层分工，不按字段名字猜编号关系。
5. 在独立 SKLB 中修正已确定的层成员，保持已确认的 Havok 载荷和当前模型／PAP。回读通过后交付，只变一个因素做实机验证。需要时收起重装备／重绘以重载骨架。

静止骨和由其他层控制的骨可以有意缺席当前层，跨层重叠也可能是预期设计。按目标原有分层确定需要补充的成员。骨重排后，按骨名和原有用途重映射成员索引。

## 只读检查脚本

`scripts/inspect_sklb_layers.py` 支持 `Version2=0x3133` 和 `0x3132`，遇到未知版本会报错。提供 XAT 从**同份 Havok 载荷**导出的 XML 可解析骨名。下面的命令从 skill 根目录运行。

```text
python scripts/inspect_sklb_layers.py private/target.sklb --skeleton-xml private/target-skeleton.xml --output private/sklb-layers.json
```

输出层 ID、成员索引／骨名、重复及跨层重叠、未登记骨、越界索引和 Havok 载荷指纹。带映射器的 XML 中第一个骨架可能是映射来源。先查报告的 `selection`、`skeleton_id` 与骨数，必要时按[骨架选择规则](handoff.md#xat-转换后的骨架比对)指定 `--skeleton-index`。没有 XML 时不猜骨数或骨名。未登记、重复或跨层重叠需按本目标分层解释。

骨序变更后，将新旧 SKLB 分别配上各自的 XML，再按骨名比较层 ID。这样可以发现索引仍在范围内、实际指向的骨却变了的情况。

```text
python scripts/inspect_sklb_layers.py private/target.sklb --skeleton-xml private/target.xml --reference-sklb private/original.sklb --reference-xml private/original.xml --strict-indices --output private/layer-diff.json
```

若本机有支持 `toXMLFile` 的可信 XAT，可直接从两份 SKLB 临时导出各自的 XML，避免误用旧文件。只查一份时省略 `--reference-sklb` 及其路径。

```text
python scripts/inspect_sklb_layers.py private/target.sklb --reference-sklb private/original.sklb --xat "path/to/XATHavokInterop.exe" --strict-indices --output private/layer-diff.json
```

- `same_payload` 仅比较内层 Havok 区段。若为真而外部 XML 显示不同骨序，先核对 XML 来源和所选骨架对象。层名单可以在相同载荷外独立变化。
- `membership_changes` 中每根骨的 `null` 表示那一侧没有这根骨，`[]` 表示骨存在但没有登记到任何层。层差异供核查，不自动判错。若层 ID 重复，改为分别检查两份完整报告。
- `structural_parse_pass` 只表示读出了层结构。`index_range_pass` 在发现非法索引时为 `false`，缺骨数且未见负数时为 `null`。任一侧越界时跳过按名对比，整个 `membership_changes` 为 `null`。
- 默认读出报告即返回 `0`。批量检查可加 `--strict-indices`，配合 `--xat` 或相应骨架 XML 使用。任一侧越界仍写报告并返回 `1`。解析失败也返回 `1`，参数错误返回 `2`。

## 二进制读取与最小修改边界

支持的格式使用 little-endian。文件 magic 的磁盘字节为 `blks`，层 magic 的磁盘字节为 `hpla`。按头中实际版本和偏移定位数据，再检查边界及 magic。

- 新头 `Version2=0x3133`：`+8` 为 int32 数据头大小，层段从该大小按 16 字节对齐后开始；`+12` 为 int32 Havok 偏移。旧头 `0x3132` 的 `+8/+10` 分别是 uint16 层／Havok 偏移。先验证边界及 `hpla`，再读取。
- `hpla`：4 字节 magic、int16 层数、每层 int16 相对偏移（相对 `hpla` 起点）。每层是 int32 ID、int16 成员数、对应数量的 int16 骨索引。读取实际相对偏移，不假设层块紧挨着或只有两层。
- 增加成员会改变层段长度。重新计算层相对偏移和 Havok 绝对偏移，按目标格式处理 padding，并检查字段宽度和载荷边界。
- 保留目标中未涉及的头字段、父级连接数据、层 ID 和层成员。只改明确需要的名单／相关布局；未知头版本不盲补。
- 验证修正前后 Havok 载荷 hash 相同，回读层名单、索引合法性、偏移／边界，并确认 XAT 仍解析同一骨架。单独记录动画层变更，不能将“骨架姿态不变”写成“整个 SKLB 文件不变”。

交接记录写明 SKLB 文件指纹、Havok 载荷指纹、层 ID／覆盖范围和本次实际游戏确认。用户确认成功后，将修正后的 SKLB 作为项目后续基准，不再次交付原来漏名单的版本。
