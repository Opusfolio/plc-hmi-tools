# HMI 控件定位

从仓库根目录运行。后缀选择对应的本地格式工具，每次仅载入一种格式。输出为 UTF-8 JSON。

本轮核对的信捷 XJP 读取器以 TouchWin Pro 2.4.1.260820r 为制作依据，禾川 HMI 读取器以 HC Touch VPro 1.3.68 为制作依据。控件名称、厂家用法、动作和可写范围由各格式独立维护。参见[信捷 XJP](../xjp/README.md)和[禾川 HMI](../hechuan-hmi/README.md)。

```powershell
py -3 control-query "示例.xjp" --page 3 --text "启动"
py -3 control-query "示例.hmi" --page 3 --at 610 380
```

`--text` 按子串查已解析的保存文字。`--at X Y` 返回保存矩形包含该点的候选，右边界和下边界归下一像素。多个条件同时生效。还可用 `--name` 精确匹配已解析的名称，或用 `--type` 精确匹配控件类型。每次默认最多显示 20 个，`match_count` 是全部命中数。使用 `--limit` 和 `--offset` 翻页。

结果记录控件所属画面、编号、类型（如已识别）、文字、保存的矩形和允许修改的字段。重叠控件分别显示。公共画面需要查询它自己的画面号。几何查询基于文件保存的矩形；旋转、条件显示、运行时状态和触摸命中顺序仍须结合厂家画面核对。无可写字段的候选也可供核对。未识别的控件、动态生成的文字和未经解析的画面结构可能缺失。

- 信捷 XJP 的组合子控件保留层级编号。`actions` 显示已解析的按下和释放动作，`bindings` 显示保存的地址绑定路径，可用来区分标签和透明按钮。文字记录含保存路径和可见标志；已识别的共享文字引用返回表行或状态编号，以及唯一匹配的各状态、各语言文本。共享文字只读。
- 禾川 HMI 的独立文字字段按状态、语言编号定位。共享词库控件会列出文字写入限制。

选定字段后，用本次结果的 `source_sha256` 调用原有 `--edits ... --save-copy ... --expected-sha256 ...`。例如编辑项可写成 `{"page":3,"object_id":"0","field":"text:0","expected":"启动","value":"点动"}`。字段、编号、原值及格式约束均以本次查询为准。工程重新保存后重新查询。


## 批量定位及只读变量核对

```powershell
py -3 control-query . --projects 示例 --unique
py -3 control-query 示例.xjp --page 3 --intersects 100 60 120 40
py -3 control-query 示例.xjp --page 3 --binding PLC1/GVL/Stop --role PressStates/0/WriteVarIdRef --binding-scope --plc 示例.xdp --tags 标签.xml --variable Stop
py -3 control-query 示例.hmi --page 10 --object-id 655361 --plc 示例.scprj --variable GVL/Running
py -3 control-query 示例.xjp --batch 查询.json --unique
```

`--batch` 的 UTF-8 JSON 内容例如 `[["--page","3","--name","FB1"],["--page","3","--name","PL1"]]`。共用一次快照，按输入顺序返回。`--unique` 按分页前总数判断，任意查询未唯一匹配返回 3。`--intersects` 检查矩形正面积交集，目标页和公共层分别核实。`--binding-scope` 列显示候选在全工程的直接引用，基址相同不代表类型相同。变量表只读；`--tags` 仅支持 XDPPro HMI_Label，嵌套成员仅作为导出证据。唯一命中不证明工程配对、通讯地址或写权限。
