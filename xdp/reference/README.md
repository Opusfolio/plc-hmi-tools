# 信捷 XDP 指令用法与定位

制作依据为 **XDPPro 3.8.2_20261106** 的简体中文安装目录和下列八本厂家手册。工作区 261 个不同 SHA256 的工程覆盖 XD1、XD2、XD3、XD5、XDM、XDH、XL5H、ZG3 共八个系列、23 个具体 CPU 型号。工程记录的保存版本共有 9 种，从 3.7.17b（2023-10-12）到 3.8.2（2026-11-06）。每次定位会返回当前输入工程的保存版本和 CPU。

## 按名称和工程查

```powershell
py -3 xdp --instructions
py -3 xdp --instruction TMR
py -3 xdp --instruction 'LD='
py -3 xdp --instruction CNT_FB
py -3 xdp '工程.xdp' --blocks
py -3 xdp '工程.xdp' --find-instruction TMR
py -3 xdp '工程.xdp' --wire-code 12
py -3 xdp '工程.xdp' --find-instruction TMR --in-block '从 --blocks 复制的 id'
py -3 xdp '工程.xdp' --instruction BMC_A_POWER
```

1. 单条结果中，`function` 为用法摘要，`models` 为型号依据，`execution` 为触发或执行条件，`example` 为最小接线、指令行、ST 片段或厂家模板。多个变体保留独立的内部代码与触发条件。涉及固件、轴、通讯、连续参数区时，结合 `manual_sections` 中的规格、参数表和原 PDF 确认。
2. 梯形图的 `lad_signatures[].operands` 按输入顺序排列，`bit`、`word` 为该位置允许的地址族，`forms` 为寻址形式。常量标志保留厂家原值，常数的实际类型见操作数表。`trigger` 保存各内部编码的编辑器属性。定时器 TMR 的实际动作是条件导通后持续计时，达到预置值后接通定时触点，见基本指令篇 3-15。`editor_operands` 为编辑器检索表的变量类型。ST 的 `pins`、`pou_signatures`、`st_signatures` 和 `st_template` 按随装厂家定义提供。手册独有的 POU 还应查看 `manual_sections` 内的变量表或对应页的引脚图。工艺库的 `parameter_tables` 提供提取到的参数名称、类型、解释和 PDF 页。
3. `capabilities` 分列厂家适用性、工具可读、工具可写、实样命中。以 `LD 精确助记符` 或 `ST 词法候选` 对应的工程数判读。梯形图命中提供 PLC、程序块 ID、从 0 开始的行列、助记符、按顺序保存的操作数。ST 命中提供块名、块 SHA256、从 1 开始的行列与原行。字符串及注释中的片段会跳过。符号 `()` 的候选定位到左括号，ST 中同名变量、函数和功能块实例须结合声明与上下文确认。无块筛选时仅将与模块记录完全相同的主入口镜像折叠。未识别的梯形图行见 `unparsed`。
4. 修改时将当前的 `source_sha256` 放进变更清单，修改 ST 还应写入其 `expected_block_sha256`。原工具能整块更新 ST，以及在已支持的工程结构中追加由内部 BOOL 组成的简单常开触点/线圈梯级。写入独立新文件，再查目标和未修改对象。命令和清单例见[工具使用说明](../README.md)。

## 手册与版本

页码统一采用 PDF 文件的第几页，含封面。命令返回手册名称、封面版次、原文件名、PDF SHA256、章节和 PDF 页码。本机随装资料位于 `C:\Program Files\XDPPro\3.8.2_20261106\zh-CHS\Help`。

| 厂家手册 | 封面版次 | 用途 |
|---|---|---|
| XD/XL/XG 系列可编程控制器用户手册［软件篇］ | PD03 20261026 1.6 | 编程环境、POU 与版本条件 |
| XD/XL 系列可编程控制器用户手册［基本指令篇］ | PD05 20261030 1.7 | 基本顺控、应用指令、特殊指令、ST 和系统功能块 |
| XD/XL 系列可编程控制器用户手册［定位控制篇］ | PD02 20260114 1.2 | 脉冲定位、高速计数和插补适用范围 |
| XDH/XLH/XG2 系列可编程控制器用户手册［高级运动控制篇］ | PD11 20250717 1.4.1 | 运动轴、轴组、凸轮、EtherCAT 及 POU |
| 以太网通讯用户手册 | PD07 20260114 1.5 | 以太网通讯指令 |
| XD/XL 系列可编程控制器用户手册［硬件篇］ | PD01 20260114 1.5 | 实际硬件和接口范围 |
| 工艺库用户手册 | PD12 20230828 1.1 | 追剪与飞剪功能块 |
| ZG 系列整体式控制器用户手册 | ZC01 20250221 1.0 | 第 3.2 节的 ZG 指令表。ZG3 排除 3.2.4 明定仅 ZGM 支持的插补。见[厂家产品页](https://www.xinje.com/web/productInfo/index?indexGroup=0&seriesId=102)和[厂家署名手册副本](https://uploadfile.gongkong.com/Upload/gongkong/technicalDataAttachment/202502/24/755d4a5982df4f67b80472229f198764.pdf)。 |


[指令索引](instructions.json) · [匿名使用统计](sample_coverage.json)
