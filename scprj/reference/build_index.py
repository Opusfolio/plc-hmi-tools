"""Rebuild the Sysctrl Studio 2.5.0.2150 reference using its installed Chinese documents."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from urllib.parse import unquote

from lxml import html
from pypdf import PdfReader
import pypdfium2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from format_reader import iter_strings, read_string
from instructions import VERSION_NOTE, SOFTWARE
from instructions import ST_ARITHMETIC

BOOKS = {
    "基本逻辑指令": ("*基础逻辑*", "2025-06 V1.00"),
    "运动控制指令": ("*运动控制指令*", "2025-07 V1.00"),
    "通讯指令": ("*通讯指令*", "2024-03 V1.00"),
}
TYPES = "BOOL BYTE WORD DWORD LWORD USINT UINT UDINT ULINT SINT INT DINT LINT REAL LREAL TIME DATE TOD DT STRING".split()
CONVERSION_SECTIONS = {"BOOL_to_.htm": (TYPES[:1], "2.10.1"), "Bit strings_TO_.htm": (TYPES[1:5], "2.10.2"),
                       "Integers_TO_.htm": (TYPES[5:13], "2.10.3"), "REALLREAL_TO_.htm": (TYPES[13:15], "2.10.4"),
                       "Times dates_TO_.htm": (TYPES[15:19], "2.10.5"), "STRING_TO_.htm": (TYPES[19:], "2.10.6")}


def read_html(path):
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030")
    return html.fromstring(text)


def topics(folder):
    path = []
    for obj in read_html(next(folder.glob("*.hhc"))).xpath("//object[param]"):
        attrs = {p.get("name", "").lower(): p.get("value", "") for p in obj.xpath("param")}
        if "name" not in attrs:
            continue
        level = len(obj.xpath("ancestor::ul"))
        path = path[:level-1] + [attrs["name"]]
        if path[0] == "指令说明" and attrs.get("imagenumber") == "11":
            filename = unquote(attrs["local"])
            yield path, filename, read_html(folder / filename)


def norm(cell):
    return " ".join(cell.text_content().split())


def grid(table):
    cells = {}
    rows = table.xpath("./tr|./thead/tr|./tbody/tr")
    for i, tr in enumerate(rows):
        j = 0
        for cell in tr.xpath("./td|./th"):
            while (i, j) in cells:
                j += 1
            width = int(cell.get("colspan", 1))
            for y in range(int(cell.get("rowspan", 1))):
                for x in range(width):
                    cells[i+y, j+x] = norm(cell)
            j += width
    width = max((j+1 for _, j in cells), default=0)
    return [[cells.get((i, j), "") for j in range(width)] for i in range(len(rows))]


def flat_outline(reader, nodes):
    for node in nodes:
        if isinstance(node, list):
            yield from flat_outline(reader, node)
        else:
            yield " ".join(node.title.split()), reader.get_destination_page_number(node) + 1


def pdf_index(base, sources):
    index = {}
    for category, (pattern, edition) in BOOKS.items():
        file = next(base.glob(pattern + ".pdf"))
        reader = PdfReader(file)
        pdf = pypdfium2.PdfDocument(file)
        sources[category] = dict(name=file.name, version=edition, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
        chapters = {}
        for title, page in flat_outline(reader, reader.outline):
            m = re.match(r"(\d+(?:\.\d+)+) (.*)", title)
            if not m or page >= (304 if category == "运动控制指令" else 135 if category == "通讯指令" else 125):
                continue
            section, label = m.groups()
            if section in chapters:
                continue
            text = pdf[page-1].get_textpage().get_text_bounded().replace("\r", "")
            # A page can start with the end of the preceding instruction.
            header = re.search(rf"(?m)^\s*{re.escape(section)}\s+(?=\S)", text)
            passage = text[header.end():] if header else ""
            models = re.search(r"适用机[种型][：:]\s*([^\n]+)", passage[:750])
            chapters[section] = dict(section=section, page=page, label=label,
                                     model_note=models.group(1).strip() if models else "")
        index[category] = chapters
        pdf.close()
    return index


def libraries(root):
    symbols = {}
    restrictions = defaultdict(set)
    interfaces = {}
    for group in ("PR1", "PR2"):
        files = sorted((root/group/"libst").glob("*.libst"))
        if not files:
            raise ValueError(f"缺少 1.2.4.0 {group} 系统库")
        symbols[group] = set()
        for file in files:
            raw = file.read_bytes()
            strings = list(iter_strings(raw))
            symbols[group].update(s.text.casefold() for s in strings if s.text.isidentifier())
            for pos, item in enumerate(strings[:-2]):
                if not item.text.isidentifier() or item.text.startswith("_"):
                    continue
                j = pos
                if strings[j].end == strings[j+1].offset:
                    j += 1  # Named record followed by its description.
                head = raw[strings[j].end:strings[j+1].offset]
                if len(head)!=18 or head[12]!=0x1f or head[-1]!=5:
                    continue
                params = []
                for k in range(j+1,len(strings)-2):
                    field = strings[k]
                    if k>j+1 and raw[field.offset-1] in (1,3,4) and field.text.isidentifier() and field.end!=strings[k+1].offset:
                        break
                    if not field.text.isidentifier() or raw[field.offset-1]!=5:
                        continue
                    tail = k + (field.end==strings[k+1].offset)
                    meta = raw[strings[tail].end:strings[tail+1].offset]
                    if len(meta)<5:
                        continue
                    direction = int.from_bytes(meta[:4],"little")
                    if direction not in (1,2,3):
                        break
                    code = meta[4]
                    atomic = {1:"BOOL",2:"SINT",3:"INT",4:"DINT",5:"LINT",6:"USINT",7:"UINT",
                              8:"UDINT",9:"ULINT",10:"REAL",11:"LREAL",12:"TIME"}
                    dtype = atomic.get(code)
                    if code==0x5b:
                        dtype = strings[tail+1].text.strip(".")
                    if field.text not in ("EN","ENO"):
                        params.append(dict(name=field.text,role={1:"输入",2:"输出",3:"输入输出"}[direction],
                                           type=dtype,comment=strings[tail].text if k!=tail else ""))
                    # The last port can be immediately followed by the next FB header.
                    if meta[-1] not in (3,5) or (meta[-1]==3 and len(meta)>=12):
                        break
                if params:
                    interfaces.setdefault(item.text.casefold(),params)
        for file in (root/group/"libst").glob("*.restrict"):
            raw = file.read_bytes()
            if raw[:8] != bytes.fromhex("f5d6340101000000"):
                raise ValueError(f"未知限制表版本 {file.name}")
            cursor = 12
            # PR2 MotionControl appends model groups after its declared count.
            # Walk complete, count-delimited groups through the end of the file.
            groups_read = 0
            while cursor < len(raw):
                series = read_string(raw, cursor)
                if not series:
                    raise ValueError(f"未识别的限制表机型记录 {file.name}")
                count = struct.unpack_from("<I", raw, series.end)[0]
                cursor = series.end + 4
                for _ in range(count):
                    entry = read_string(raw, cursor)
                    restrictions[entry.text.casefold()].update(v for v in re.split(r"[,;]", series.text) if v)
                    cursor = entry.end
                groups_read += 1
            if cursor != len(raw) or groups_read < struct.unpack_from("<I",raw,8)[0]:
                raise ValueError(f"未识别限制表尾部 {file.name}")
    return symbols, restrictions, interfaces


def ident(text):
    return re.sub(r"[\s\-\u00ad]", "", text)


def pins(tables):
    result = []
    type_map = {}
    for rows in tables:
        if len(rows) >= 3 and all(t in rows[1] for t in ("BOOL", "INT", "REAL")):
            for r in rows[2:]:
                type_map[ident(r[0]).casefold()] = [t for t, mark in zip(rows[1], r) if t and "○" in mark]
    for rows in tables:
        h = rows[0]
        generic = h[0] == "引脚" and "输入/输出" in h
        if not generic and not ("数据类型" in h and ("输出范围" in h or "设定范围" in h or h[0] in ("输入变量","输出变量"))):
            continue
        for row in rows[1:]:
            if not row[0] or not row[1]:
                continue
            name = ident(row[0])
            if generic:
                types = type_map.get(name.casefold(), [])
                if not types and name in ("In1","In2","In2至InN"):
                    for group in ("in1至inn","in1、in2","in2至inn"):
                        if group in type_map:
                            types=type_map[group]
                            break
                if not types and name=="ParameterIndex":
                    types=type_map.get("index",[])
                if not types and name == "Q":
                    types = type_map.get("out", [])
                result.append(dict(name=name, role=row[2], types=types, meaning=row[1], behavior=row[3], range=row[4]))
            else:
                direction = "输出" if "输出范围" in h or h[0]=="输出变量" else "输入"
                result.append(dict(name=name, role=direction, types=[row[h.index("数据类型")]], meaning=row[1],
                                   range=row[3], behavior=row[-1], **({"default":row[-2]} if "缺省值" in h else {})))
    return result


def supported_models(name, category, section, pdf_note, symbols, restrictions):
    groups = [g for g, names in symbols.items() if name.casefold() in names]
    denied = sorted(x for x in restrictions.get(name.casefold(), ()) if x.startswith(("M100", "M5")))
    status = {}
    for family, group in (("M100", "PR2"), ("M500", "PR1"), ("M500S", "PR2")):
        if "不包括M500S" in pdf_note:
            state = "手册列为适用" if family == "M500" else "手册未列为适用"
        elif pdf_note and re.search(r"M[1-5]\d\d", pdf_note):
            state = "手册列为适用" if re.search(family+r"(?![\dS])",pdf_note) else "手册未列为适用"
        elif name == "JMP":
            state = "基础逻辑手册支持程序流跳转"
        elif group not in groups:
            state = "当前系列系统库未检出该名称"
        else:
            state = "系列系统库含该符号；具体子型号及硬件条件见规格和限制表"
        status[family] = state
    return dict(target_series=["M100", "M500", "M500S"], library_groups=groups, restricted=denied,
                by_series=status, manual=pdf_note or "本条未给出独立机型清单，结合系列功能规格及系统库限制核对。",
                specification={"运动控制指令":"运动控制指令手册 §3.3；轴种类和功能逐机型核对",
                               "通讯指令":"通讯指令手册 §4.9；端口、通道、总线类型逐机型核对",
                               "基本逻辑指令":"基础逻辑指令手册 §1.1、§2；扩展卡、轴和模块类指令另需对应硬件"}[category])


def ch_section(name, category, chapters, file):
    override = {"R_TRIG":"2.1.1", "F_TRIG":"2.1.2", "GetBitofWord":"2.14.1", "LRC":"2.13.2", "PID":"2.12.4",
                "UpdateInput":"2.12.1", "UpdateOutput":"2.12.2", "MC_SetAxisParm":"4.32",
                "MC_EnableSoftLimit":"4.31", "MC_AxesGroupPause":"7.5", "MC_AxesGroupResume":"7.6",
                "MC_AxesGroupReadActualPos":"7.15", "M":"8.2.12", "MC_GearOut":"5.3"}
    if file in CONVERSION_SECTIONS:
        return chapters[CONVERSION_SECTIONS[file][1]]
    if name in override:
        return chapters[override[name]]
    for ch in chapters.values():
        title = re.sub(r"_\s+", "_", ch["label"])
        if not re.match(r"[A-Za-z]", title):
            continue
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", title, re.I) and not re.search("示例|范例",title):
            return ch
    return {}


def purpose(paras, label):
    for p in paras[:5]:
        if "所属库" in p:
            first = p.split("所属库")[0].strip()
            if first:
                return first
    return label


def example(name, kind, pinlist, st_form):
    if kind == "FB":
        chosen = [p for p in pinlist if p["role"] == "输入" and
                  ("default" not in p or p["default"] in ("不可缺省", "无") or p["name"].lower() in ("execute","enable","in","clk","run"))]
        if not chosen:
            chosen = [p for p in pinlist if "输入" in p["role"]][:2]
        outputs = [p for p in pinlist if p["role"] == "输出"][:1]
        return dict(language="LAD", instance=f"fbDemo : {name}",
                    connect=[f"{p['name']} ← v{p['name']}" for p in chosen] +
                            [f"{p['name']} → v{p['name']}" for p in outputs],
                    note="在网络插入此类型的功能块并指定实例。v 前缀为示例变量，按引脚类型、范围和设备配置声明；未接输入取表列缺省值。")
    simple = {"JMP":"IF skip THEN GOTO done; END_IF;\nvalue := 0;\ndone: result := value;", "MOVE":"result := value;",
              "GetBitofWord":"result := GetBitofWord(StartDevice, Offset);",
              "CRC16":"result := CRC16(Data, Length, OutOrder);", "LRC":"result := LRC(Data, Length);",
              "ADD":"result := a + b;", "MUL":"result := a * b;", "GT":"result := a > b;",
              "GE":"result := a >= b;", "LT":"result := a < b;", "LE":"result := a <= b;",
              "EQ":"result := a = b;", "NE":"result := a <> b;", "AND":"result := a AND b;",
              "OR":"result := a OR b;", "XOR":"result := a XOR b;", "MAX":"result := MAX(a, b);",
              "MIN":"result := MIN(a, b);"}
    if name in simple:
        return dict(language="ST", code=simple[name], note="操作数按下方引脚类型选择同一适用重载。")
    if st_form and "参数" not in st_form and "…" not in st_form and "..." not in st_form:
        return dict(language="ST", code=st_form.replace("；",";").strip(),note="以上为变量形式，变量按引脚表声明。")
    return dict(language="LAD", block=name, connect=[f"{p['name']} {'→' if p['role']=='输出' else '←'} v{i+1}"
                for i,p in enumerate(pinlist)],note="按列出的引脚绑定同类型变量。")


def conditions(name, category, kind, pinlist):
    if name in ("R_TRIG", "F_TRIG"):
        return "每任务周期调用同一实例，检测 Clk " + ("上升沿" if name == "R_TRIG" else "下降沿") + "时 Q 输出一个周期。"
    if name == "JMP":
        return "LAD 使能成立时跳转到标签；ST 执行到 GOTO 时跳转。"
    if kind == "FUN":
        return "程序流执行到调用或表达式时求值，LAD 中受网络使能条件约束。"
    control = [p for p in pinlist if p["name"].lower() in ("execute","enable","run","clk","in","cu","cd","set","reset","s1","r1")]
    return "；".join(p["name"]+"："+(p["behavior"] or p["meaning"]) for p in control) or "按任务周期调用实例；按引脚表中的输入组合判断输出。"


def overrides(name, pinlist, description):
    if name in ("Exchange", "MoveBit", "MoveDigit", "TransBit", "SetBitofWord"):
        for pin in pinlist:
            if name == "Exchange" or pin["name"] == "InOut":
                pin["binding"] = "使用可写变量；该参数所指的存储位置会被指令修改。"
            elif name == "SetBitofWord" and pin["name"] == "StartDevice":
                pin["binding"] = "指向可写字区，按 Offset 定位目标位。"
    if name == "EXPT":
        for pin in pinlist:
            if pin["name"]=="Pwr":
                pin["types"]=["ANY_NUM（系统库 Standard 的 Pwr 类型码 0x14）"]
    if name == "JMP":
        pinlist.append(dict(name="Label",role="输入",types=["同一程序块的标签名"],meaning="跳转目标",
                            range="已有标签",behavior="执行时转入目标标签。"))
    if name == "R_TRIG":
        description = "Clk 从 FALSE 变为 TRUE 时 Q 置位一个任务周期。"
    if name == "MC_SetCamTappet":
        description = "配置电子凸轮表中指定挺杆点的位置和正反向通过模式。"
        for p in pinlist:
            if p["name"] in ("MasterPos","PositiveCross","NegativeCross"):
                p.update(role="输入", default="不可缺省" if p["name"]=="MasterPos" else "TappetDisable",
                         behavior={"MasterPos":"设置挺杆点所在的主轴相位。","PositiveCross":"设置正向通过该点的模式。",
                                   "NegativeCross":"设置反向通过该点的模式。"}[p["name"]])
                p["types"] = ["LREAL" if p["name"]=="MasterPos" else "TappetCrossMode"]
        pinlist.sort(key=lambda p:p["role"]=="输出")
    if name == "MC_GetMCodeStatus":
        description = "读取指定轴组中 M 代码的激活状态及数值。"
        for p in pinlist:
            if p["name"]=="Execute":
                p.update(name="Enable",behavior="TRUE 时读取 M 代码状态。")
            elif p["name"]=="Done":
                p.update(name="Valid",meaning="数据有效",behavior="读取有效时为 TRUE。")
        pinlist.extend([dict(name="Status",role="输出",types=["BOOL"],meaning="M 代码状态",behavior="指定 M 代码的当前状态。",range="FALSE / TRUE"),
                        dict(name="Value",role="输出",types=["LREAL"],meaning="M 代码值",behavior="指定 M 代码对应的数值。",range="见运动手册 §8.7")])
    return description


def align_ports(name, pinlist, interfaces):
    """Reconcile the helper's misspelled labels with the actual public library interface."""
    known = interfaces.get(name.casefold(), [])
    by_name = {p["name"].casefold():p for p in known}
    corrections={"excecute":"execute","excute":"execute","comebinemode":"combinemode","vaild":"valid"}
    updated=[]
    for pin in pinlist:
        key=pin["name"].casefold()
        actual=by_name.get(key) or by_name.get(corrections.get(key))
        if actual:
            dtype=actual["type"]
            if dtype and (not pin["types"] or dtype.startswith("Standard.") or name=="MC_CoorMotion"):
                pin["types"]=[dtype.removeprefix("Standard.")]
            if pin["name"]!=actual["name"] and pin["name"].casefold()!=actual["name"].casefold():
                pin["manual_label"]=pin["name"]
            pin["name"]=actual["name"]
        if not any(x["name"]==pin["name"] for x in updated):
            updated.append(pin)
    return updated


def build(installation, extracted):
    help_dir = installation/"2052/help"
    source = help_dir/"help.chm"
    sources = {"help":dict(name="Sysctrl Studio 中文帮助", version=SOFTWARE, sha256=hashlib.sha256(source.read_bytes()).hexdigest()),
               "system":dict(name="device.sys/ddf/syslib/1.2.4.0",version="PR1（M500）、PR2（M100 / M500S）")}
    books = pdf_index(help_dir/"M系列手册/指令手册", sources)
    symbols, limits, interfaces = libraries(installation/"device.sys/ddf/syslib/1.2.4.0")
    entries = {}
    for path, file, page in topics(extracted):
        category, title = path[1], path[-1]
        tables = [t for table in page.xpath("//table[not(ancestor::table)]") if (t:=grid(table))]
        paras = [norm(p) for p in page.xpath("//p[not(ancestor::table)]") if norm(p)]
        if "G代码功能详细介绍" in path:
            for name in re.findall(r"G\d+|^M",title.split("（")[0]):
                ch = ch_section(name,category,books[category],file)
                demo = next((re.search(r"N\d+\s+(?:"+name+r"(?=\s|$)|M\d+).*",p) for p in paras if re.search(r"N\d+\s+"+name+r"(?:\s|$|\d)",p)), None)
                operands = [dict(name=r[0].split("后")[0],type=r[1],range=r[2],default=r[3],meaning=r[-1]) for t in tables if t[0][:2]==["输入变量","数据类型"] for r in t[1:]]
                plane = {"G17":"XY", "G18":"XZ", "G19":"YZ"}.get(name)
                entries[name] = dict(name=name,kind="CNC",software=SOFTWARE,category=category,
                    function=f"指定 {plane} 为圆弧插补平面。" if plane else title,pins=operands or [dict(name="N",type="UINT",range="0~65535",meaning="CNC 行号")],
                    execution="CNC 程序由 MC_CoorMotion 执行，运行至本行时解释该代码。",
                    models={"manual":"M500 系列，见运动控制指令手册 §3.3、§8.1、§8.6。"},
                    example={"language":"CNC","code":demo.group() if demo else f"N0 {name}"},
                    source_ids=["运动控制指令","help"], pdf_section=ch.get("section"), pdf_page=ch.get("page"),help_topic=path,help_file=file)
            continue
        first = next((t for t in tables if t[0][0] in ("指令","指令名称") and any("FB" in s for s in t[0])),None)
        if not first:
            continue
        st_col = next((i for i,c in enumerate(first[0]) if "ST" in c), None)
        names = re.split(r"[/／]", re.split("[（(]",title,1)[0].replace(" ",""))
        names = {"SHLSHR.htm":["SHL","SHR"],"ROLROR.htm":["ROL","ROR"],"MC_AxesGroupReadActualPosition.htm":["MC_AxesGroupReadActualPos"]}.get(file,names)
        conversion = file in CONVERSION_SECTIONS
        if conversion:
            inputs = CONVERSION_SECTIONS[file][0]
            names = [f"{i}_TO_{o}" for i in inputs for o in TYPES if f"{i}_TO_{o}".casefold() in symbols["PR1"] & symbols["PR2"]]
        for j,name in enumerate(names):
            if not name.isidentifier():
                raise ValueError(f"未识别主题 {title} / {name}")
            if not conversion and name in entries:
                raise ValueError(f"同名主题 {name}")
            ch = ch_section(name,category,books[category],file)
            form_row = first[min(1 if conversion else j+1,len(first)-1)]
            has_fb=any("FB" in r for r in first[1:])
            kind = "FB" if (has_fb or category in ("运动控制指令","通讯指令")) else "FUN"
            label = re.split("[（(]",title,1)[-1].rstrip("）) ")
            if len(names)>1 and not conversion:
                label=form_row[1]
            p = pins(tables)
            desc = overrides(name,p,purpose(paras,label))
            p=align_ports(name,p,interfaces) if kind=="FB" else p
            if conversion:
                left,right = name.split("_TO_")
                p = [dict(name="In",role="输入",types=[left],meaning="源值",behavior="转换前的值",range=left),
                     dict(name="Out",role="输出",types=[right],meaning="目标值",behavior="转换后的值",range=right)]
                desc = f"将 {left} 转换为 {right}。"
                if left in TYPES[13:15] and right in TYPES[1:13]:
                    desc += "按厂家帮助先四舍五入，再转换为目标整数或位串。"
                elif left in TYPES[1:15] and right == "BOOL":
                    desc += "输入为零时返回 FALSE，其余值返回 TRUE。"
                demo = dict(language="ST",code=f"result := {name}(value);",declarations=f"value : {left}; result : {right};")
            else:
                demo = example(name,kind,p,form_row[st_col] if st_col is not None else "")
            note = ch.get("model_note","") or next((a for a in paras if "适用机种" in a),"")
            row = dict(name=name,software=SOFTWARE,kind=kind,category=category,function=desc,meaning=label,
                       pins=p,execution=conditions(name,category,kind,p),models=supported_models(name,category,ch,note,symbols,limits),
                       example=demo,source_ids=["help","system"],help_topic=path,help_file=file)
            if ch:
                row.update(pdf_section=ch["section"],pdf_page=ch["page"])
                row["source_ids"].insert(0,category)
            if conversion:
                values=[{"in":r[2], "out":r[3]} for table in tables for r in table[2:]
                        if len(r)==4 and r[0].strip().upper()==left and r[1].strip().upper()==right]
                if values:
                    row["manual_values"]=values[:3]
            for sign, mnemonic in ST_ARITHMETIC.items():
                if name == mnemonic:
                    row["st_operator"] = dict(symbol=sign, usage=f"lhs {sign} rhs", arity=2,
                        help_topic="编程 / 结构化文本（Structured Text）语言使用方法 / ST语言介绍 / 表达式 / 操作符号",
                        help_file="操作符号.htm")
            if file=="MC_AxesGroupReadActualPosition.htm":
                row["aliases"]=["MC_AxesGroupReadActualPosition"]
            entries[name]=row
    # Historical spelling in Communications V1.00 §2.11. 2.5.0 documents the new type separately.
    old = dict(entries["Serial_UserDefine"])
    old.update(name="Mds_UserDefine", source_ids=["通讯指令","system"], pdf_section="2.11",pdf_page=83,
               help_topic=[],help_file=None,models=supported_models("Mds_UserDefine","通讯指令",{},"旧版通讯手册中的名称；须按工程系统库确认。",symbols,limits))
    old["example"]=dict(old["example"],instance="fbDemo : Mds_UserDefine")
    entries[old["name"]]=old
    capabilities = {
        "FB":{"tool_read":"LAD 节点显示实例、引脚、操作数和连接；--block 配合 --network 和 --pin-fields 可查本工程具体引脚。","tool_write":"ST 可整块替换。已解析的 LAD 功能块可在 --pin-fields 标为 writable 的引脚上定点改绑标量，需同时校验原工程与 LAD 块 SHA256、网络、节点、实例、方向、引脚和原值。连线及复杂拓扑保持只读。"},
        "FUN":{"tool_read":"LAD 有调用记录时可定位；ST 直接调用、二元算术、逻辑、比较及 GOTO 均按语法定位。","tool_write":"ST 支持整块替换；LAD 函数调用未开放写入。"},
        "CNC":{"tool_read":"按索引查厂家 CNC 语法，工具另有工程 CNC 配置视图。","tool_write":"CNC 程序未开放写入。"}}
    return dict(software=SOFTWARE,basis=VERSION_NOTE,sources=sources,capabilities=capabilities,
                instructions=sorted(entries.values(),key=lambda a:a["name"].casefold()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=VERSION_NOTE+"，重建本工具的离线指令索引")
    parser.add_argument("--studio",type=Path,default=Path("C:/Program Files (x86)/Sysctrl Studio"))
    parser.add_argument("--sevenzip",default="C:/Program Files/7-Zip/7z.exe")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        subprocess.run([args.sevenzip,"x","-y","-o"+scratch,str(args.studio/"2052/help/help.chm"),"*.htm","*.hhc"],
                       check=True,stdout=subprocess.DEVNULL)
        result=build(args.studio, Path(scratch))
    target=Path(__file__).with_name("instructions.json")
    target.write_text(json.dumps(result,ensure_ascii=False,indent=1)+"\n",encoding="utf-8")
