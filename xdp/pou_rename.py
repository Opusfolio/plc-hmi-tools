"""Rename native ST FB types while preserving the names of their instances."""

from copy import deepcopy
import json
import re


def _edit_text(node, new_text, changes):
    if node.text != new_text:
        replacement = deepcopy(node)
        replacement.text = new_text
        changes[node] = replacement


def rename_pous(archive, get, plc, payload):
    if payload.tag != "RenamePOUs" or not len(payload):
        raise ValueError("重命名清单为空或格式错误。")
    mapping = {}
    for item in payload:
        before, after = item.get("old", ""), item.get("new", "")
        if (item.tag != "POU" or set(item.attrib) != {"old", "new"} or len(item)
                or not before.isidentifier() or not after.isidentifier()
                or before.casefold() == after.casefold() or before.casefold() in mapping):
            raise ValueError("POU 重命名需要唯一旧名和有效的新名称。")
        mapping[before.casefold()] = after
    if len({name.casefold() for name in mapping.values()}) != len(mapping):
        raise ValueError("POU 新名称重复。")

    _, pous, pou_changes = get(plc + "/poulist.xmd")
    _, gvts, gvt_changes = get(plc + "/globalvartablelist.xmd")
    _, types, type_changes = get(plc + "/usertypelist.xmd")
    blocks = pous.findall("STPOUList/POUInfo")
    current = {p.findtext("Name", "").casefold(): p for p in blocks}
    if any(name not in current or current[name].findtext("Type") != "FunctionBlock"
           or current[name].findtext("Language") != "ST"
           or current[name].findtext("EncryptInfo/IsEncrypt") != "false" for name in mapping):
        raise ValueError("只支持重命名现有未加密 ST 功能块。")
    occupied = {n.text.casefold() for n in pous.iter("Name") if n.text}
    occupied.update(n.text.casefold() for n in gvts.iter("VarName") if n.text)
    occupied.update(n.text.casefold() for n in types.iter("TypeName") if n.text)
    if occupied.intersection(name.casefold() for name in mapping.values()):
        raise ValueError("新的 POU 名称与现有名称冲突。")

    def rename_type(value):
        match = re.fullmatch(r"(\w+)((?:\[\d+\])?\*?)", value or "")
        if match and match[1].casefold() in mapping:
            return mapping[match[1].casefold()] + match[2]
        return value

    source_tokens = re.compile(r"//[^\n]*|\(\*[\s\S]*?\*\)|'(?:\$[\s\S]|[^'])*'|\w+")
    comment_names = re.compile(r"(?<![A-Za-z0-9_])(?:"
                               + "|".join(re.escape(name) for name in sorted(mapping, key=len, reverse=True))
                               + r")(?![A-Za-z0-9_])", re.I)

    def update_comment(text):
        return comment_names.sub(lambda match: mapping.get(match[0].casefold(), match[0]), text)

    def update_body_or_declaration(text, *, declaration=False):
        def token(match):
            word = match[0]
            if word.startswith(("//", "(*")):
                return update_comment(word)
            if word.casefold() in mapping:
                if not declaration:
                    raise ValueError("ST 正文有旧类型词元，需先确认其语义后再重命名：" + word)
                line = text[text.rfind("\n", 0, match.start()) + 1:match.start()]
                if not re.fullmatch(
                        r"\s*(?:FUNCTION_BLOCK\s+|\w+\s*:\s*(?:ARRAY\s*\[[^\]]+\]\s+OF\s+|POINTER\s+TO\s+)?)",
                        line, re.I):
                    raise ValueError("旧名称不在已支持的 ST 类型声明位置：" + word)
                return mapping[word.casefold()]
            return word
        return source_tokens.sub(token, text)

    source_changes = {}
    for block in blocks:
        previous = block.findtext("Name", "")
        after = mapping.get(previous.casefold(), previous)
        revised = deepcopy(block)
        revised.find("Name").text = after
        changed_type = False
        for base in revised.findall("ParamVars/VarDataInfo/BaseInfo"):
            node = base.find("VarType")
            if node is None or rename_type(node.text) == node.text:
                continue
            if base.findtext("VarValue"):
                raise ValueError("局部实例含未支持的声明镜像：" + base.findtext("VarName", ""))
            changed_type = True
            node.text = rename_type(node.text)
        for node in revised.iter("CompleteName"):
            qualifier, dot, rest = (node.text or "").partition(".")
            if dot and qualifier.casefold() == previous.casefold() and previous != after:
                node.text = after + dot + rest
        body = revised.find("SourceCode")
        if body is not None and body.text:
            body.text = update_body_or_declaration(body.text)
        declaration = revised.find("STResultCode")
        if declaration is not None and declaration.text:
            declaration.text = update_body_or_declaration(declaration.text, declaration=True)
        for node in revised.findall("ExtendInfo/Comment"):
            if node.text:
                node.text = update_comment(node.text)
        code = revised.find("ResultCode")
        if code is not None and (previous != after or changed_type):
            code.text = None
        if previous != after or (body is not None and body.text != block.findtext("SourceCode")):
            if previous != after:
                source_changes[plc + "/" + previous] = None
            source_changes[plc + "/" + after] = revised.findtext("SourceCode", "")
        if previous != after or changed_type or source_changes.get(plc + "/" + after) is not None:
            pou_changes[block] = revised

    for base in gvts.findall("GlobalVarTableList/GVT/GlobalVars/VarDataInfo/BaseInfo"):
        data_type = base.find("VarType")
        if data_type is None or rename_type(data_type.text) == data_type.text:
            continue
        record = deepcopy(base)
        updated = rename_type(data_type.text)
        record.find("VarType").text = updated
        cache = record.find("VarAnonMapAddr")
        if cache is not None:
            record.remove(cache)
        stored = record.find("VarValue")
        if stored is not None and stored.text:
            value = json.loads(stored.text)
            if value.get("DataType") != data_type.text or value.get("Childs"):
                raise ValueError("全局实例的镜像类型或子记录不受支持：" + base.findtext("VarName", ""))
            value["DataType"] = updated
            stored.text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        gvt_changes[base] = record
    for node in gvts.findall("GlobalVarTableList/GVT/TextOfTextEditor"):
        if node.text:
            _edit_text(node, update_body_or_declaration(node.text, declaration=True), gvt_changes)
    for node in types.iter("TypeComment"):
        if node.text:
            _edit_text(node, update_comment(node.text), type_changes)
    for node in types.iter("TextOfTextEditor"):
        if node.text:
            _edit_text(node, update_body_or_declaration(node.text, declaration=True), type_changes)
    if any(rename_type(node.text) != node.text for node in types.iter("MemberType")):
        raise ValueError("用户类型中存在需要另行确认的 POU 类型成员。")

    folder_member = plc + "/gloalfolderlist.xmd"
    if folder_member in archive.namelist():
        _, folders, folder_changes = get(folder_member)
        for node in folders.findall(".//ChildPOUs/string"):
            if node.text:
                _edit_text(node, mapping.get(node.text.casefold(), node.text), folder_changes)
    return source_changes
