# PLC / HMI 工程工具合集

在 Windows 上离线查看信捷、禾川的工程文件，定位程序块、梯形图网络或画面控件，并把支持的修改保存到新副本。

| 工程类型 | 文件 | 使用说明 | 图形入口 | 制作依据 |
|---|---|---|---|---|
| 信捷 PLC | `.xdp` | [XDP 工具](xdp/README.md) | [XDP工程工具.pyw](xdp/XDP工程工具.pyw) | XDPPro 3.8.2_20261106 |
| 禾川 PLC | `.scprj` | [SCPrj 工具](scprj/README.md) | [SCPrj工程工具.pyw](scprj/SCPrj工程工具.pyw) | Sysctrl Studio 2.5.0.2150 |
| 信捷 HMI | `.xjp` | [XJP 工具](xjp/README.md) | [XJP工程工具.pyw](xjp/XJP工程工具.pyw) | TouchWin Pro 2.4.1.260820r |
| 禾川 HMI | `.hmi` | [禾川 HMI 工具](hechuan-hmi/README.md) | [禾川HMI工程工具.pyw](hechuan-hmi/禾川HMI工程工具.pyw) | HC Touch VPro 1.3.68 |

## 第一次使用

下载并解压整个仓库，或用 Git 克隆。建议使用 Windows 和 Python 3.12。命令行使用标准库，图形界面需要 Python 的 Tkinter 组件。在本地双击上表对应的 `.pyw` 文件，或在仓库根目录打开 PowerShell。

没有工程文件时也能查指令与控件用法：

```powershell
py -3 xdp --instruction TMR
py -3 scprj --instruction MC_CamIn
py -3 xjp --guide 功能键
py -3 hechuan-hmi --guide 功能键
```

查看自己的工程时，把下面的路径换成本机文件路径。PLC 的 `--blocks` 列出程序目录；HMI 的 `--summary` 显示工程概要。

```powershell
py -3 xdp "工程.xdp" --blocks
py -3 scprj "工程.scprj" --blocks
py -3 xjp "工程.xjp" --summary
py -3 hechuan-hmi "工程.hmi" --summary
```

需要按画面、文字或坐标寻找 HMI 控件时，可使用[共用控件查询入口](control-query/README.md)。两个 PLC 图形界面从仓库的 `project_ui/` 读取共用表格组件。

## 修改与验证

在仓库根目录运行统一入口，按输入文件后缀自动选择工具。下面用信捷 HMI 举例，其他三种格式使用相同命令。在 Windows PowerShell 中也可用 `.\plc-hmi.cmd` 代替 `py -3 plc-hmi`。

```powershell
py -3 plc-hmi inspect "工程.xjp"
py -3 plc-hmi preview "工程.xjp" --changes "修改.json"
py -3 plc-hmi apply   "工程.xjp" --changes "修改.json" --out "副本/工程.xjp"
```

1. `inspect` 返回 UTF-8 JSON。PLC 返回程序目录，HMI 返回可写字段。用结果中的 `source_sha256` 锁定输入版本。
2. PLC 沿用各工具的 JSON 清单，在顶层加入 `source_sha256`。ST、XML 等附属文件仍相对于清单目录读取。HMI 可用下方的清单结构；原有编辑项数组也可直接使用，此时在 `preview` 和 `apply` 命令上加 `--expected-sha256 <读取时的SHA256>`。两处同时指定时，摘要须一致。
3. `preview` 调用正式写入器，在系统临时目录生成副本、回读并清理。看输出的 `changes` 可核对修改前后的值。XDP 另列清单目标及实际变更的工程成员、XML 路径；仅有字节级差异的成员用摘要表示。SCPrj 按程序块、变量、网络或引脚显示，HMI 按画面、控件、字段显示。
4. 核对预览后，用同一源工程、清单及附属文件执行 `apply`。输出文件必须是全新的同格式文件；SCPrj 还需要独立空目录。源工程、清单或附属文件有修改时请重新预览。验证结果中，`file_readback` 表示文件回读；厂家打开、离线编译和设备运行分别记录为 `not_run`。

HMI 清单示例。将摘要和编辑项替换成自己工程的 `inspect` 结果，`expected` 为读到的旧值，`value` 为要写入的新值。

```json
{
  "source_sha256": "填入读取时的64位十六进制摘要",
  "edits": [
    {"page": 1, "object_id": "0", "field": "text:0", "expected": "启动", "value": "运行"}
  ]
}
```

## 按格式制作和查询

- [信捷 HMI](xjp/AUTHORING.md)：用 `py -3 xjp 示例.xjp --compose 制作.json --expected-sha256 SHA --save-copy 新.xjp` 追加对象或画面，含模板、网格、标签选择和受限独立构造。空配置布局不是功能组态。
- [禾川 HMI](hechuan-hmi/README.md)：先 `py -3 hechuan-hmi 示例.hmi --templates`，再用 `--edits`、`--expected-sha256` 和 `--save-copy` 创建副本。
- [共用查询](control-query/README.md)：批量定位、矩形叠放、地址引用和配套 PLC 全局变量只读核对。XJP 可用 `--find-control --references` 核对共享引用。
- 信捷 PLC 可重复指定 `--find-instruction` 并用 `--calls-only` 限制为 ST 调用；禾川 PLC 的 `--pin-fields` 支持多个 `--network` 及 `--instance`、`--pin` 筛选。
- 各格式原生命令行写入前请重新获取快照。PLC `--apply` 要求 `source_sha256`，ST 项另需 `expected_block_sha256`。HMI 修改既有字段需 `expected` 原值。制作新对象请使用对应格式的原生命令。

## 运行测试

在仓库根目录的 PowerShell 执行。测试使用合成数据和随仓库分发的索引。XJP 的画布文字排版测试还会在 Node.js 可用时运行。

```powershell
py -3 -X utf8 -m unittest discover -s xdp/tests
Push-Location scprj
py -3 -X utf8 -m unittest discover -s tests
Pop-Location
py -3 -X utf8 -m unittest discover -s xjp
py -3 -X utf8 -m unittest discover -s hechuan-hmi
py -3 -X utf8 -m unittest discover -s tests
py -3 -X utf8 -m unittest discover -s control-query
```

GitHub Actions 在推送和拉取请求时执行原有五组测试。统一入口测试使用四种合成工程，覆盖预览差异、源文件保持、源版本变化时拒写、已有目标保护及保存后回读。
