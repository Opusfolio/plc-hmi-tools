"""Addressable XDP settings and byte-preserving XML edits for project copies."""
from __future__ import annotations

import ipaddress
import json
import base64
import math
import re
import struct
from collections import Counter, defaultdict
from dataclasses import dataclass
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class Field:
    path: str
    value: str
    kind: str = "text"
    label: str = ""


class Document:
    def __init__(self, raw):
        self.root = ET.fromstring(raw)
        self.paths = {}
        self.elements = {}

        def visit(elem, path):
            self.paths[elem] = path
            self.elements[path] = elem
            counts = Counter()
            for child in elem:
                counts[child.tag] += 1
                visit(child, f"{path}/{child.tag}[{counts[child.tag]}]")
        visit(self.root, ".")
        self.fields = {}
        self.links = {}

    def field(self, elem, kind="text", suffix="", value=None, links=(), label=""):
        if elem is None or len(elem) or elem.attrib:
            return
        path = self.paths[elem] + suffix
        self.fields[path] = Field(path, (elem.text or "") if value is None else value, kind, label)
        self.links[path] = links


def _read_decl(source, name):
    # Only match a complete, single-line, scalar variable declaration.
    pattern = (r"(?m)^(?P<prefix>[ \t]*" + re.escape(name) +
               r"(?:[ \t]+AT[ \t]+&[\w.]+)?[ \t]*:[ \t]*(?P<type>\w+)[ \t]*"
               r":=[ \t]*)(?P<value>[^;\s]+)(?P<end>[ \t]*;[ \t]*)(?=\n|$)")
    matches = list(re.finditer(pattern, source))
    return matches[0] if len(matches) == 1 else None


def _global_fields(doc):
    for table in doc.root.findall("GlobalVarTableList/GVT"):
        if table.findtext("GVTClassify") == "GTV_SYS":
            continue
        declarations = table.find("TextOfTextEditor")
        source = "" if declarations is None else declarations.text or ""
        for base in table.findall("GlobalVars/VarDataInfo/BaseInfo"):
            name = base.findtext("VarName")
            atom = base.find("VarValue")
            if not name or atom is None or base.findtext("IsSysVar") != "false":
                continue
            try:
                obj = json.loads(atom.text or "")
            except ValueError:
                continue
            if not isinstance(obj, dict) or obj.get("DataName") != name or not isinstance(obj.get("DataIniValue"), str):
                continue
            old = obj["DataIniValue"]
            typ = base.findtext("VarType")
            kind = {"BOOL":"bool_init", "BIT":"bool_init", "REAL":"real", "LREAL":"real"}.get(typ)
            if typ in INTEGER_RANGES:
                kind = typ
            if not kind or not old.strip():
                continue
            m = _read_decl(source, name)
            if not m or m["type"] != typ:
                continue
            expected = {"ON": "TRUE", "OFF": "FALSE"}.get(old.upper(), old)
            if m["value"].upper() != expected.upper():
                continue
            doc.field(atom, kind, "/@DataIniValue", m["value"],
                      ("global", doc.paths[declarations], name, old))


def _type_region(source, name):
    pattern = r"(?ms)^[ \t]*TYPE[ \t]+" + re.escape(name) + r"[ \t]*:.*?^[ \t]*END_TYPE\b"
    all_matches = list(re.finditer(pattern, source))
    return all_matches[0] if len(all_matches) == 1 else None


def _member_comment(source, type_name, member_name, old):
    region = _type_region(source, type_name)
    if not region:
        return None
    pattern = (r"(?m)^[ \t]*//(?P<old>" + re.escape(old) + r")\n[ \t]*" +
               re.escape(member_name) + r"[ \t]*:")
    matches = list(re.finditer(pattern, region.group()))
    if len(matches) == 1:
        a,b = matches[0].span("old")
        return a + region.start(), b + region.start()
    return None


def _type_fields(doc):
    for table in doc.root.findall("UserTypeTableList/UserStructTypeTable"):
        decl = table.find("TextOfTextEditor")
        if decl is None:
            continue
        for typ in table.findall("UserStructTypeList/UserStructTypeInfo/TypeInfo"):
            typename = typ.findtext("TypeName")
            if not typename:
                continue
            for obj in typ.findall("Members/MemberInfoStruct"):
                name, comment = obj.findtext("MemberName"), obj.find("MemberComment")
                if not name or comment is None or "\n" in (comment.text or ""):
                    continue
                old = comment.text or ""
                mirrors = [m.find("Comment") for m in typ.findall("TypeAttributes/CommentInfos/CommentInfo")
                           if m.findtext("CompleteName") == f"{typename}.{name}"]
                if len(mirrors) != 1 or mirrors[0] is None or (mirrors[0].text or "") != old:
                    continue
                if _member_comment(decl.text or "", typename, name, old):
                    doc.field(comment, "line", links=("type", doc.paths[decl], typename, name, doc.paths[mirrors[0]]))


INTEGER_RANGES = {
    "SINT": (-128, 127), "USINT": (0, 255), "INT": (-32768, 32767), "UINT": (0,65535),
    "DINT": (-2147483648,2147483647), "UDINT": (0,4294967295),
    "LINT": (-(1 << 63),(1 << 63)-1), "ULINT": (0,(1 << 64)-1),
}
IO_MIRRORS = {"InputFilter": "IOFilterTime"}
# Axis records use a local SFD register table per axis. Do not infer a type
# from byte length alone, as doubles, integers and enums share the same data tag.
# Types and enum indices were checked against XDPPro 3.8.1a's
# plugins/axiscfg/AxisCfgFile/AxisCfgFile_V2.xml. Its nonzero defaults for
# SFD8004, SFD8080 and SFD8096 independently verify byte order in the ST sample.
AXIS_REGS = {
    8004: ("<I", "每圈脉冲数"), 8008: ("<d", "每圈移动量"),
    8014: ("<I", "减速机工件侧系数"), 8016: ("<I", "减速机电机侧系数"),
    8024: ("<d", "旋转计数上限"), 8028: ("<d", "旋转计数下限"),
    8032: ("<d", "背隙补偿值"), 8048: ("<d", "硬限位最大减速度"),
    8052: ("<d", "硬限位最大减速距离"), 8064: ("<d", "软限位正向值"),
    8068: ("<d", "软限位负向值"), 8072: ("<d", "软限位最大减速度"),
    8076: ("<d", "软限位最大减速距离"), 8080: ("<d", "最高速度"),
    8084: ("<d", "最高加速度"), 8088: ("<d", "最高减速度"),
    8092: ("<d", "最高加加速度"), 8096: ("<H", "默认速度百分比"),
    8097: ("<H", "默认加速度百分比"), 8098: ("<H", "默认减速度百分比"),
    8099: ("<H", "默认加加速度百分比"), 8108: ("<d", "启动速度"),
    8120: ("<d", "位置偏差报警值"), 8124: ("<d", "定位完成宽度"),
    8128: ("<d", "零点检测宽度"), 8132: ("<d", "运动检测速度值"),
    8168: ("<d", "机械回零高速"), 8172: ("<d", "机械回零爬行速度"),
    8176: ("<d", "机械回零加速度"), 8180: ("<d", "机械回零减速度"),
    8184: ("<d", "机械回零加加速度"), 8188: ("<d", "机械回零零点位置"),
    8206: ("<d", "闭环编码器当量"), 8210: ("<d", "闭环比例增益"),
    8214: ("<d", "闭环积分增益"), 8218: ("<d", "闭环微分增益"),
    8222: ("<d", "速度前馈增益"), 8226: ("<d", "反馈速度前馈增益"),
    8230: ("<d", "闭环最大位置偏差"), 8236: ("<d", "2 自由度 alpha"),
    8240: ("<d", "2 自由度积分时间"),
    8194: ("<d", "探针编码器脉冲当量"),
}
AXIS_ENUMS = {
    8003: ("单位", ("pulse", "mm", "°")),
    8012: ("减速机", ("不启用", "启用")),
    8018: ("运动方向", ("不反向", "反向")),
    8020: ("计数方式", ("直线", "旋转")),
    8036: ("急停模式", ("给定停止", "反馈停止")),
    8037: ("停止曲线", ("加速度阶跃", "加速度连续")),
    8060: ("软限位", ("不启用", "启用")),
    8061: ("软限位停止方式", ("减速停止", "立即停止")),
    8192: ("回零方向", ("正向", "负向")),
}
AXIS_REGS.update({n: ("<H", label) for n,(label,_) in AXIS_ENUMS.items()})

def _axis_fields(doc):
    for axis in doc.root.findall("AxisList/SingleAxisSaveData"):
        regs = axis.findall("RegData/SaveRegData")
        ids = Counter(r.findtext("RegIndex") for r in regs)
        for r in regs:
            addr, data = r.findtext("RegIndex", ""), r.find("Data")
            if (data is None or r.findtext("RegType") != "SFD" or not addr.isdecimal()
                    or ids[addr] != 1 or int(addr) not in AXIS_REGS):
                continue
            fmt, name = AXIS_REGS[int(addr)]
            try:
                val, = struct.unpack(fmt, base64.b64decode(data.text or "", validate=True))
            except (ValueError, struct.error):
                continue
            if not math.isfinite(val):
                continue
            kind = {"<I": "UDINT", "<H": "percent", "<d": "real"}[fmt]
            if int(addr) in AXIS_ENUMS:
                opts = AXIS_ENUMS[int(addr)][1]
                if val >= len(opts):
                    continue
                kind = f"enum:{len(opts)}"
                name += " " + " / ".join(f"{i}={s}" for i,s in enumerate(opts))
            doc.field(data, kind, f"/@SFD{addr}", str(val), ("axis",fmt),
                      f"{axis.findtext('AxisName', '')} · {name}（轴内 SFD{addr}）")


def _initial_words(doc):
    """Expose the user's HD initialization ranges in address-labelled pages."""
    for area in doc.root.findall("InitRegData/InitRegValStruct"):
        first = area.findtext("BeginNum", "")
        words = area.findall("ValArr/short")
        if (area.findtext("InternalRegType") != "HD" or not first.isdecimal() or not words
                or str(len(words)) != area.findtext("Num")
                or area.findtext("BeginReg") != f"HD{first}"
                or area.findtext("EndReg") != f"HD{int(first)+len(words)-1}"):
            continue
        parent = doc.paths[area] + "/ValArr[1]"
        for i in range(0, len(words), 128):
            chunk = words[i:i+128]
            start = int(first) + i
            label = f"HD{start}–HD{start+len(chunk)-1}"
            path = f"{parent}/@{label}"
            content = "\n".join(f"HD{start+j}={w.text}" for j,w in enumerate(chunk))
            doc.fields[path] = Field(path,content,"words",label)
            doc.links[path] = ("words", start, [doc.paths[w] for w in chunk])

# Only named, scalar fields whose XML representation is understood here.
CONFIG = {
    "prjinfo.xmd": {"./ProjectAutherName":"line", "./ProjectVersion":"line", "./ProjectDesc":"text",
                    "./ProjectConfig/XNet_fix_addr":"ipv4"},
    "plcinfo.xmd": {"./Info/DComment":"text", "./CommMode/StationNum":"uint"},
    "prjcommconfig.xmd": {".//DevIp":"ipv4",".//LocalIp":"ipv4",".//PortNo":"uint",".//StationNum":"uint"},
    "plcdata.xmd": {"./EthernetData/General/IP":"ipv4","./EthernetData/General/DefaultGateway":"ipv4",
                    "./EthernetData/General/SubnetMask":"mask","./EthernetData/General/IsAuto":"bool",
                    "./OscGroupConfigData/ChannelConfigGroup/Alias":"line",
                    "./OscGroupConfigData/ChannelConfigGroup/Comment":"text",
                    ".//OscChannelConfig/IsShow":"bool",
                    ".//OscChannelConfig/BackColor":"color",
                    "./InitRegData/InitRegValStruct/Comment":"text"},
    "axisconfig.xmd": {"./AxisList/SingleAxisSaveData/AxisName":"line",
                       "./AxisList/SingleAxisSaveData/HomeSaveData/IsEnable":"bool",
                       **{f"./AxisList/SingleAxisSaveData/HomeSaveData/{name}": "uint" for name in
                          ("HomeReturnAcce", "HomeReturnNearSpeed", "HomeReturnSpeed")}},
    "ethercatmaster.xmd": {**{f"./MasterInfo/{name}":"uint" for name in
                          ("SyncTime","DownloadTimeout","UploadTimeout","ActiveTimeout","COETimeout","ScanTimeout","ESCTimeout")},
                          ".//ECatSlaveSaveData/GeneralInfo/ShiftTime":"int",
                          ".//ECatSlaveSaveData/GeneralInfo/SmWatchDog":"uint"},
    "freemonilist.xmd": {".//FreeMonitorNode/NodeInfo/ShowStyle":"display"},
}
KNOWN = {"regcomment.xmd", "globalvartablelist.xmd", "usertypelist.xmd", "io.xmd"} | CONFIG.keys()


def _open_doc(member, raw, names=()):
    if not (member in ("prjinfo.xmd","prjcommconfig.xmd") or
            re.fullmatch(r"plc\d+/(?:configmodule/)?[^/]+\.xmd", member, re.I)):
        return None
    name = member.rsplit("/", 1)[-1].lower()
    if name not in KNOWN or not raw.strip():
        return None
    doc = Document(raw)
    if name == "regcomment.xmd":
        elem = doc.root.find("CompressRegComments")
        lines = (elem.text or "").splitlines() if elem is not None else []
        pairs = [s.split(":",1) for s in lines if ":" in s]
        counts = Counter(k for k,v in pairs)
        for key, value in pairs:
            if counts[key] == 1 and re.fullmatch(r"[\w.]+",key):
                doc.field(elem, "line", f"/@{key}", value, ("register",key))
    elif name == "globalvartablelist.xmd":
        _global_fields(doc)
    elif name == "usertypelist.xmd":
        _type_fields(doc)
    elif name == "io.xmd":
        for tag, mirror in IO_MIRRORS.items():
            xpath = "./InputFilter" if tag == "InputFilter" else f"./{tag}/short"
            for i, elem in enumerate(doc.root.findall(xpath), 1):
                dest = f"./{mirror}[1]" + ("" if tag == "InputFilter" else f"/short[{i}]")
                doc.field(elem, "uint" if tag == "InputFilter" else "INT", links=("io", dest))
    else:
        for tag, kind in CONFIG[name].items():
            for elem in doc.root.findall(tag):
                doc.field(elem,kind)
        if name == "axisconfig.xmd":
            _axis_fields(doc)
        if name == "plcdata.xmd":
            _initial_words(doc)
            if member.split("/")[0] + "/configmodule/io.xmd" not in names:
                doc.field(doc.root.find("IOFilterTime"), "uint", label="输入滤波时间")
            for item in doc.root.findall("SystemConfigDatas/SystemConfigData"):
                opts = (item.findtext("ItemScope") or "").split(",")
                if len(opts) == 2 and all(opts) and item.findtext("ItemVal") in ("0","1"):
                    label = f"{item.findtext('ItemPara')}（0={opts[0]}，1={opts[1]}）"
                    doc.field(item.find("ItemVal"), "bit", label=label)
    return doc


def editable_fields(member, raw, names=()):
    doc = _open_doc(member, raw, names)
    return tuple(doc.fields.values()) if doc else ()


def _validated(field, value):
    kind = field.kind
    if any(ord(c) < 32 and c not in "\r\n\t" for c in value):
        raise ValueError("配置值含非法 XML 控制字符。")
    value = value.replace("\r\n","\n").replace("\r","\n")
    if kind == "line" and "\n" in value:
        raise ValueError("该字段需要单行文本。")
    if kind in ("ipv4","mask"):
        ipaddress.IPv4Address(value)
        if kind=="mask":
            ipaddress.IPv4Network(f"0.0.0.0/{value}")
    if kind in INTEGER_RANGES or kind in ("int","uint"):
        if not re.fullmatch(r"-?[0-9]+",value):
            raise ValueError("请输入十进制整数。")
        low,high = INTEGER_RANGES.get(kind, (0 if kind=="uint" else -(1<<31), (1<<31)-1))
        if not low <= int(value) <= high:
            raise ValueError(f"数值应在 {low} 至 {high} 之间。")
    if kind == "real" and (not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",value) or not math.isfinite(float(value))):
        raise ValueError("请输入有限十进制数。")
    if kind == "bool" and value not in ("true","false"):
        raise ValueError("布尔值为 true 或 false。")
    if kind == "bool_init" and value not in ("TRUE","FALSE"):
        raise ValueError("布尔变量初值为 TRUE 或 FALSE。")
    if kind == "display" and value not in ("Decimal", "NoSign"):
        raise ValueError("已识别的监控显示格式为 Decimal 或 NoSign。")
    if kind == "color" and value not in ("Red","Orange","Yellow","Green","Blue","Black","White","Purple","Brown","Gray"):
        raise ValueError("请输入通道颜色英文名，如 Red、Green、Blue 或 Orange。")
    if kind == "bit" and value not in ("0","1"):
        raise ValueError("选择值为 0 或 1。")
    if kind.startswith("enum:") and value not in tuple(map(str,range(int(kind.split(":")[1])))):
        raise ValueError("请输入字段名称中列出的选项编号。")
    if kind == "percent" and (not value.isascii() or not value.isdigit() or not 0 <= int(value) <= 100):
        raise ValueError("请输入 0 至 100 的整数百分比。")
    return value


def _patch_bytes(data, changes):
    # Locate the exact XML element by sibling index. XML entities in user text
    # are encoded again, keeping bytes outside edited leaf nodes untouched.
    parser = expat.ParserCreate()
    stack = []
    replace = []
    def start(tag, attrs):
        if stack:
            counts = stack[-1][1]
            counts[tag] += 1
            path = f"{stack[-1][0]}/{tag}[{counts[tag]}]"
        else:
            path = "."
        stack.append((path, Counter(), parser.CurrentByteIndex))
    def end(tag):
        path,counts,offset = stack.pop()
        if path not in changes:
            return
        opening = re.compile(rb"<" + re.escape(tag.encode()) + rb"\s*(/?)>").match(data,offset)
        if counts or opening is None:
            raise ValueError(f"字段不属于可写的 UTF-8 文本节点：{path}")
        chunk = escape(changes[path]).encode("utf-8")
        if opening[1]:
            replace.append((offset,opening.end(), b"<"+tag.encode()+b">"+chunk+b"</"+tag.encode()+b">"))
        else:
            stop = parser.CurrentByteIndex
            previous = data[opening.end():stop]
            if b"\r\n" in previous and b"\n" not in previous.replace(b"\r\n",b""):
                chunk = chunk.replace(b"\n",b"\r\n")
            replace.append((opening.end(),stop,chunk))
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.Parse(data, True)
    if len(replace) != len(changes):
        raise ValueError("无法唯一定位配置项。")
    parts, pos = [], 0
    for a,b,value in replace:
        parts.extend((data[pos:a],value))
        pos = b
    return b"".join(parts) + data[pos:]


def apply_config(archive, intended, changes):
    docs, pending, seen = {}, defaultdict(dict), set()
    def document(member):
        if member not in docs:
            if member not in archive.namelist():
                raise ValueError(f"找不到工程成员 {member}")
            raw = intended[member] if member in intended else archive.read(member)
            docs[member] = _open_doc(member,raw,archive.namelist())
        if docs[member] is None:
            raise ValueError(f"该成员没有可编辑的配置：{member}")
        return docs[member]
    def current(member, path):
        return pending[member].get(path,document(member).elements[path].text or "")

    for item in changes:
        if not isinstance(item,dict) or set(item) != {"member","path","old","value"} or not all(isinstance(v,str) for v in item.values()):
            raise ValueError("每个配置改动需要 member、path、old、value 四个字符串。")
        member, path = item["member"], item["path"]
        doc = document(member)
        field = doc.fields.get(path)
        if not field or field.value != item["old"]:
            raise ValueError(f"找不到可写配置项或旧值不符：{member} {path}")
        if (member,path) in seen:
            raise ValueError(f"配置项重复：{member} {path}")
        seen.add((member,path))
        value = _validated(field,item["value"])
        if value == field.value:
            continue
        links = doc.links[path]
        target = path.split("/@",1)[0]
        if not links:
            pending[member][target] = value
        elif links[0] == "axis":
            fmt = links[1]
            encoded = struct.pack(fmt, float(value) if fmt == "<d" else int(value))
            pending[member][target] = base64.b64encode(encoded).decode("ascii")
        elif links[0] == "words":
            _, start, paths = links
            lines = value.splitlines()
            if len(lines) != len(paths):
                raise ValueError("初始数据每行对应一个地址，请保留全部地址。")
            for i,(word_path,line) in enumerate(zip(paths,lines)):
                address,sep,number = line.partition("=")
                if not sep or address != f"HD{start+i}":
                    raise ValueError(f"初始数据地址应为 HD{start+i}。")
                number = _validated(Field(word_path,"","INT"),number)
                if current(member,word_path) != number:
                    pending[member][word_path] = number
        elif links[0] == "io":
            other = member.split("/")[0] + "/plcdata.xmd"
            if other in archive.namelist():
                mirror = document(other).elements.get(links[1])
                if mirror is None or (mirror.text or "") != field.value:
                    raise ValueError("I/O 配置镜像与模块值不一致。")
                pending[other][links[1]] = value
            pending[member][target] = value
        elif links[0] == "register":
            key = links[1]
            lines = current(member,target).splitlines(keepends=True)
            for i,line in enumerate(lines):
                if line.startswith(key+":"):
                    lines[i] = key+":"+value+("\n" if line.endswith("\n") else "")
                    break
            pending[member][target] = "".join(lines)
        elif links[0] == "global":
            _,decl,name,old_json = links
            source = current(member,decl)
            m = _read_decl(source,name)
            if not m or m["value"] != field.value:
                raise ValueError(f"变量声明不一致：{name}")
            pending[member][decl] = source[:m.start("value")] + value + source[m.end("value"):]
            obj = json.loads(current(member,target))
            obj["DataIniValue"] = {"TRUE":"ON","FALSE":"OFF"}.get(value,value) if old_json in ("ON","OFF") else value
            pending[member][target] = json.dumps(obj, ensure_ascii=False, separators=(",",":"))
        elif links[0] == "type":
            _,decl,typename,name,mirror = links
            source = current(member,decl)
            span = _member_comment(source,typename,name,field.value)
            if not span:
                raise ValueError(f"数据类型声明不一致：{typename}.{name}")
            pending[member][decl] = source[:span[0]] + value + source[span[1]:]
            pending[member][target] = pending[member][mirror] = value

    for member, edits in pending.items():
        if edits:
            data = intended[member] if member in intended else archive.read(member)
            candidate = _patch_bytes(data,edits)
            reparsed = Document(candidate)
            for path, expected in edits.items():
                node = reparsed.elements.get(path)
                if node is None or (node.text or "") != expected:
                    raise ValueError(f"配置回读失败：{member} {path}")
            intended[member] = candidate
