# 禾川 M 系列指令与功能块

本索引按 **Sysctrl Studio 2.5.0.2150 中文版**制作。运行命令使用 Python 标准库。资料仅供禾川 `.scprj` 工具维护。从工作区根目录执行以下命令。

```powershell
py -3 scprj --instructions
py -3 scprj --instruction TON
py -3 scprj --instruction REAL_TO_INT
py -3 scprj --instruction MC_CamIn
py -3 scprj --instruction G17
```

`--instruction` 接受不区分大小写的完整名称。结果中 `function` 和 `execution` 说明用途和执行条件。`pins` 按厂商表顺序给出输入、输出、类型、范围、含义和缺省值。`example.language` 区分 ST、LAD 或 CNC。LAD 示例使用一个实例和带方向的连线，选择符合该机型范围与枚举的输入值。ST 中的符号变量按引脚表声明。CNC 代码由 `MC_CoorMotion` 执行。`pdf_page` 使用 PDF 阅读器从 1 开始的页序，`help_topic` 为中文版帮助的目录路径。`software` 和 `sources` 随每一条查询输出。

## 资料范围

| 厂家资料 | 版本 | 纳入的单条资料 | 可查名称 |
|---|---|---|---:|
| M系列基础逻辑指令手册V1.0 20250612.pdf | 2025-06 V1.00 | 82 个指令小节，对应 488 个具体名称，另有 8 个当前帮助中的指令 | 496 |
| M系列控制器-运动控制指令手册V1.0 20250724.pdf | 2025-07 V1.00 | 81 个指令小节，对应 83 个名称，另有 3 个当前帮助中的指令。共 72 个功能块、14 个 CNC 代码名称 | 86 |
| M系列运动控制器_通讯指令篇_V1.00_240528.pdf | 2024-03 V1.00 | 34 个指令小节及 5 个当前帮助中的指令名称 | 39 |
| Sysctrl Studio 中文帮助，指令说明 | 安装构建 2.5.0.2150 | 核对全部 234 个末级主题，其中 212 个为指令接口或 CNC 语法，其余 22 个为概览、示例、规格和错误码。与 PDF 合并去重后，目录共有 470 个函数或语法指令、137 个功能块、14 个 CNC 名称 | 621 |

完整条目在 [instructions.json](instructions.json)。400 个具体类型转换分别在两组系统库中查到对应名称，按 20 个输入类型和 20 个输出类型分别建项，见基本逻辑手册 §2.10。帮助中的对应关系表有具体值时，记录在 `manual_values`。CNC 的 M 代码按带编号参数的一种语法建项。

当前安装下的中文 PDF 位于 `C:\Program Files (x86)\Sysctrl Studio\2052\help\M系列手册\指令手册`，中文帮助为同一 `help` 目录的 `help.chm`。PDF 与 CHM 的 SHA256 见索引中的 `sources`。生成器 [build_index.py](build_index.py) 读取中文帮助、PDF 目录与正文，并以 `device.sys/ddf/syslib/1.2.4.0` 的 PR1、PR2 库和型号限制表核对。仅重建索引时需要 7-Zip 和含 lxml、pypdf、pypdfium2 的 Python 环境。

厂家资料的部分目录标题或接口有差异。例如下降沿 `F_TRIG` 在基础逻辑手册 §2.1.2，读取指定位 `GetBitofWord` 在 §2.14.1，实际指令名已按正文和系统库纠正。运动手册 §5.10 的 `MC_SetCamTappet`、§8.7 的 `MC_GetMCodeStatus` 已核对 PDF 接口。轴组位置读取支持按手册长名 `MC_AxesGroupReadActualPosition` 查询，返回库中名称 `MC_AxesGroupReadActualPos`。旧通讯手册 §2.11 的 `Mds_UserDefine` 单独保留；当前帮助和库使用 `Serial_UserDefine`。

## 机型和工具能力

| 需要判断的事项 | 查阅字段与方法 |
|---|---|
| 厂家软件、系列及具体硬件 | `models.by_series` 区分手册明列机型与系统库仅含符号。PR1 对应 M500，PR2 对应 M100、M500S。对照 `models.manual`、`restricted` 中的完整子型号、轴/总线种类与硬件配置。基础逻辑见 §1.1、运动见 §3.3、通讯通道规格见 §4.9。CNC 仅适用于运动手册所列 M500 系列。 |
| 工具能读 | `--blocks` 查调用任务和块，`--find-instruction` 按指令/实例名定位。LAD 调用显示节点 ID、块、网络、完整输入输出和连接。空绑定、串行使能和文件中的 `???` 保留原值，配合边和源网络核对。ST 会跳过字符串、行注释和嵌套块注释。 |
| 工具能写 | 按清单向新目录写独立工程副本。可替换 ST 整块、追加内部 BOOL 或简单 LAD 网络，以及改写可定位的功能块标量引脚绑定。操作数连线、复杂 LAD 拓扑、CNC 和硬件配置保留只读。[引脚选择器、类型、证据和边界](lad_pins.md) |
| 样本已验证 | 单条查询 `verification.real_projects` 按内容 SHA 去重，给出该名称出现的工程数，分列 LAD 节点、ST 直接调用及 ST 运算或跳转位置。已定位只说明在工程文件中找到该处。 |
