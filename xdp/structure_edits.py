"""Structured additions for XDPPro file version 5, using the vendor's XML records."""

import json
import re
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape


class Document:
    """Keep untouched XML bytes, including unrelated vendor extensions."""
    def __init__(self, data):
        self.original = data
        self.root = ET.fromstring(data)
        self.edits = {}

    def set_text(self, element, value):
        element.text = value
        self.edits[element] = ("text", escape(value))

    def append(self, element, child):
        element.append(child)
        before = self.edits.get(element, ("append", []))[1]
        self.edits[element] = ("append", before + [child])

    def render(self):
        # Use original preorder to match byte intervals even after inserting children.
        original = ET.fromstring(self.original)
        targets = {}
        def map_nodes(old, new):
            if new in self.edits:
                mode, payload = self.edits[new]
                targets[old] = (mode, "".join(ET.tostring(c, encoding="unicode") for c in payload)
                                if mode == "append" else payload)
            for left, right in zip(old, new):
                map_nodes(left, right)
        map_nodes(original, self.root)
        parser = expat.ParserCreate()
        elements = iter(original.iter())
        stack, patches = [], []
        def start(tag, attrs):
            stack.append((next(elements), parser.CurrentByteIndex))
        def end(tag):
            element, offset = stack.pop()
            if element not in targets:
                return
            mode, payload = targets[element]
            opening = re.compile(rb'''<[\w:.-]+(?:\s+[\w:.-]+=(?:"[^"]*"|'[^']*'))*\s*(/?)>''').match(self.original, offset)
            if opening is None:
                raise ValueError(f"暂不支持此 {tag} 节点的编码格式。")
            value = payload.encode("utf-8")
            if opening.group(1):
                patches.append((offset, opening.end(), b"<"+tag.encode()+b">"+value+b"</"+tag.encode()+b">"))
            else:
                stop = parser.CurrentByteIndex
                patches.append((opening.end() if mode == "text" else stop, stop, value))
        parser.StartElementHandler, parser.EndElementHandler = start, end
        parser.Parse(self.original, True)
        data = self.original
        for start, end, value in sorted(patches, reverse=True):
            data = data[:start] + value + data[end:]
        if ET.tostring(ET.fromstring(data)) != ET.tostring(self.root):
            raise ValueError("新增对象的 XML 结构回读失败。")
        return data


_RESERVED = set("""TRUE FALSE IF THEN ELSE ELSIF END_IF CASE OF END_CASE FOR TO BY DO END_FOR
WHILE END_WHILE REPEAT UNTIL END_REPEAT RETURN EXIT PROGRAM END_PROGRAM FUNCTION END_FUNCTION
FUNCTION_BLOCK END_FUNCTION_BLOCK TYPE END_TYPE VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_TEMP
VAR_GLOBAL END_VAR BOOL BIT WORD DWORD INT DINT REAL ARRAY STRUCT END_STRUCT AT RETAIN
CONSTANT AND OR NOT XOR MOD BYTE SINT USINT UINT UDINT LINT ULINT LREAL TIME DATE STRING""".split())


def check_item(item, keys):
    if not isinstance(item, dict) or set(item) - keys - {"plc"} or not all(
        isinstance(v, str) for v in item.values()
    ):
        raise ValueError("新增对象的清单字段或数据类型错误。")


def add_bool(doc, item, other_names):
    check_item(item, {"table", "name", "comment", "map"})
    address = item.get("map", "")
    if "map" in item and not re.fullmatch(r"[XY](?:0|[1-7][0-7]*)", address):
        raise ValueError("IO 映射需为 X/Y 八进制点位地址。")
    if address and any(v.text == address for v in doc.root.iter("VarMap")):
        raise ValueError(f"IO 地址重复：{address}")
    typ = "BIT" if address else "BOOL"
    name = item.get("name", "")
    if (not name.isidentifier() or len(name)>64 or name.upper() in _RESERVED or
        re.fullmatch(r"(H?[XYMDSTC]|[A-Z]*[XYMDSTC])\d+", name, re.I)):
        raise ValueError(f"无效的变量名：{name}")
    used = {n.text.casefold() for n in doc.root.iter("VarName") if n.text}
    if name.casefold() in used | other_names:
        raise ValueError(f"变量名与现有声明冲突：{name}")
    tables = [t for t in doc.root.findall("GlobalVarTableList/GVT")
              if t.findtext("GVTName") == item.get("table") and t.findtext("GVTClassify")=="GTV_DEFAULT"]
    if not tables and address:
        table_name = item.get("table", "")
        if not table_name.isidentifier() or len(table_name)>64 or any(
            (t.findtext("GVTName") or "").casefold() == table_name.casefold()
            for t in doc.root.findall("GlobalVarTableList/GVT")
        ):
            raise ValueError("新 IO 变量表名称无效或重名。")
        container = doc.root.find("GlobalVarTableList")
        if container is None:
            raise ValueError("未找到 GlobalVarTableList。")
        table = ET.Element("GVT")
        for key, value in (("GVTName",table_name),("GVTClassify","GTV_DEFAULT"),
                           ("SYSGVTClassify","None"),("TextOfTextEditor",None),
                           ("NowStatementModel","false"),("GlobalVars",None),
                           ("isSelectedRang","false")):
            ET.SubElement(table,key).text = value
        doc.append(container,table)
        tables = [table]
    if len(tables)!=1:
        raise ValueError("需指定唯一的用户全局变量表。")
    table = tables[0]
    values = table.find("GlobalVars")
    if values is None:
        raise ValueError("未找到 GlobalVars。")
    comment = item.get("comment", "")
    if any(c in comment for c in "\r\n"):
        raise ValueError("变量注释需为单行。")
    declaration = table.find("TextOfTextEditor")
    if declaration is not None and (declaration.text or "").strip():
        text = declaration.text or ""
        # Insert only in a plain VAR_GLOBAL section, never in RETAIN or CONSTANT.
        sections = list(re.finditer(r"(?im)^\s*VAR_GLOBAL[ \t]*\n(?:(?!^[ \t]*(?:END_VAR|VAR_GLOBAL)\b)[\s\S])*?^(?P<end>[ \t]*END_VAR\b)",text))
        if not sections:
            raise ValueError("没有可添加普通变量的 VAR_GLOBAL 声明区。")
        pos = sections[0].start("end")
        mapping = f" AT &{address}" if address else ""
        doc.set_text(declaration,text[:pos]+f"    {name}{mapping} : {typ};"+(" // "+comment if comment else "")+"\n"+text[pos:])
    entry = ET.Element("VarDataInfo")
    base = ET.SubElement(entry,"BaseInfo")
    info = {"DataName":name,"DataType":typ,"DataIniValue":" ","Comment":comment,"Childs":None}
    for key, value in (("VarName",name),("VarClassify","VAR_GLOBAL"),
                       ("VarValue",json.dumps(info,ensure_ascii=False,separators=(",",":"))),
                       ("NetworkPublicity","false"),("VarProperty","0"),("IsSysVar","false"),
                       ("VarType",typ),("VarMap",address or None),("VarComment",comment or None),("IsForbid","false")):
        ET.SubElement(base,key).text = value
    doc.append(values,entry)


def append_network(module_doc, main_doc, globals_doc, item):
    check_item(item, {"block", "contact", "coil"})
    modules = module_doc.root.findall("LadModuleInfos/LadModuleInfo")
    if len(modules)!=1 or modules[0].findtext("Caption") != item.get("block"):
        raise ValueError("追加网络需要指定包含单个镜像主梯形图的模块名称。")
    contact, coil = item.get("contact"), item.get("coil")
    variables = [v for v in globals_doc.root.findall(".//GlobalVars/VarDataInfo/BaseInfo")
                 if v.findtext("VarType")=="BOOL" and not v.findtext("VarMap") and
                 v.findtext("IsSysVar")=="false" and v.findtext("VarProperty")=="0" and
                 v.findtext("IsForbid")=="false"]
    for symbol in (contact,coil):
        if not symbol or not symbol.isidentifier() or sum(v.findtext("VarName")==symbol for v in variables)!=1:
            raise ValueError("触点和线圈需使用已有的无显式地址内部 BOOL。")
    fields = ("CompressLines","CompressLadNodes")
    nodes = []
    for owner in (modules[0],main_doc.root):
        node = owner.find("LadNodes")
        if (node is None or owner.findtext("LadNodes_InstList") != "true" or
            len(owner.findall("ColumnSize/int"))!=12 or owner.findtext("InstList") or
            any(node.find(f) is None for f in fields)):
            raise ValueError("无法识别该模块的 12 列梯形图格式。")
        nodes.append(node)
    for child in nodes[0]:
        other = nodes[1].find(child.tag)
        if other is None or [e.text.strip() if e.text else "" for e in child.iter()] != [
            e.text.strip() if e.text else "" for e in other.iter()]:
            raise ValueError("梯形图两份记录不一致。")
    rows = set()
    for field in fields:
        for line in nodes[0].findtext(field,"").splitlines():
            if not line.strip():
                continue
            match=re.fullmatch(r"(\d+):.*",line)
            if not match:
                raise ValueError("无法识别梯形图行号。")
            rows.add(int(match[1]))
    source = nodes[0].findtext("CompressLadNodes","")
    if re.search(r",\d+,(?:END|FEND|SRET|IRET|JMP|CJ|SBR|CALLP)(?=[\t,])",source,re.I):
        raise ValueError("当前程序含跳转或结束指令，无法自动确定网络追加位置。")
    if re.search(r"(?:OUT|SET|RST)\t"+re.escape(coil)+r"(?=[,\t])",source,re.I):
        raise ValueError("该线圈在梯形图中已有写入指令。")
    row = max(rows, default=-1)+1
    # These are the 12-column LD / OUT encodings found in the vendor samples.
    additions = (",".join(f"{col},10" for col in range(1,11))+",",
                 f"0,0,2,LD\t{contact},11,0,22,OUT\t{coil},")
    for doc,node in zip((module_doc,main_doc),nodes):
        for key,suffix in zip(fields,additions):
            elem=node.find(key)
            doc.set_text(elem,(elem.text or "").rstrip("\n")+f"\n{row}:{suffix}")


def add_local(doc, item, known_types):
    check_item(item, {'block','name','type','scope','comment'})
    name=item.get('name','')
    typ=item.get('type','')
    scope=item.get('scope','VAR')
    if (not name.isidentifier() or len(name)>64 or name.upper() in _RESERVED or
        typ not in known_types or scope not in ('VAR','VAR_INPUT','VAR_OUTPUT','VAR_IN_OUT')):
        raise ValueError('无效的局部变量名称、类型或声明区。')
    blocks=[b for b in doc.root.findall('STPOUList/POUInfo') if b.findtext('Name')==item.get('block')]
    if len(blocks)!=1 or blocks[0].findtext('EncryptInfo/IsEncrypt')!='false':
        raise ValueError('需唯一的未加密 ST 块。')
    block=blocks[0]
    variables=block.find('ParamVars')
    if variables is None or block.findtext('StatementModel')!='false':
        raise ValueError('新增局部变量需表格声明模式。')
    if any((b.findtext('VarName') or '').casefold()==name.casefold()
           for b in variables.findall('VarDataInfo/BaseInfo')):
        raise ValueError('局部变量重名：'+name)
    comment=item.get('comment','')
    if any(c in comment for c in '\r\n'):
        raise ValueError('局部变量注释需为单行。')
    record=ET.Element('VarDataInfo')
    base=ET.SubElement(record,'BaseInfo')
    for key,value in (('VarName',name),('VarClassify',scope),('NetworkPublicity','false'),
                      ('VarProperty','0'),('IsSysVar','false'),('VarType',typ),
                      ('VarMap',None),('VarComment',comment or None),('IsForbid','false')):
        ET.SubElement(base,key).text=value
    ET.SubElement(record,'Childs')
    doc.append(variables,record)
    for tag in ('ResultCode','STResultCode'):
        element=block.find(tag)
        if element is not None:
            doc.set_text(element,'')


def apply_structure(archive, intended, globals, lad, locals=()):
    if ET.fromstring(archive.read("prjinfo.xmd")).findtext("FileVersion")!="5":
        raise ValueError("新增变量和梯形图网络目前支持文件版本 5。")
    plcs = [name.split("/")[0] for name in archive.namelist()
            if re.fullmatch(r"plc\d+/globalvartablelist\.xmd",name)]
    docs = {}
    def get(plc, file):
        name = plc+"/"+file+".xmd"
        if name not in docs:
            docs[name] = Document(intended[name] if name in intended else archive.read(name))
        return docs[name]
    def plc_for(item):
        if not isinstance(item,dict):
            raise ValueError("每个新增对象都需为 JSON 对象。")
        plc = item.get("plc", plcs[0] if len(plcs)==1 else None)
        if plc not in plcs:
            raise ValueError("请使用 plc 指定 PLC，例如 plc1。")
        return plc
    for item in globals:
        plc = plc_for(item)
        names = {n.text.casefold() for n in get(plc,"poulist").root.findall(".//POUInfo/Name") if n.text}
        types = get(plc,"usertypelist").root
        names.update(n.text.casefold() for n in types.iter() if n.tag in ("TypeName","Name") and n.text)
        add_bool(get(plc,"globalvartablelist"),item,names)
    for item in locals:
        plc=plc_for(item)
        pou=get(plc,'poulist')
        known_types=set('BIT BOOL SINT USINT INT UINT DINT UDINT LINT ULINT REAL LREAL BYTE WORD DWORD LWORD'.split())
        known_types.update(n.text for n in pou.root.findall('.//POUInfo/Name') if n.text)
        known_types.update(n.text for n in get(plc,'usertypelist').root.iter('TypeName') if n.text)
        add_local(pou,item,known_types)
    for item in lad:
        plc = plc_for(item)
        append_network(get(plc,"ladmodules"),get(plc,"ladnodes_instlist"),
                       get(plc,"globalvartablelist"),item)
    for name, doc in docs.items():
        if doc.edits:
            intended[name] = doc.render()
