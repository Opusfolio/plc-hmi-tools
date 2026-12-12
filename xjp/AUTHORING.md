# 画面制作与新建工程

## 在现有工程中追加对象或页面

`xjp_writer.compose_copy(source, out, manifest, expected_sha256)` 与 `py -3 xjp 源.xjp --compose 清单.json --save-copy 新.xjp --expected-sha256 SHA` 使用相同后端。先 `--fields` 读取本次 SHA256；按 `--find-control --page 3 --references` 核对候选、动作、文本引用、同位邻居和变量。若要核对原生颜色或页面属性，另用 `--section PageScreens/3`。不接受把查看报告当作模板。所有对象来源都是原件，清单不会改变原件或先前副本。

[合成示例](compose.example.json)展示新页、无模板控件及网格。`pages` 和 `controls` 至少一项非空。示例中模板页号、`expected`、目标编号需按实际工程替换。新页由已有的简单完整用户页提供画布、尺寸、背景、原点及页面权限；`mode: blank` 清空对象，`copy` 逐项经同一白名单重建，保留原切页目的地，原对象间叠放按源页保留。两者均拒绝键盘、系统页、公共层、`UsedCtrls` 及不能独立迁移的页面。显式 `page` 为 1～19999 的空闲整数；省略时从 1 起避开源页、已登记变量页和整份清单显式页号，结果见 `new_pages`。`name` 新页名必须唯一，`expected` 是含编号的来源 `WinName`。控件目标用 `page` 整数或 `new_page` 新页名称二选一。

每个控件有 `bounds: [x,y,width,height]`（画布逻辑整数，非存储原点）。可用 `name` 指定合法唯一的 ASCII 名，缺省用厂家前缀及空闲后缀。层序追加到末尾，内部 `CtrlIdx` 使用目标页号高 16 位和本页新低位。多项或网格按清单顺序追加；`grid` 的 `rows/columns/dx/dy` 均必填，步长为坐标差而非间距。合计最多 1000 项、100 张新页。默认禁止矩形相交；明确 `allow_overlap:true` 后列出 `overlaps`，如 `99:0` 为公共层第 99 页对象 0。实际触摸顺序和显隐未模拟。默认不允许直接往公共层写入。

三种来源只能选一种：

- `create`：仅 V3 / FmtVer 20401，资源独立。矩形默认白底黑线、线宽 1、默认不画边框；文字必须给 `text`；功能键须给 `text` 和同批新建的 `target_page`，仅按下按编号切页，并在同批新目标页同步 `UsedCtrls`。无动作脚本、密码、标签或文件资源。
- `template`：同工程 `page/object_id/type/expected`，后者是原 `CtrlName`。仅页顶层，原对象的完整原生属性与白名单一致才可用；标识重分配，页内变量归属同步。无变量可跨页；存在变量则仅同页已登记 VID，查 `WinVarsDic` 的直接列表和帧列表，并核对标签、设备、站号、地址、数据类型、长度及字节顺序。显式 `allow_writes` 必须等于实际写入标签集合，不接受仅凭文字推定可写地址。写标签授权不能取代设备安全审查。
- `by_label`：同页根据 `label`、`role`（`read/write/status`）、`type`、`expected` 选择唯一原控件。复用全部操作和权限，不是在不同变量之间移植裸地址。`style_from` 仅限功能键，把指定同类型源的 `Keys` 和 `Csses` 样式应用于新键，不取其动作。按下与释放沿用行为模板的 SetCoil（仅已核实的 Opt 0/1/2，权限范围 0）或普通直接切页；不创建新的通信帧、VID、外部标签或反馈写入。无匹配、标签错位、偏移、未授权写、未知动作或资源均拒写。

```json
{"controls":[
  {"page":3,"bounds":[20,100,160,40],"by_label":{"role":"write","label":"PLC1/Axis/Stop","type":"FunctionKeyControl","expected":"FB9"},"style_from":{"page":1,"object_id":"4","type":"FunctionKeyControl","expected":"FB4"},"allow_writes":["PLC1/Axis/Stop"],"set":{"texts":{"expected":["停止","停止"],"value":["停止本轴","停止本轴"]}}},
  {"page":3,"bounds":[200,100,100,40],"by_label":{"role":"status","label":"PLC1/Axis/Stopped","type":"PilotLampCommonControl","expected":"LCC5"}},
  {"page":3,"bounds":[20,180,160,40],"template":{"page":1,"object_id":"8","expected":"FB8","type":"FunctionKeyControl"},"set":{"target_page:PressStates:0":{"expected":1,"value":2}}}
]}
```

`set` 中每项都要求严格同类型 `expected` 原值与 `value`。`texts` 以原 `Txt.DefaultText` 全状态数组比对，写入新对象独立文字并同步 `ManualTxts`，不修改共享语言表。原对象涉及 `StrStatusDT` 或 `StrLabelDT` 时必须明确传入 `set.texts`，即便独立文字与原显示值相同；不会自动复制语言表或追加 `UsedCtrls`，输出 `detached_library` 表示新对象不再继承各语言文本。其他位置的共享文字、共享资源、引用计数非零或依赖文件的图形均拒绝。仅支持内嵌非共享自绘资源。`font_size:i`、`font_name:i`、`font_color:i`、`text_align:i` 修改第 i 个状态（0 起），显式样式统一新对象该状态的多语言样式。字号 1～256，字体限微软雅黑、宋体、Arial、Arial Unicode MS，对齐按原有九宫格。矩形 `fill_color`、`border_color`、`border_width`（1～8）分别对应 BackColor、Line.Color、Line.Weight。颜色旧值为原生 COLORREF 整数，新值为 `#RRGGBB`。`target_page:PressStates:0` 或 `target_page:ReleaseStates:0` 只能替换已存在的直接动作目标。

切页反向登记的限制：目标页的 `UsedCtrls` 按来源画面记录对象名，不总是与正向动作一致。只允许未登记来源模板；对既有目标页还要求无该来源页登记，原目标页、新目标页都不改写，返回 `actions[].reverse_warning`。这只能验证正向 `WinNo` 和未改页内容，不能证明厂家编辑器会重建登记。对同批新建目标页仅按 V3/20401 结构同步反向表，返回 `reverse_registered`。已登记模板、无模板直接指向旧页或来源不明均拒绝。

本版 28 种可产生追加记录，其中 **16 种仅能复用已核实的原厂空配置布局**，必须显式 `layout_only:true`，按不含标识和位置的属性指纹比对，不能修改 `set` 或假定已有采样、设备、文件、数据通道。相关控件不能作为已配置功能交付。`--guide 名称` 可查“自动制作”；3 种可无模板创建、另 9 种需模板，35 种不放行。任何副本都须复查返回的 `changed`、`references` 和 `actions` 以及共享层和未改对象。厂家属性模型回读不等于整工程打开、编译或设备运行。

## 新建工程的受限原生写入

本工具及说明的制作依据为 **TouchWin Pro 2.4.1.260820r**。使用的厂家空白模板、目标屏型和保存格式版本仍按本次工程读取。

`xjp_author.create_new_project` 用于从厂家空白模板创建新工程，与 `xjp_writer.save_copy` 的已有工程编辑白名单分开。它不覆盖原件或已有副本，不执行画面动作，不访问设备。

输入包括：本次厂家空白模板及 SHA256、已核对的原生画面和上下文记录、厂家 PLC XML 地址转换函数产生的标签映射、明确允许写入的变量集合。真实文件与转换结果放在本地任务工作目录，不作为提交说明模型输入。

当前新建范围为固定分辨率的文字、矩形、功能按键、双态灯、数值输入/显示和多态文字。功能按键只接收直接切屏，以及已核对的置位、复位、取反线圈动作。每个外部变量引用的设备、站号、寄存器类型、地址、宽度、格式和高低字节标记，必须逐项匹配导出标签转换结果。未列入写入集合的反馈不可写；未知动作、旋转/镜像、超出画面、重复元件名及不存在的跳转目标均拒绝。

保留厂家模板中的键盘、系统页和资源原始分区；只将明确提供的上下文、全局页面设置和新画面写入全新 ZIP。输出执行逐成员字节回读、CRC检查，并交给独立 XJP reader 解析。该流程不证明厂家软件能够打开或编译，也不证明设备通讯和动作已验证，报告须分别列明。
