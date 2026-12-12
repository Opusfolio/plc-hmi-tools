"""Engineering object tree shared by the XDP GUI, command line and export."""
from __future__ import annotations

from collections import Counter, defaultdict
import base64
import binascii
from dataclasses import asdict, dataclass, replace
from io import BytesIO
from pathlib import PurePosixPath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from catalog_tables import has_additional_xml, xml_table
from ladder_view import decode


@dataclass(frozen=True)
class Node:
    id: str
    parent: str
    title: str
    member: str = ""
    path: str = ""
    block: str = ""


GROUPS = {
    "programs": "程序块", "entry": "主梯形图与调用", "globals": "全局变量表", "types": "数据类型表",
    "axes": "运动轴", "axis_settings": "轴系统与轴组配置", "network": "网络与通讯",
    "hardware": "硬件配置", "parameters": "硬件参数", "init": "寄存器初值",
    "comments": "寄存器注释", "monitors": "自由监控", "traces": "示波器与跟踪",
    "cams": "电子凸轮与数控", "sequence": "顺序功能图与顺序块",
    "libraries": "函数库与引用", "folders": "工程元数据与文件夹", "other": "其他工程成员",
}

MODULE_NAMES = {
    "prjinfo.xmd": "工程信息", "plcinfo.xmd": "PLC 信息", "plcdata.xmd": "PLC 参数",
    "ipdevices.xmd": "IP 设备", "prjcommconfig.xmd": "工程通讯目标",
    "eipadpater.xmd": "EtherNet/IP 适配器", "eipexplicit.xmd": "EtherNet/IP 显式通讯",
    "modbustcp.xmd": "Modbus TCP", "pidconfig.xmd": "PID 参数", "io.xmd": "本机 I/O",
    "sfc.xmd": "顺序功能图", "sfc_lad.xmd": "顺序功能图梯形图", "sequenceblocklist.xmd": "顺序块",
    "ladnodes_instlist.xmd": "主梯形图编辑数据", "laddataextend.xmd": "梯形图扩展参数",
    "configfunclist.xmd": "配置功能块", "plcanon.xmd": "匿名地址分配",
    "cfunclibinfo.xmd": "C 函数库", "libusinginfo.xmd": "库引用", "funcfolderlist.xmd": "函数目录",
    "gloalfolderlist.xmd": "工程文件夹", "regcomment.xmd": "寄存器注释",
}

PLC_SECTIONS = {
    "ModuleData": ("hardware", "扩展模块"), "EthernetData": ("network", "以太网"),
    "GBOX_4G": ("network", "GBOX 4G"), "OscConfigData": ("traces", "示波器配置"),
    "OscGroupConfigData": ("traces", "示波器组"), "InitRegData": ("init", "初始数据区"),
    "SystemConfigDatas": ("parameters", "系统选项"), "ECAMChannelConfigData": ("cams", "电子凸轮通道"),
    "NcAxisParaData": ("cams", "数控轴参数"), "PLCSerial1": ("network", "串口 1"),
    "PLCSerial2": ("network", "串口 2"), "PLCSerial3": ("network", "串口 3"),
}


def children(element, path):
    """Yield an ElementTree path with a one-based index at every level."""
    counts = Counter()
    for child in element:
        counts[child.tag] += 1
        yield child, f"{path}/{child.tag}[{counts[child.tag]}]"


def objects(element, path, container):
    group = element.find(container)
    if group is not None:
        yield from children(group, f"{path}/{container}[1]")


def caption(element, *fields, default=None):
    for field in fields:
        value = element.findtext(field, "").strip()
        if value:
            return value
    return default or element.tag


_SECRET_TAG = re.compile("password|psw|passwd|pwd")


def scrub(root):
    """Remove protection payloads and credential values from all presentation views."""
    redacted = False
    for node in root.iter():
        tag = node.tag.lower()
        protection = node.findtext("EncryptInfo/IsEncrypt") if node.find("EncryptInfo") is not None else None
        if node.tag == "POUInfo" and node.findtext("Language") == "ST" and protection is None:
            protection = "unknown"
        if protection is not None and protection.lower() not in ("false", "0"):
            redacted = True
            names = [(key, node.findtext(key)) for key in ("Name", "Language", "Type")]
            node.clear()
            for key, value in names:
                if value:
                    ET.SubElement(node, key).text = value
            ET.SubElement(node, "保护状态").text = "受保护"
        elif tag in ("encrypoulist", "encryptpoulist") and (len(node) or (node.text or "").strip()):
            redacted = True
            node.clear()
            node.text = "受保护"
        elif tag != "pswlevel" and _SECRET_TAG.search(tag):
            redacted = redacted or bool((node.text or "").strip() or len(node))
            node.clear()
            node.text = "（隐藏）"
    return redacted


def ladder_text(element):
    ladder = decode(element, "")
    if not ladder.instructions and not ladder.unparsed:
        return ""
    lines = ["梯形图指令（行、列为工程中的零起始坐标）", ""]
    by_row = defaultdict(list)
    for cell in ladder.instructions:
        by_row[cell.row].append(f"[列 {cell.col}] {cell.text.replace(chr(9), ' ')}")
    for row,instructions in by_row.items():
        lines.append(f"行 {row}    " + "    ".join(instructions))
    lines.extend(ladder.unparsed)
    return "\n".join(lines)


def values(element, spec):
    return [f"{name}    {element.findtext(tag,'')}" for name,tag in spec]


def cells(element, *tags):
    return tuple(element.findtext(tag, "") for tag in tags)


def plc_name(member):
    first = PurePosixPath(member).parts[0]
    return first.upper() if re.fullmatch(r"plc\d+", first, re.I) else ""


def axis_registers(element, comments):
    for reg in element.findall("RegData/SaveRegData"):
        addr = reg.findtext("RegType","") + reg.findtext("RegIndex","")
        encoded = reg.findtext("Data","")
        try:
            raw = base64.b64decode(encoded,validate=True).hex(" ").upper()
        except (ValueError,binascii.Error):
            raw = encoded
        yield addr, raw, comments.get(addr, "")


def axis_text(element, comments):
    rows = values(element, [("轴名称","AxisName"),("轴变量","AxisVarName"),("轴编号","AxisIndex"),
                            ("槽位","SlotId"),("从站节点","SlaveNodeId")])
    rows.extend(("", "配置地址    保存字节（十六进制，按原顺序）    工程注释"))
    rows.extend("    ".join(row) for row in axis_registers(element, comments))
    for group,title in (("HomeSaveData","回零参数"),("BasePdoSaveData","基本 PDO"),
                        ("ProbeSaveInfo","探针配置")):
        child = element.find(group)
        if child is not None:
            rows.extend(("", title, ET.tostring(child,encoding="unicode").strip()))
    return "\n".join(rows)


def slave_text(element):
    rows = values(element,[("从站","DevNum"),("名称","DevName"),("厂商 ID","VenderId"),
                           ("产品代码","ProductCode"),("修订号","RevisionNo")])
    rows.extend(("", "I/O 映射    对象:子索引    PLC 地址"))
    for e in element.findall("IOMapInfoLst/IOMapSaveData"):
        rows.append(f"{e.findtext('ObjPdoInfo/Index','')}:{e.findtext('ObjPdoInfo/SubIndex','')}"
                    f"    {e.findtext('MapAddr','')}")
    for tag in ("GeneralInfo","PdoInfo","StartupInfoLst"):
        child = element.find(tag)
        if child is not None:
            rows.extend(("", ET.tostring(child,encoding="unicode").strip()))
    return "\n".join(rows)


class Catalog:
    def __init__(self, project, *, programs_only=False):
        self.project = project
        self._programs_only = programs_only
        self.nodes = []
        self.by_id = {}
        self._elements = {}
        self._xml = {}
        self._data = {}
        self._sizes = {}
        self._locked = set()
        self._kids = defaultdict(list)
        self._blocks = {(block.member, block.index): block for block in project.blocks}
        self._add("overview", "", "工程概览")
        for key, name in GROUPS.items():
            self._add(key, "", name)
        with ZipFile(BytesIO(project._snapshot)) as archive:
            for item in archive.infolist():
                # Keep protection markers even in the small program/search view.
                if programs_only and PurePosixPath(item.filename).name.lower() not in {
                    "poulist.xmd", "globalvartablelist.xmd", "ladmodules.xmd",
                    "ladnodes_instlist.xmd", "libencryptinfo.xmd",
                }:
                    continue
                self._sizes[item.filename] = (item.file_size, item.compress_size, item.CRC)
                self._data[item.filename] = archive.read(item)
        self._read_xml()
        self._register_comments = {}
        for name, root in self._xml.items():
            if PurePosixPath(name).name.lower() == "regcomment.xmd" and name not in self._locked:
                text = root.findtext("CompressRegComments","")
                self._register_comments[PurePosixPath(name).parent] = dict(
                    line.split(":",1) for line in text.splitlines() if ":" in line)
        for name in self._data:
            self._member_objects(name)
        for key in GROUPS:
            self._counted(key)
        self._add("index", "", "工程对象索引")
        self._add("archive", "", f"完整归档（{len(self._data)} 个成员）")
        for name in self._data:
            self._add("file:" + name, "archive", name, name, ".", element=self._xml.get(name))

    def _read_xml(self):
        # Determine library/header protection before building *either* view of a member.
        for name, data in self._data.items():
            try:
                root = ET.fromstring(data)
            except ET.ParseError:
                continue
            self._xml[name] = root
        for name, root in self._xml.items():
            directory = PurePosixPath(name).parent
            if name.lower().endswith("/libencryptinfo.xmd") and root.findtext("IsEncrypt") not in ("false", "0"):
                prefix = str(directory) + "/"
                self._locked.update(n for n in self._data if n.startswith(prefix))
            if root.tag == "SeriableFuncBlock":
                if any(root.findtext(key, "false").lower() not in ("0", "false")
                       for key in ("Info/IsSerect", "Info/IsSecret", "Info/IsEncrypt")):
                    self._locked.add(name)
            if root.tag == "SeriableHeaderLst":
                flags = list(root.findall("IsSecretArr/*"))
                for i, entry in enumerate(root.findall("HeaderNameArr/*")):
                    if i < len(flags) and (flags[i].text or "").lower() not in ("false", "0"):
                        raw = (entry.text or "").lower()
                        self._locked.update(n for n in self._data if PurePosixPath(n).parent == directory
                                            and PurePosixPath(n).stem.lower() == PurePosixPath(raw).stem)
        self._redacted = {n for n,root in self._xml.items() if scrub(root)}

    def _add(self, key, parent, title, member="", path="", *, block="", element=None):
        obj = Node(key, parent, title, member, path, block)
        self.by_id[key] = obj
        self.nodes.append(obj)
        self._kids[parent].append(key)
        if element is not None:
            self._elements[key] = element
        return key

    def _counted(self, key):
        original = self.by_id[key]
        counted = replace(original, title=f"{original.title}（{len(self._kids[key])}）")
        self.nodes[self.nodes.index(original)] = counted
        self.by_id[key] = counted

    def _member_objects(self, name):
        file = PurePosixPath(name)
        basename = file.name.lower()
        root = self._xml.get(name)
        plc = file.parts[0].upper() if re.fullmatch("plc[0-9]+", file.parts[0], re.I) else ""
        def add(parent, element, path, title, block=""):
            prefix = f"{plc} / " if plc and parent in GROUPS else ""
            return self._add(f"obj:{name}:{path}", parent, prefix + title, name, path,
                             block=block, element=element)

        if name in self._locked:
            add("libraries", None, ".", file.name + "（受保护）")
        elif "/poulibrary/" in name.lower() or name.lower().startswith("funcblock/"):
            add("libraries", root, ".", str(file))
        elif basename == "poulist.xmd" and root is not None:
            for group, group_path in children(root, "."):
                if group.tag not in ("POUList", "STPOUList", "EncryPOUList"):
                    continue
                if group.text == "受保护":
                    add("programs", group, group_path, "受保护程序")
                pou_index = 0
                for e, path in children(group, group_path):
                    block = None
                    if group.tag == "STPOUList" and e.tag == "POUInfo":
                        block = self._blocks.get((name, pou_index))
                        pou_index += 1
                    label = f"{caption(e, 'Name')}  [{e.findtext('Language') or group.tag}]"
                    key = add("programs", e, path, label, block.key if block else "")
                    for child, p in children(e, path):
                        if child.tag in ("ParamVars", "ExtendInfo", "STResultCode") and (len(child) or child.text):
                            add(key, child, p, {"ParamVars":"变量声明", "ExtendInfo":"块属性",
                                                "STResultCode":"声明文本"}[child.tag])
        elif basename == "ladmodules.xmd" and root is not None:
            for e, path in objects(root, ".", "LadModuleInfos"):
                add("programs", e, path, caption(e, "Caption") + "  [LD]")
        elif basename == "globalvartablelist.xmd" and root is not None:
            for table, path in objects(root, ".", "GlobalVarTableList"):
                variables = list(objects(table, path, "GlobalVars"))
                key = add("globals", table, path, f"{caption(table, 'GVTName')}（{len(variables)}）")
                for e, p in variables:
                    add(key, e, p, f"{caption(e,'BaseInfo/VarName')}   {e.findtext('BaseInfo/VarType','')}")
        elif basename == "usertypelist.xmd" and root is not None:
            for table, path in objects(root, ".", "UserTypeTableList"):
                key = add("types", table, path, caption(table, "UserStructListTableName"))
                for e, p in objects(table, path, "UserStructTypeList"):
                    add(key, e, p, caption(e, "TypeInfo/TypeName"))
        elif basename == "axisconfig.xmd" and root is not None:
            for e, p in objects(root, ".", "AxisList"):
                add("axes", e, p, f"{caption(e, 'AxisName')}   {e.findtext('AxisVarName','')}")
            for e,p in children(root, "."):
                if e.tag != "AxisList":
                    add("axis_settings", e, p, "轴系统寄存器" if e.tag == "SystemSaveData" else e.tag)
        elif basename == "ethercatmaster.xmd" and root is not None:
            for e, p in children(root, "."):
                if e.tag == "EthercatSlaveInfoLst":
                    for slave, loc in children(e, p):
                        add("network", slave, loc, f"EtherCAT 从站 {slave.findtext('DevNum','')}   {caption(slave,'DevName')}")
                else:
                    add("network", e, p, {"MasterInfo":"EtherCAT 主站","SlaveMapRegInfoLst":"从站寄存器映射"}.get(e.tag,e.tag))
        elif basename == "plcdata.xmd" and root is not None:
            add("parameters", root, ".", "PLC 参数总表")
            for e, p in children(root, "."):
                if e.tag not in PLC_SECTIONS:
                    continue
                group, title = PLC_SECTIONS[e.tag]
                if e.tag in ("ModuleData", "OscGroupConfigData", "InitRegData", "SystemConfigDatas"):
                    for item, loc in children(e, p):
                        if e.tag == "InitRegData":
                            label = f"{item.findtext('BeginReg','')} … {item.findtext('EndReg','')}"
                        else:
                            label = caption(item, "DefDisplayName", "Alias", "ItemPara")
                        add(group, item, loc, f"{title} / {label}")
                elif len(e) or (e.text or "").strip():
                    add(group, e, p, title)
        elif basename == "freemonilist.xmd" and root is not None:
            for e,p in objects(root, ".", "FreeMonitorNodeList"):
                add("monitors", e, p, f"[{e.findtext('Index','')}] {caption(e,'NodeInfo/Val', 'NodeInfo/RegAddr')}")
        else:
            if basename in ("ipdevices.xmd","prjcommconfig.xmd","modbustcp.xmd","eipadpater.xmd","eipexplicit.xmd"):
                group = "network"
            elif basename in ("prjinfo.xmd","gloalfolderlist.xmd","funcfolderlist.xmd"):
                group = "folders"
            elif basename in ("cfunclibinfo.xmd","libusinginfo.xmd"):
                group = "libraries"
            elif basename in ("plcinfo.xmd","io.xmd"):
                group = "hardware"
            elif basename in ("sfc.xmd","sfc_lad.xmd","sequenceblocklist.xmd"):
                group = "sequence"
            elif basename == "regcomment.xmd":
                group = "comments"
            elif basename == "axisgroupconfig.xmd":
                group = "axis_settings"
            elif basename in ("pidconfig.xmd","plcanon.xmd","configfunclist.xmd"):
                group = "parameters"
            elif basename == "ladnodes_instlist.xmd":
                group = "entry"
            elif basename == "laddataextend.xmd":
                group = "folders"
            else:
                group = "other"
            label = MODULE_NAMES.get(basename, "轴组配置" if basename == "axisgroupconfig.xmd" else name)
            if not self._data[name]:
                label += "（空成员）"
            elif root is not None and basename in ("sfc.xmd","sequenceblocklist.xmd","modbustcp.xmd",
                                                   "eipadpater.xmd","pidconfig.xmd","ipdevices.xmd"):
                body = [child for child in root if child.tag != "Version"]
                if all(not len(child) and not (child.text or "").strip() for child in body):
                    label += "（未配置）"
            key = add(group, root, ".", label)
            if basename == "regcomment.xmd" and root is not None:
                for e,p in children(root,"."):
                    if e.tag == "CompressRegComments" and e.text:
                        add(key, e,p, f"寄存器清单（{len(e.text.splitlines())} 行）")
            if basename in ("io.xmd", "plcinfo.xmd") and root is not None:
                labels = {"InputMap":"输入映射","OutputMap":"输出映射","InputProp":"输入极性",
                          "OutputStatus":"输出状态","InputFilter":"输入滤波","CommMode":"通讯方式",
                          "VerInfo":"控制器型号与版本","Info":"PLC 说明"}
                for e,p in children(root,"."):
                    if e.tag in labels:
                        add(key,e,p,labels[e.tag])

    def summary(self):
        project = self.project
        return "\n".join([project.path.name, "",
                          f"XDPPro    {project.version}", f"文件版本    {project.file_version}",
                          *(f"{plc}    {model}" for plc,model in project.models.items()),
                          f"可编辑 ST 块    {len(project.blocks)}", f"归档成员    {len(self._data)}",
                          "", *(self.by_id[k].title for k in GROUPS if self._kids[k]),
                          "", f"工程 SHA-256    {project.sha256}"])

    def index(self):
        return [asdict(node) for node in self.nodes]

    def _group_table(self, group):
        headers = {
            "programs": ("PLC", "程序块", "语言", "类型"),
            "globals": ("PLC", "变量表", "变量数"),
            "types": ("PLC", "类型表", "类型数"),
            "axes": ("PLC", "轴编号", "轴名称", "轴变量", "槽位", "从站节点"),
            "monitors": ("PLC", "索引", "监控对象", "寄存器地址", "显示方式", "数据类型"),
            "network": ("PLC", "通讯对象", "从站编号", "设备名称", "归档成员"),
        }.get(group, ("PLC", "工程对象", "归档成员"))
        rows = []
        for key in self._kids[group]:
            child = self.by_id[key]
            plc = plc_name(child.member)
            title = child.title.removeprefix(plc + " / ") if plc else child.title
            obj = self._elements.get(key)
            if group == "programs":
                if obj is not None and obj.tag == "LadModuleInfo":
                    row = (plc, obj.findtext("Caption", ""), "LD", "")
                elif obj is not None and obj.tag == "POUInfo":
                    row = (plc, *cells(obj, "Name", "Language", "Type"))
                else:
                    row = (plc, title, "", "")
            elif group in ("globals", "types"):
                tag = "GVTName" if group == "globals" else "UserStructListTableName"
                row = (plc, obj.findtext(tag, title), str(len(self._kids[key])))
            elif group == "axes":
                row = (plc, *cells(obj, "AxisIndex", "AxisName", "AxisVarName", "SlotId", "SlaveNodeId"))
            elif group == "monitors":
                row = (plc, *cells(obj, "Index", "NodeInfo/Val", "NodeInfo/RegAddr", "NodeInfo/ShowStyle", "NodeInfo/DataStyle"))
            elif group == "network":
                if obj is not None and obj.tag == "ECatSlaveSaveData":
                    row = (plc, "EtherCAT 从站", *cells(obj, "DevNum", "DevName"), child.member)
                else:
                    row = (plc, title, "", "", child.member)
            else:
                row = (plc, title, child.member)
            rows.append(row)
        return headers, tuple(rows)

    def table(self, node_id):
        """The primary tabular records, from original fields (including empty cells)."""
        if node_id == "overview":
            project = self.project
            rows = [("工程文件", project.path.name), ("XDPPro", project.version), ("文件版本", project.file_version)]
            rows.extend((plc.upper(), model) for plc, model in project.models.items())
            rows.extend((GROUPS[key], str(len(self._kids[key]))) for key in GROUPS if self._kids[key])
            rows.extend((("可编辑 ST 块", str(len(project.blocks))), ("归档成员", str(len(self._data))),
                         ("工程 SHA-256", project.sha256)))
            return ("项目", "内容"), tuple(rows)
        if node_id == "index":
            rows = tuple((n.title, n.member, n.path) for n in self.nodes if n.id.startswith("obj:"))
            return ("对象", "归档成员", "对象路径"), rows
        if node_id == "archive":
            rows = tuple((name, f"{size:,}", f"{packed:,}", f"{crc:08X}")
                         for name, (size, packed, crc) in self._sizes.items())
            return ("归档成员", "展开字节", "压缩字节", "CRC32"), rows
        if node_id in GROUPS:
            return self._group_table(node_id)
        node = self.by_id[node_id]
        element = self._elements.get(node_id)
        if element is None or node.member in self._locked or node_id.startswith("file:") or node.block:
            return None
        if element.tag in ("GVT", "ParamVars"):
            path = "GlobalVars/VarDataInfo/BaseInfo" if element.tag == "GVT" else "VarDataInfo/BaseInfo"
            headers = ("变量名", "类型", "映射地址", "注释")
            tags = ("VarName", "VarType", "VarMap", "VarComment")
            if element.tag == "ParamVars":
                headers = ("声明区", *headers)
                tags = ("VarClassify", *tags)
            return headers, tuple(cells(var, *tags) for var in element.findall(path))
        if element.tag == "UserStructTypeInfo":
            members = element.findall("TypeInfo/Members/*")
            return ("成员名", "类型", "注释"), tuple(cells(m, "MemberName", "MemberType", "MemberComment")
                                            for m in members)
        if element.tag == "UserStructTypeTable":
            records = element.findall("UserStructTypeList/UserStructTypeInfo/TypeInfo")
            return ("类型名", "种类", "成员数"), tuple(
                (*cells(record, "TypeName", "TypeKind"), str(len(record.findall("Members/*")))) for record in records)
        if element.tag == "SingleAxisSaveData":
            plc = PurePosixPath(node.member).parent.parent
            rows = tuple(axis_registers(element, self._register_comments.get(plc, {})))
            return ("配置地址", "保存字节（十六进制，按原顺序）", "工程注释"), rows
        if element.tag == "ECatSlaveSaveData":
            records = element.findall("IOMapInfoLst/IOMapSaveData")
            rows = tuple(cells(record, "ObjPdoInfo/Index", "ObjPdoInfo/SubIndex", "MapAddr")
                         for record in records)
            return ("对象索引", "子索引", "PLC 映射地址"), rows
        if element.tag == "FreeMonitorNode":
            tags = ("Index", "NodeInfo/Val", "NodeInfo/RegAddr", "NodeInfo/ShowStyle", "NodeInfo/DataStyle")
            return ("索引", "监控对象", "寄存器地址", "显示方式", "数据类型"), (cells(element, *tags),)
        if element.tag in ("CompressRegComments", "SeriableRegComment"):
            text = element.text if element.tag == "CompressRegComments" else element.findtext("CompressRegComments")
            if text is None:
                return xml_table(element)
            rows = []
            for line in text.splitlines():
                address, colon, comment = line.partition(":")
                rows.append((address, comment) if colon else ("", line))
            return ("寄存器地址", "注释"), tuple(rows)
        if element.tag == "InitRegValStruct":
            prefix, begin = cells(element, "InternalRegType", "BeginNum")
            items = element.findall("ValArr/short")
            if items and prefix and begin.isdecimal() and element.findtext("BeginReg") == prefix + begin:
                width = 16
                start = int(begin)
                rows = []
                for offset in range(0, len(items), width):
                    words = tuple(item.text or "" for item in items[offset:offset + width])
                    padding = ("",) * (width - len(words))
                    rows.append((f"{prefix}{start + offset}", *words, *padding))
                return ("起始地址", *(f"+{i}" for i in range(width))), tuple(rows)
        if element.tag in ("LadModuleInfo", "SeriableLadNodes_InstList"):
            ladder = self.ladder(node_id)
            if ladder and (ladder.instructions or ladder.unparsed):
                rows = [(str(c.row), str(c.col), c.text.replace("\t", " ")) for c in ladder.instructions]
                rows.extend(("", "", line) for line in ladder.unparsed)
                return ("行（从 0 起）", "列（从 0 起）", "指令及操作数"), tuple(rows)
        # Preserve source text on its own page, including declarations and C library code.
        if element.tag == "STResultCode" or PurePosixPath(node.member).suffix.lower() not in (".xmd", ".xml"):
            return None
        return xml_table(element)

    def table_source(self, node_id):
        """Supplement a table with declarations or nested data omitted from its rows."""
        node = self.by_id[node_id]
        element = self._elements.get(node_id)
        if element is None or node.block or node.member in self._locked or node_id.startswith("file:"):
            return None
        if element.tag in ("GVT", "UserStructTypeTable"):
            return element.findtext("TextOfTextEditor") or None
        if element.tag == "InitRegValStruct":
            return "\n".join(ET.tostring(child, encoding="unicode").strip()
                             for child in element if child.tag != "ValArr")
        if element.tag in ("SingleAxisSaveData", "ECatSlaveSaveData", "UserStructTypeInfo", "ParamVars"):
            return ET.tostring(element, encoding="unicode")
        # The complete PLC parameter file has its own archive node with full XML.
        # A second serialization in its summary would include tens of thousands of HD words.
        if (element.tag not in ("PLCData", "LadModuleInfo", "SeriableLadNodes_InstList") and
                has_additional_xml(element)):
            return ET.tostring(element, encoding="unicode")
        return None

    def variable_declarations(self):
        """Return saved declaration rows once, independent of equivalent editor text."""
        for node in self.nodes:
            if node.block:
                group = "ParamVars"
                table = None
            elif node.parent == "globals":
                group = "GlobalVars"
                table = self._elements[node.id].findtext("GVTName")
            else:
                continue
            for var, path in objects(self._elements[node.id], node.path, group):
                base = var.find("BaseInfo")
                if base is None or not base.findtext("VarName"):
                    continue
                yield dict(plc=node.member.split("/")[0], block=node.block or None, table=table,
                           member=node.member, path=path + "/BaseInfo[1]",
                           scope=base.findtext("VarClassify"), name=base.findtext("VarName"),
                           type=base.findtext("VarType", ""))

    def ladder(self, node_id):
        node = self.by_id[node_id]
        elem = self._elements.get(node_id)
        if node.id.startswith("obj:") and elem is not None and elem.tag in ("LadModuleInfo","SeriableLadNodes_InstList") and node.member not in self._locked:
            return decode(elem,node.title)
        return None

    def hex_bytes(self, node_id):
        if node_id == "archive":
            return None if self._programs_only or self._locked or self._redacted else self.project._snapshot
        node = self.by_id[node_id]
        if node.id.startswith("file:") and node.member not in self._xml and node.member not in self._locked:
            return self._data[node.member]
        return None

    def detail(self, node_id):
        node = self.by_id[node_id]
        if node_id == "overview":
            return self.summary()
        if node_id == "index":
            return "\n".join(f"{n.title}    {n.member}   {n.path}" for n in self.nodes if n.id.startswith("obj:"))
        if node_id == "archive":
            lines = ["归档成员    展开字节    压缩字节    CRC32", ""]
            for name,(size,packed,crc) in self._sizes.items():
                lines.append(f"{name}    {size:,}    {packed:,}    {crc:08X}")
            return "\n".join(lines)
        if not node.member:
            return "\n".join(self.by_id[key].title for key in self._kids[node_id]) or "此工程未配置。"
        if node.member in self._locked:
            return f"{node.member}\n受保护"
        elem = self._elements.get(node_id)
        if node.block:
            return self.project.get_block(node.block).source
        if elem is not None:
            if node_id.startswith("file:"):
                return ET.tostring(elem, encoding="unicode")
            if elem.tag in ("LadModuleInfo","SeriableLadNodes_InstList"):
                display = ladder_text(elem)
                if display:
                    return display
            if elem.tag == "CompressRegComments":
                return elem.text or ""
            if elem.tag == "SingleAxisSaveData":
                plc = PurePosixPath(node.member).parent.parent
                return axis_text(elem,self._register_comments.get(plc,{}))
            if elem.tag == "ECatSlaveSaveData":
                return slave_text(elem)
            if elem.tag == "FreeMonitorNode":
                return "\n".join(values(elem,[("监控对象","NodeInfo/Val"),("索引","Index"),
                    ("显示方式","NodeInfo/ShowStyle"),("数据类型","NodeInfo/DataStyle")]))
            if elem.tag == "UserStructTypeInfo":
                t = elem.find("TypeInfo")
                if t is not None:
                    rows = values(t,[("类型名","TypeName"),("种类","TypeKind")])
                    rows.extend(("", "成员名    类型    注释"))
                    for m in t.findall("Members/*"):
                        rows.append("    ".join(m.findtext(k,"") for k in ("MemberName","MemberType","MemberComment")))
                    return "\n".join(rows)
            if elem.tag == "GVT":
                rows = ["变量名    类型    映射地址    注释", ""]
                for item in elem.findall("GlobalVars/VarDataInfo/BaseInfo"):
                    rows.append("    ".join(item.findtext(tag,"") for tag in ("VarName","VarType","VarMap","VarComment")))
                return "\n".join(rows)
            if elem.tag in ("UserStructTypeTable","STResultCode") and (elem.findtext("TextOfTextEditor") or elem.text or "").strip():
                return elem.findtext("TextOfTextEditor") or elem.text
            return ET.tostring(elem, encoding="unicode")
        data = self._data[node.member]
        if not data:
            return "空成员（0 字节）"
        try:
            text = data.decode("utf-8-sig")
            if all(ord(c) >= 32 or c in "\r\t\n" for c in text):
                return text
        except UnicodeDecodeError:
            pass
        lines = [f"{node.member}   {len(data):,} 字节（前 4096 字节预览）", ""]
        for offset in range(0, min(len(data), 4096), 16):
            lines.append(f"{offset:08X}    " + data[offset:offset+16].hex(" "))
        return "\n".join(lines)

    def search(self, query, limit=200):
        term = query.strip().casefold()
        if not term:
            return []
        matches = []
        for node in self.nodes:
            if not node.member:
                continue
            if (term in node.title.casefold() or term in node.member.casefold()
                    or term in self.detail(node.id).casefold()):
                matches.append(node)
                if len(matches) >= limit:
                    break
        return matches
