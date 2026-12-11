"""Move unmapped scalar ST FB instances from a local declaration to a user GVT."""

from copy import deepcopy
import json
import re
from xml.etree import ElementTree as ET


def unique(items, message):
    matches = list(items)
    if len(matches) != 1:
        raise ValueError(message)
    return matches[0]


def append_instances(get, plc, table_name, payload):
    """Append scalar or 0-based FB array declarations to an existing user GVT."""
    if payload.tag != "GlobalInstances" or not len(payload):
        raise ValueError("新增全局实例清单为空或格式错误。")
    _, pou_root, _ = get(plc + "/poulist.xmd")
    types = {p.findtext("Name") for p in pou_root.findall("STPOUList/POUInfo")
             if p.findtext("Type") == "FunctionBlock"}
    _, gvt_root, changes = get(plc + "/globalvartablelist.xmd")
    table = unique((t for t in gvt_root.findall("GlobalVarTableList/GVT")
                    if t.findtext("GVTName") == table_name and t.findtext("GVTClassify") == "GTV_DEFAULT"),
                   "未找到唯一的目标用户变量表。")
    existing = table.find("GlobalVars")
    text = table.find("TextOfTextEditor")
    if existing is None or text is None or table.findtext("NowStatementModel") != "false":
        raise ValueError("目标表需要表格和文本声明记录。")
    declaration = re.fullmatch(r"(\s*VAR_GLOBAL[ \t]*\n(?:(?!^[ \t]*(?:VAR_GLOBAL|END_VAR)\b).)*)(^[ \t]*END_VAR\s*)",
                               text.text or "", re.M | re.S)
    if declaration is None:
        raise ValueError("目标表需要单一普通 VAR_GLOBAL。")
    used = {(v.text or "").casefold() for v in gvt_root.iter("VarName")}
    variables = deepcopy(existing)
    lines = []
    for instance in payload:
        name = instance.get("name", "")
        block_type = instance.get("type", "")
        count = instance.get("count")
        comment = instance.get("comment", "")
        if (instance.tag != "Instance" or set(instance.attrib) - {"name", "type", "count", "comment"}
                or not name.isidentifier() or name.casefold() in used or block_type not in types
                or (count is not None and not re.fullmatch(r"[1-9][0-9]{0,3}", count))
                or "\n" in comment or "\r" in comment
                or re.search(r"(?im)^\s*" + re.escape(name) + r"\s*(?:AT\b|:)", text.text or "")):
            raise ValueError("全局实例名称、类型、注释或数组长度无效：" + name)
        used.add(name.casefold())
        data_type = block_type if count is None else f"{block_type}[{count}]"
        st_type = block_type if count is None else f"ARRAY[0..{int(count) - 1}] OF {block_type}"
        value = dict(DataName=name, DataType=data_type, DataIniValue=" ", Comment=comment, Childs=[])
        record = ET.SubElement(variables, "VarDataInfo")
        base = ET.SubElement(record, "BaseInfo")
        values = {
            "VarName": name, "VarClassify": "VAR_GLOBAL",
            "VarValue": json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            "NetworkPublicity": "false", "VarProperty": "0", "IsSysVar": "false",
            "VarType": data_type, "VarMap": None, "VarComment": comment or None, "IsForbid": "false",
        }
        for key, field in values.items():
            ET.SubElement(base, key).text = field
        if comment:
            lines.append("    //" + comment)
        lines.append(f"    {name} : {st_type};")
    replacement = deepcopy(text)
    replacement.text = declaration[1] + "\n".join(lines) + "\n" + declaration[2]
    changes[existing] = variables
    changes[text] = replacement


def move_instances(get, plc, block_name, payload):
    table_name = payload.findtext("TableName", "")
    names = [e.text or "" for e in payload.findall("Instance")]
    if (payload.tag != "MoveInstances" or len(payload) != 1 + len(names)
            or not names or not table_name.isidentifier()
            or not all(name.isidentifier() for name in names)
            or len({name.casefold() for name in names}) != len(names)):
        raise ValueError("迁移需要目标表和一组唯一的实例名称。")

    _, pou_root, pou_changes = get(plc + "/poulist.xmd")
    blocks = pou_root.findall("STPOUList/POUInfo")
    block = unique((b for b in blocks if b.findtext("Name") == block_name),
                   "未找到唯一的来源 ST 块。")
    if block.findtext("StatementModel") != "false" or block.findtext("EncryptInfo/IsEncrypt") != "false":
        raise ValueError("仅支持未加密、表格声明的来源 ST 块。")
    locals_ = block.find("ParamVars")
    known_types = {b.findtext("Name") for b in blocks if b.findtext("Type") == "FunctionBlock"}

    _, gvt_root, gvt_changes = get(plc + "/globalvartablelist.xmd")
    tables = gvt_root.findall("GlobalVarTableList/GVT")
    table = unique((t for t in tables if t.findtext("GVTName") == table_name
                    and t.findtext("GVTClassify") == "GTV_DEFAULT"),
                   "未找到唯一的目标用户变量表。")
    variables = table.find("GlobalVars")
    text_node = table.find("TextOfTextEditor")
    if locals_ is None or variables is None or text_node is None:
        raise ValueError("工程缺少来源或目标声明记录。")
    declaration = text_node.text or ""
    opening = re.fullmatch(r"\s*VAR_GLOBAL[^\S\n]*\n(.*?)(^[ \t]*END_VAR\s*)", declaration, re.M | re.S)
    if table.findtext("NowStatementModel") != "false" or opening is None:
        raise ValueError("目标表需要单一普通 VAR_GLOBAL 和表格声明。")
    moved_names = {name.casefold() for name in names}
    if any((value.text or "").casefold() in moved_names
           for value in gvt_root.iter("VarName")):
        raise ValueError("迁移实例与现有全局变量重名。")
    if any(re.search(r"(?im)^\s*" + re.escape(name) + r"\s*(?:AT\b|:)", declaration)
           for name in names):
        raise ValueError("迁移实例与目标表文本声明重名。")

    moved = {}
    declaration_lines = []
    for name in names:
        record = unique((item for item in locals_ if item.findtext("BaseInfo/VarName") == name),
                        "未找到唯一的局部实例：" + name)
        base = record.find("BaseInfo")
        data_type = base.findtext("VarType")
        comment = base.findtext("VarComment", "")
        if (base.findtext("VarClassify") != "VAR" or base.findtext("VarProperty") != "0"
                or base.findtext("IsSysVar") != "false" or base.findtext("VarMap")
                or base.findtext("VarValue") or record.findall("Childs/*") or data_type not in known_types
                or "\n" in comment or "\r" in comment):
            raise ValueError("仅支持无初值、无映射的普通 ST FB 实例：" + name)
        copied = deepcopy(base)
        copied.find("VarClassify").text = "VAR_GLOBAL"
        address = copied.find("VarAnonMapAddr")
        if address is not None:
            copied.remove(address)
        value = ET.Element("VarValue")
        value.text = json.dumps(
            dict(DataName=name, DataType=data_type, DataIniValue=" ", Comment=comment, Childs=[]),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        copied.insert(2, value)
        moved[record] = copied
        if comment:
            declaration_lines.append("    //" + comment)
        declaration_lines.append(f"    {name} : {data_type};")

    for record in moved:
        pou_changes[record] = None
    for tag in ("ResultCode", "STResultCode"):
        cached = block.find(tag)
        if cached is not None and cached.text:
            replacement = deepcopy(cached)
            replacement.text = None
            pou_changes[cached] = replacement

    updated = deepcopy(variables)
    main_instances = []
    for record in updated:
        base = record.find("BaseInfo")
        if base.findtext("VarType") == block_name:
            main_instances.append(base.findtext("VarName"))
            address = base.find("VarAnonMapAddr")
            if address is not None:
                base.remove(address)
    for base in moved.values():
        ET.SubElement(updated, "VarDataInfo").append(base)
    gvt_changes[variables] = updated
    text = deepcopy(text_node)
    text.text = declaration[:opening.start(2)] + "\n".join(declaration_lines) + "\n" + opening[2]
    gvt_changes[text_node] = text

    _, monitor, monitor_changes = get(plc + "/freemonilist.xmd")
    for value in monitor.findall(".//NodeInfo/Val"):
        path = (value.text or "").split(".", 2)
        if len(path) > 1 and path[0] in main_instances and path[1] in names:
            replacement = deepcopy(value)
            replacement.text = ".".join(path[1:])
            monitor_changes[value] = replacement
