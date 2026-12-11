# 信捷 XDP 离线工程工具

本工具、命令行、图形界面和指令资料按 **信捷 XDPPro 3.8.2_20261106** 制作。工程自己的保存版本由 `--summary`、`--find-instruction` 读取。按助记符查询手册、按工程实物定位、查证据与维护数据的方法见[指令索引使用说明](reference/README.md)。

```powershell
py -3 xdp --instructions
py -3 xdp --instruction 'LD='
py -3 xdp '工程.xdp' --find-instruction TMR
py -3 xdp '工程.xdp' --wire-code 12
```

双击同目录的 **XDP工程工具.pyw**，选择信捷 XDPPro 工程。图形界面使用 Python 3.10+ 自带的 Tk。所有修改写入新的 XDP 文件。

## 在界面中查看和修改

- 打开工程后先显示工程概览。左侧分类来自当前工程，包括程序块、主梯形图与调用、全局变量表、自定义类型、运动轴、网络与通讯、硬件与参数、寄存器、监控、跟踪和归档成员。工程未配置的对象不会被虚构为任务或模块。
- 选中 ST 块可直接编辑正文，也可以导出当前 ST。选中梯形图模块可查看指令、操作数、连接图和页码。无法确认方向的连线按原始编码显示。
- 选中配置对象后先显示「工程内容」。变量、类型成员、地址映射、监控和其他多列记录以表格显示，拖动表头边界可调整列宽。需要改值时，切换到「可编辑字段」，双击一行或点击「修改选中字段…」。在多个对象之间切换可以保留待写入的编辑，点击「保存编辑副本…」可写入新文件。
- 用 Ctrl+F 搜索工程。工程对象索引与归档成员入口可查看分类对象以外的数据。二进制内容按可用的预览方式显示。
- 「导出解析包…」保存工程概览、工程对象索引、可编辑配置字段、各块 ST 正文、分页梯形图 SVG、成员预览及一份完整原始 XDP。「按清单生成副本…」与命令行使用相同的 JSON 格式。

例如在 ST-2 样本中，展开「运动轴」并选择轴 0，即可在「可编辑字段」按中文名称找到单位、每圈脉冲、速度、加减速或软限位参数。选中「本机 I/O」可改输入滤波时间。监控项可改显示格式，寄存器注释可按地址修改。HD 初始化数据按地址段显示，每段最多 128 个字。

在该样本中，共识别 1,945 个配置编辑项，其中每轴 56 项、共 6 轴。I/O 地址映射和未识别的专有参数保留只读；没有配置实例的轴组、PID、Modbus 等不能据此认定可写。修改代码、声明、映射或参数后，需要以对应 XDPPro 工程的检查、重新编译结果为准。

## 命令行

`--blocks` 返回程序块、主梯形图入口及工程 SHA256，使用结果中的 `id` 调用 `--object`，或用 `block` 的 PLC 限定名称调用 `--block`。ST 修改项可附 `expected_block_sha256`，取自目标块的 `block_sha256`。顶层 `source_sha256` 用于核对整份工程。

在仓库根目录运行下列 PowerShell 命令。

```powershell
$src = '工程.xdp'
py -3 xdp "$src" --summary
py -3 xdp "$src" --json
py -3 xdp "$src" --object overview
py -3 xdp "$src" --fields 'prjinfo.xmd'
py -3 xdp "$src" --block 'S00_Step'
py -3 xdp "$src" --export '解析.zip'
```

`--object` 使用 `--json` 中的对象 ID。用 `--block-out 文件.st` 配合 `--block` 将正文保存为新的 UTF-8 文件。用 `--fields` 列出某个成员中可写字段的完整路径和原值，可以直接将其中一项复制到清单的 `config` 数组，修改 `value`。

## 写回清单

以下示例修改工程描述、在已有用户表新增两个无显式地址的普通 BOOL，再在主梯形图末尾追加一行「常开触点 → 普通线圈」。同一清单可包含 `"st": [{"block":"S00_Step","source_file":"S00_Step.st"}]`，文件路径相对于清单，内容为完整替换正文。

```json
{
  "config": [
    {"member":"prjinfo.xmd","path":"./ProjectDesc[1]","old":"","value":"离线工程验证"}
  ],
  "globals": [
    {"table":"GVL_ALL","name":"XdpTest_Input","comment":"离线验证触点"},
    {"table":"GVL_ALL","name":"XdpTest_Output","comment":"离线验证线圈"}
  ],
  "lad": [
    {"block":"梯形图","contact":"XdpTest_Input","coil":"XdpTest_Output"}
  ]
}
```

可选的 `source_sha256` 锁定源工程版本。字段原值不符、变量重名、输出文件已存在，工具均会报错。多 PLC 工程的新增对象可指定 `plc`（如 `plc1`）。副本发布前会验证归档成员、修改后的字段及 ST 正文。新增梯形图支持已识别的文件版本 5、12 列、单主模块镜像格式，触点和线圈使用内部 BOOL。

`globals` 项可增加 `"map":"X10000"` 或 `"map":"Y0"`，创建绑定 X/Y 八进制地址的 `BIT` 变量；此时若指定的用户变量表不存在，会新建该表（例如 `"table":"GVL_IO"`）。地址重复、名称冲突或非八进制地址会拒绝写入。新表采用表格声明模式。工具仅验证工程记录格式，实际可用点数、模块槽位和编译合法性需在对应厂家软件中核对。

`imports` 数组可用 `{"source_file":"FB_Cylinder.st"}` 导入新的完整 ST 功能块，或用同样方式导入单个 `TYPE 名称 : STRUCT ... END_STRUCT END_TYPE`。文件路径相对于清单，可指定 `plc`。目前只支持无声明初值的标量变量和标量结构成员；正文与声明分别写入厂家记录。导入对象重名会拒绝写入，并在发布副本前回读新增 FB 正文。此功能不替代厂商编译器；跨平台的类型、定时器和初始值需先适配。

`locals` 数组可在已有、未加密且采用表格声明模式的 ST 块中追加局部变量或 FB 实例。例如 `{"block":"A00_Mian","name":"fb气缸测试","type":"FB_Cylinder","scope":"VAR","comment":"气缸测试实例"}`。`scope` 可为 `VAR`、`VAR_INPUT`、`VAR_OUTPUT` 或 `VAR_IN_OUT`，默认 `VAR`；类型须为基础类型或已存在的用户结构/POU 类型。可配合 `st` 同时写入调用正文，声明重名和未知类型会拒绝写入；修改声明时清空该块旧编译缓存，仍需厂家软件重新编译。

`native` 数组可将厂家导出的未加密 ST 功能块 `.xpou` 原生记录替换到已有同名块：`{"kind":"pou","name":"FB_Cylinder","source_file":"FB_Cylinder.xpou"}`。声明顺序、数组、指针、占位和正文均按导入记录保留。`{"kind":"remove_pou","name":"旧块名"}` 从副本移除指定ST块，调用方必须同步处理；工具不自动判断引用。`kind:"type"` 配合 `name`、`source_file`（UserStructTypeInfo XML）及 `declaration_file`（完整类型表文本）可替换唯一类型表中唯一匹配的结构类型。多类型表要求本次只修改该类型的声明，其余文本保持原样，并核对标量及从0开始的一维数组成员与XML一致；同一清单连续替换时，每份声明文件需接续上一项的结果。可选 `plc`；原生替换会回读记录和全部ST正文，仍需厂家编译。

原生清单还支持 `add_pou` 新增xpou块、`add_type` 追加结构类型及其声明、`global_table` 新增用户变量表、`global` 替换已有单个全局变量记录。新增结构和全局表仍需提供对应原生XML，新增名称冲突会拒绝写入。`axis_config` 用于在保留原轴记录的基础上新增一个虚轴（SFD8000=1），并核对控制轴数；`system_axis` 追加对应的BMC_AXIS_REF系统引用。轴配置与系统引用必须在清单中同时处理，并以厂家编译和运行验证为准。

`global` 调整同一基础类型的数组长度时，同步表内已有的唯一文本声明。文本与原记录不一致或出现多个声明时拒绝写回，防止切换声明模式后恢复旧上限；空文本视图保持为空。

使用 `BMC_A_XXX` 单轴功能块时，除 `XJBasicMotionControlAxisData` 外，还需启用 `XJBasicMotionControlAxis`。`native` 的 `library` 操作可通过 `IECPOULibraryUsingInfo` XML追加库名和版本，例如V1.1.2；已存在相同版本时保留，版本不符时拒绝。数据类型库不能替代运动功能块库。

`native` 的 `real_types` 操作针对已有类型表，将其成员类型及文本声明中的 `LREAL` 改为 `REAL`，并设置重新编译标记；`name` 为类型表名，`source_file` 为转换后的 `UserStructTypeTable` XML。工具拒绝同时修改其他类型内容。POU 声明和受影响的自动地址缓存需配套处理；厂家库引脚类型保持原定义。库已启用不代表目标机型、固件支持该库中的全部指令，仍需核对每条指令的适用范围。

工程组织支持三个受限原生操作：`rename_global_table` 的 `name` 指定旧用户表，`source_file` 内容为 `<GVTName>新表名</GVTName>`，只改表名及已有文件夹中的表引用，保留变量、地址和保持属性。`pou_folders` 使用版本0的 `SerialFolders` XML，支持厂家格式的一级POU文件夹（Type=143），核对UUID、已有POU和唯一归属，拒绝混入其他对象或嵌套分类。

`rename_pous` 使用 `<RenamePOUs><POU old="旧块类型" new="新块类型"/></RenamePOUs>` 同批重命名未加密的 ST 功能块，按类型字段和声明位置同步普通实例、数组、注释及已有文件夹引用。实例标识符保持原样。遇到正文中语义不明确的旧名称或不支持的成员声明会报错。受影响的块需要厂家重新编译；可在同一清单将 `pou_folders` 排在本操作之后整理目录。

`main_entry` 将唯一的主梯形图SM0常通POU入口切换到新实例，原生XML为 `<MainEntry><PreviousInstance>旧实例</PreviousInstance><InstanceName>新实例</InstanceName><TypeName>已有FB类型</TypeName><TableName>目标用户表</TableName></MainEntry>`，`name` 为新实例名。它同步两个梯形图镜像，将实例移入空声明的目标用户表，并清除旧实例地址缓存；源表的单行、无初值普通实例声明同步移除。只支持已确认的单网络格式，存在其他ST引用、复杂声明或复杂网络时拒绝。所有操作仍须厂家打开与重新编译验证。

生成副本的 PowerShell 示例

```powershell
py -3 xdp "$src" --apply '变更.json' --out '修改副本.xdp'
```
