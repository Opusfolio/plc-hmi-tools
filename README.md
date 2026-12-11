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

先读取当前工程和目标字段，再按对应工具说明准备清单。将写入结果保存为新副本，重新读取并核对变更。需要确认厂家兼容性时，应使用对应版本的厂家软件打开并离线编译；设备运行需单独验证。

## 运行测试

在仓库根目录的 PowerShell 执行。测试使用合成数据和随仓库分发的索引。XJP 的画布文字排版测试还会在 Node.js 可用时运行。

```powershell
py -3 -X utf8 -m unittest discover -s xdp/tests
Push-Location scprj
py -3 -X utf8 -m unittest discover -s tests
Pop-Location
py -3 -X utf8 -m unittest discover -s xjp
py -3 -X utf8 -m unittest discover -s hechuan-hmi
```
