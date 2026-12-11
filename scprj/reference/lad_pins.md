# 禾川 LAD 功能块引脚的定位与副本修改

制作依据为 **Sysctrl Studio 2.5.0.2150 中文版**，接口取自本工具 M 系列指令索引。已回读的工程归档版本为 2.4.0.1450 和 2.5.0.1859。

## 读取引脚

```powershell
$src = '工程.scprj'
py -3 scprj "$src" --find-instruction MC_ReadActualPosition3
py -3 scprj "$src" --block '轴控' --network 7 --pin-fields
```

在 `pin_fields` 中读取 `writable`、`types`、`manual_range` 或只读 `reason`。写入时校验已识别的固定上下限；轴号、端口等依机型或配置变化的范围请与当前工程对照。每条 `selector` 包含块名、块 SHA256、网络编号、节点编号、指令名、实例、引脚方向、引脚名和原值。LAD 块 SHA256 对应解包归档内整个 POU 原始字节段。网络与节点编号仅在该工程和程序块中使用。

## 修改副本

将查询结果的 `source_sha256` 放在顶层，将目标 `selector` 放入 `lad_pins` 数组，再给它增加 `value`。以下命令仅改写第 7 网络节点 2 的 Axis 输入，数值仍为 17。示例使用全新工作目录。

```powershell
$utf8 = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $utf8
$src = (Resolve-Path -LiteralPath $src).Path
$result = py -3 scprj "$src" --block '轴控' --network 7 --pin-fields | ConvertFrom-Json
$selected = @($result.pin_fields | Where-Object {
    $_.writable -and $_.selector.node -eq 2 -and $_.selector.instance -eq 'MC_ReadActualPosition3' -and
    $_.selector.direction -eq 'inputs' -and $_.selector.pin -eq 'Axis' -and $_.selector.expected -eq '17'
})
if ($selected.Count -ne 1) { throw '目标引脚未唯一命中，请复查工程。' }
$op = $selected[0].selector
$op | Add-Member -NotePropertyName value -NotePropertyValue 'USINT#17'
$plan = @{ source_sha256 = $result.source_sha256; lad_pins = @($op) }
$work = Join-Path (Split-Path "$src") ('.generated/PLC/资料/工作文件/引脚示例_' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($work) | Out-Null
$manifest = Join-Path $work '引脚清单.json'
[IO.File]::WriteAllText($manifest, ($plan | ConvertTo-Json -Depth 8), $utf8)
py -3 scprj "$src" --apply "$manifest" --out (Join-Path $work '待发布/示例.scprj')
```

输出绑定选择 `direction = outputs`，填写已声明的同类型可写变量。也可在同一清单的 `globals` 数组追加内部 BOOL，再绑定输出。图形入口「按清单生成副本」使用同一写入器。

## 能力与约束

| 事项 | 判定 |
|---|---|
| 厂家软件支持 | `--instruction 完整指令名` 列出厂家规定的引脚、方向、类型和适用机型。工程库版本需按实际工程核对。 |
| 工具能读 | 原生引脚序列、操作数字符串起止偏移、方向标志、节点 ID 和有向边。原生边给出相连节点，未明确指出具体输出引脚名。 |
| 工具能写 | 实例声明、厂家接口、原生引脚名称和方向须吻合。输入可绑定同类型无地址标量或匹配的常量，支持 BOOL、位串、整数、REAL、LREAL、TIME。常量支持十进制整数及实数、布尔量和非负单单位时间量。输出可绑定同类型已识别可写的无地址全局或局部变量。 |
| 保留只读 | 连线占位符 `???`、未填入操作数的缺省输入、EN、ENO、多路输入关系不明确的节点，以及连接后续元件的输出。只向终端输出或仅连结束汇接点的输出改绑变量。数组、结构成员、直接地址、复杂表达式、未知/自定义接口和不明确的声明不能作为新绑定。 |
| 写回验证 | 原工程 SHA256、LAD 块 SHA256 和旧值均必填。只修改指定输入/输出操作数的原生字符串记录。重开副本后逐项比较所有既有 LAD 网络、显式文本、节点和连线，另按编辑区间逐字节核对完整解包归档。交付副本前复核原件 SHA256。 |
