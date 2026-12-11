# 禾川 HMI 工程工具（HC Touch VPro 1.3.68）

本目录独立处理 `.hmi`，供代理直接检查及按清单修改工程，再用独立画布核对副本。无需用户手工填写编辑表单。不依赖 TXP、XJP 工具，不执行厂家 DLL，不连接 PLC，不向外部服务发送 HMI 内容。

## 查控件用法和本次工程里的对象

[控件用法](控件用法.json)以 **HC Touch VPro 1.3.68** 为制作版本。“元件”工具栏收录 60 项，“资料/历史”工具栏收录 22 项，含 65 种画面元件、窗口计时器、窗口动作触发与 15 种工程或背景设置。另附“能源需量显示”的厂家资料记录。其创建入口和适用型号待核实。IIOT 页的 MQTT、OPC UA 和数据服务为通讯配置。

```powershell
py -3 hechuan-hmi --version
py -3 hechuan-hmi --guide
py -3 hechuan-hmi --guide 功能键
py -3 hechuan-hmi "工程.hmi" --find-control FK_0
py -3 hechuan-hmi "工程.hmi" --find-control --page 10 --at 400 100
py -3 hechuan-hmi "工程.hmi" --find-control FK_0 --page 10 --at 400 100 --switch-to 11
py -3 hechuan-hmi "工程.hmi" --find-control --page 10 --object-id 655361
py -3 hechuan-hmi "工程.hmi" --find-control 矩形 --page 10
py -3 hechuan-hmi "工程.hmi" --find-setting 配方数据库
```

上述编号仅示范参数。先查看全工程同名候选，再用本次工程的画面编号、命中点、动作及对象编号缩小范围。坐标查询列出该画面保存的所有命中外框，右边和下边不含。可按直线、自由线、连接线、弧、椭圆/圆、扇形、矩形或多边形查询，名称由本次对象的 ETY54 与 CTP.MOD 共同确定。“几何图形”可查整个类型。工程设置可用 `--find-setting` 按名称读取 PLC控制、排程、触发条件、资料取样、事件登录、导入/导出、动作触发(背景)、资料传输(背景)、操作记录设置及配方数据库，结果含数据库成员、表、记录编号和当前工程 SHA256。

| 查询字段 | 工程或厂家依据 |
|---|---|
| `page`、`object_id`、`order` | 当前对象所属画面的 EBN、元件行 EID 及排列顺序 BEW。跨页同名时须核对 EBN 和 EID。 |
| `object_name`、`name_source` | 厂家对象名前缀配合 PCN.ESI。来源标明对象树实样或随版《元件 ID 对应表》。未确认前缀时用 EID。 |
| `bounds`、`texts`、`stored_state` | 已保存的范围 OBS.NOR、各状态/语言 TEX.TCB 及外观 PCN.PBS.STV。运行时状态须另验。 |
| `bindings` | 常规读取/写入引用 CTP.RED、WRI 联到 location_table。其他专用地址可检查 --json 原始分区。 |
| `switch_to` | 只解释已核实的功能键直接切页模式 CTP.FFF=0 和目标 FBN。其他动作以原始字段和厂家属性窗为据。 |
| `match_count`、`writable_fields` | 核对候选总数，再从本次目标的可写清单取出原值、范围和字段路径。 |

每份用法列出软件名称、创建入口、常用属性、地址/状态/动作、最小配置，以及厂家支持、工具可读、工具可写和样本核对状态。资料来自本机两页工具栏、厂家随版中文《Help.chm》、编译语言资源和元件类名。实开属性包括功能键、绘图、图片检视、二维码显示。软件可随型号或工程配置禁用项目。目录中每条引用注明来源层级，缺少独立章节的项目单独标识。

## 直接编辑后端

`writer.py` 提供统一接口：

```python
from writer import load_snapshot, save_copy
snapshot = load_snapshot("原工程.hmi")
# 先从 snapshot["fields"] 选择实际存在且允许编辑的字段。
edits = [{"page": 10, "object_id": "1", "field": "text:0:0", "value": "合成示例"}]
result = save_copy("原工程.hmi", "工作文件/工程/新副本.hmi", edits, snapshot["source_sha256"])
```

以上编号和文字仅为合成示例。每个字段记录包含 `page`、`page_name`、`object_id`、`type`、`field`、`value`、原始 JSON 路径及类型/范围约束。编辑项需要 `page/object_id/field/value`，可附 `expected` 核对旧值；目标取自本次字段快照。按文字或坐标定位请见[控件查询](../control-query/README.md)。

命令行按以下方式保存。

```powershell
py -3 hechuan-hmi "原工程.hmi" --fields --out "work/禾川HMI工具/字段.json"
py -3 hechuan-hmi "原工程.hmi" --edits "work/禾川HMI工具/edits.json" --save-copy "work/禾川HMI工具/任务/工程/新副本.hmi" --expected-sha256 "读取时的64位SHA256"
```

`edits.json` 根节点为编辑项数组。每个新工程副本使用独立目录，里面只放一份 `.hmi`。真实项目在其 `.generated/HMI/资料/工作文件/` 下保存副本和工作文件，项目验证记录放在同级 `验证记录/`。通用统计和合成试验使用 `work/tests/禾川HMI工具/`。

当前可写范围：

- 已核实的 13 种普通元件的无旋转 `OBS.NOR` 开放 `x`、`y`、`width`、`height`。另有 27 种固定矩形元件开放 `x`、`y`。坐标为 -32768～32768 的整数，宽高为 1～8192，各元件以本次快照为准。
- 八种 ETY54 几何图元已核对 DW_ 对象树名称及绘图模式。已有实线外框支持 `outline_width` 改为 1～8。固定二维码支持 `qr_string`，原值须为 1～128 个 ASCII 字母、数字、下划线或连字符；新值限同一字符集且长度为 1 至原长。相应模式和字段形状见逐项用法。
- 独立 `TEX.TCB` 文字：`text:状态编号:语言编号`，最多 4096 字符。关联共享词库 `TFL/UID` 的文字不开放，清单 `excluded` 会说明原因。
- 只修改既有叶值，不新增/删除元件、画面或状态。矢量 `POL`、旋转布局、共享词库联动、地址、动作、图片、字体及数值格式尚未开放写入；原属性仍可读取。文字布局 `DIS` 不自动重排或调整尺寸。

保存约束与验证：

- 永不写入源文件，永不覆盖已有目标或链接；源 SHA 自读取后、生成期间或保存期间变化时拒绝或撤回自己的新副本。
- 仅支持已核对的 HMI02 连续目录包；`Cell.db` 在内存中修改，调整目录长度/偏移，其余成员（包括未知成员、其他数据库及图片包）逐字节保留。
- SQLite 禁用扩展、启用 `trusted_schema=OFF`，含触发器或虚拟表即拒绝写入；不会执行工程脚本或数据库视图。
- JSON 按原文标量位置替换，保留未知字段的数值词法、转义和格式。完整比较所有表行/列及 `sqlite_master`，除指定 EDA 叶值外不允许语义变化；修改前及序列化后均运行 `integrity_check`，再校验包体和磁盘回读。
- 返回值明确区分数据库/包体回读、厂家打开、编译、设备运行。当前后端测试只验证文件回读，不能据此声称厂家打开或设备运行成功。

## 查看与核对

```powershell
py -3 hechuan-hmi "工程.hmi" --summary
py -3 hechuan-hmi "工程.hmi" --json --out "work/禾川HMI工具/报告.json"
py -3 hechuan-hmi "工程.hmi" --section "唯一分区子串"
py -3 hechuan-hmi "工程.hmi" --diff "另一份.hmi"
py -3 hechuan-hmi "工程.hmi" --serve --open
```

双击 `禾川HMI工程工具.pyw` 可选择工程。画布只读，服务只绑定 `127.0.0.1`，没有 HTTP 写入接口。控制窗口可重开画布或停止自己的服务。`--out` 同样拒绝覆盖已有文件。

独立画布按原像素显示，支持画面/语言/工程保存外观切换、底层叠加、元件属性和已确认地址标签。显示时钟采用明确标注的本机预览时刻；数值和字符串采用编辑占位，不冒充设备实时值。运行报警区域空白不代表设备没有报警。

系统图片从本机 `D:/HC_Touch_VPro/SystemPhotoRec.rcc` 或 C 盘同目录只读加载，也可通过 `HECHUAN_HMI_RCC` 指定本地资源库。不运行厂家进程。缺少系统素材或遇到未知绘制结构时保留缺失提示；复杂元件、条件显示和全部 SVG 着色仍未完整还原。加密 `AESENC` 交付版直接跳过，不写入。

## 验证

合成测试（不包含真实工程字段值）：

```powershell
py -3 -m unittest discover -s hechuan-hmi -p "test_*.py"
```
