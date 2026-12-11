# SCPrj 离线工程工具

制作依据为 **Sysctrl Studio 2.5.0.2150 中文版**。指令库对照安装目录的系统库集合 1.2.4.0。工程本身的保存版本、归档版本和系统库集合可随工程变化。

双击本目录的 **SCPrj工程工具.pyw**，选择一个 `.scprj` 工程。图形入口的「关于」及 CLI 的 `--help` 显示制作版本。工具直接读取文件，使用 Python 3.10 或更高版本的标准库，图形界面使用 Tk。

## 按厂家指令或实例名定位

从工作区根目录运行以下命令。第一条列出全部名称，第二条返回类型、引脚、触发方式、适用机型、示例、厂家章节和验证层级。后两条显示真实工程中命中的块和网络，并可按网络号复查输入、输出、操作数和连线。[厂家资料和版本说明](reference/README.md)

```powershell
py -3 scprj --instructions
py -3 scprj --instruction MC_CamIn
$src = '工程.scprj'
py -3 scprj "$src" --find-instruction MC_CamIn1
py -3 scprj "$src" --block '轴控' --network 30
py -3 scprj "$src" --find-instruction ADD
```

ST 可按直接调用名、已解析的标量实例、二元算术、逻辑、比较及 JMP 定位。ADD、SUB、MUL、DIV 和 EXPT 分别识别 `+`、`-`、`*`、`/` 和 `**`。结果包含块名、行列、源码行和块 SHA256，方便核对运算符两侧的实际操作数。算术查询跳过一元正负号、字面量及注释中的符号。数组或成员实例可用 `--block` 导出正文核对。LAD 的 `contact`、`coil` 按节点类别查询。请同时核对 `match_count`、程序块、网络号、节点标识和 SHA256。节点偏移只在这份文件中有效。

## 查看工程

`--blocks` 返回程序目录、任务调用顺序及启停标志（如已识别）。`--block "块名" --network 3` 精确读取 LAD 网络 3。ST 修改项可附 `expected_block_sha256`，取自目标块的 `block_sha256`；顶层 `source_sha256` 取自同一次查询。

左侧可选程序块、任务、变量表、硬件、通讯和运动配置。ST 页显示源码，LAD 网络可查看指令、操作数和连接图。`Ctrl+F` 在整个归档里搜索文字。「导出解析包」可以保存 ST、梯形图连接图、工程 JSON 和完整的解包数据。实测归档版本为 `2.4.0.1450` 和 `2.5.0.1859`；部分专有字段以原始值或字节偏移显示。

在仓库根目录的 PowerShell 中，也可以直接读取。请将示例路径、块名和网络号替换为本次工程的值。

```powershell
$src = '工程.scprj'
py -3 scprj "$src" --summary
py -3 scprj "$src" --block "自动流程"
py -3 scprj "$src" --block "自动流程" --block-out "$env:TEMP/自动流程.st"
py -3 scprj "$src" --json
py -3 scprj "$src" --export "$env:TEMP/工程解析.zip"
```

## 写入工程副本

当前写回支持替换现有 ST 块正文、追加内部 BOOL、追加常开触点及普通线圈网络，以及按网络、节点、实例和方向修改 LAD 功能块标量引脚。`--block 轴控 --network 7 --pin-fields` 提供引脚选择器、原值、类型和连线限制。写回后逐项比较所有原网络，核对解包归档的未改字节。[功能块引脚操作](reference/lad_pins.md)

准备 UTF-8 JSON 变更清单，在 GUI 点击 **「按清单生成副本」**，依次选择清单、放置副本的父目录和新工程名称。工具创建独立的输出目录，成功后打开新副本。以给示例工程添加两个测试变量和一个梯形图网络为例：

```json
{
  "globals": [
    {"table": "流程变量", "name": "GitTest_ST", "comment": "ST 内部测试位"},
    {"table": "流程变量", "name": "GitTest_Lad", "comment": "梯形图内部测试位"}
  ],
  "lad": [
    {"block": "轴控", "title": "离线修改验证", "contact": "GitTest_ST", "coil": "GitTest_Lad"}
  ]
}
```

如需同时修改 ST，在同一清单的顶层加入 `"st": [{"block": "自动流程", "source_file": "自动流程.st"}]`。`source_file` 按清单所在目录解析，内容是该块的**完整替换正文**。可先通过「导出解析包」取得原有 ST 再编辑。也支持用 `source` 直接给出完整源码，以及用顶层 `source_sha256` 指定预期的输入工程版本。

命令行可使用同一份清单。把清单和 ST 源文件放在交付工程目录之外。以下命令会在父目录下新建只含一份 `.scprj` 的副本文件夹：

```powershell
py -3 scprj "$src" --apply "变更.json" --out "副本/工程.scprj"
```
