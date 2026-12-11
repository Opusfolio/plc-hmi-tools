"""XDPPro 3.8.2_20261106 instruction reference and offline occurrence search."""
from bisect import bisect_right
from dataclasses import asdict
import json
from pathlib import Path
import re

from catalog import Catalog
from ladder_view import WIRE_SHAPES


VENDOR_VERSION = "XDPPro 3.8.2_20261106"
DATA = Path(__file__).parent / "reference" / "instructions.json"


def reference(name=None):
    data = json.loads(DATA.read_text(encoding="utf-8"))
    records = data["instructions"]
    if name is None:
        handbook=[n for n,r in records.items() if r["reference_class"]=="厂家手册"]
        editor=[n for n,r in records.items() if r["reference_class"]=="编辑器补充"]
        library=[n for n,r in records.items() if r["reference_class"]=="手册库目录补充"]
        return {"vendor_software": VENDOR_VERSION, "manuals": data["manuals"],
                "count": len(records), "handbook_count": len(handbook), "handbook": handbook,
                "editor_additional_count": len(editor), "editor_additional": editor,
                "handbook_library_name_only_count":len(library),"handbook_library_name_only":library}
    key = name.strip().upper()
    if key not in records:
        raise ValueError(f"指令索引中没有精确匹配 {name!r}，可用 --instructions 查看名称。")
    record = records[key].copy()
    related=record.get("related_lad_mnemonic")
    if related and records[related].get("reference_class")=="厂家手册":
        lad=records[related]
        record["related_lad_usage"]=dict(mnemonic=related,function=lad["function"],models=lad["models"],
                                         sections=lad["sections"],example=lad["example"],
                                         scope="高级运动控制篇 4-5-4 说明 BMC_ 与原指令的对应关系。本栏给出原梯形图的说明、机型和示例，POU 须按独立的库引脚声明接线。")
    member_db=json.loads(DATA.with_name("observed_instance_members.json").read_text(encoding="utf-8"))
    if key in member_db["types"]:
        record["observed_instance_members"]=dict(note=member_db["note"], variants=member_db["types"][key],
                                                 source="工作区厂家 HMI_Label 导出；每组列出对应文件 SHA256。",
                                                 vendor_software=member_db["vendor_software"])
    if "body_name_hits" in record:
        record["body_name_note"]="八本手册可提取文字的逐词检索（含页码）。目录名、参数、错误码及历史拼法单独核对；仅命中同形文字不能判定该 CPU 能执行。"
    sample_db = json.loads(DATA.with_name("sample_coverage.json").read_text(encoding="utf-8"))
    observed=sample_db["observed"].get(key,{})
    write = []
    if key in ("LD","OUT"):
        write.append("已验证在支持的结构中成对追加 LD 内部 BOOL 和 OUT 内部 BOOL。")
    elif record.get("lad_signatures"):
        write.append("梯形图只读，未提供此指令的单元改写。")
    if (record.get("st_signatures") or record.get("st_template") or record.get("pou_signatures")
            or ("pins" in record and "pin_source" not in record)
            or "ST" in record.get("languages",[]) or key.startswith("TO_") or "_TO_" in key):
        write.append("ST 可通过带源块 SHA256 的整块正文替换写入。该指令的类型及目标 CPU 仍需厂家编译核对。")
    record["capabilities"]={
        "厂家支持": "按本条手册、CPU、固件及调用形式核对" if record.get("sections") else "随装编辑器收录；八个目标系列的适用性待手册核实",
        "工具能读": "可检索已解析 LD 单元的完整指令和有序操作数，ST 可查标识符候选、块名和行列。",
        "工具能写": " ".join(write) or "尚未验证此条目的专用工程写入。",
        "已用样本验证": dict(工程集去重数=sample_db["distinct_projects"],**observed)
                      if observed else "本次实样扫描未命中本名称"}
    record["manual_sections"] = [dict(data["sections"][section],
                                      manual=data["manuals"][section.split(":")[0]])
                                 for section in record.get("sections", [])]
    if record.get("lad_signatures"):
        record["trigger_type_note"]="lad_signatures 的 trigger 为编辑器给各编码保存的 TriggerType 属性。指令的实际执行条件和持续行为见 execution 及厂家规格表。"
    return {"vendor_software": VENDOR_VERSION, "mnemonic": key, **record}


_ST_TOKEN = re.compile(r"//[^\r\n]*|\(\*|\*\)|'(?:\$[\s\S]|''|[^'])*'|"
                       r'"(?:\$[\s\S]|""|[^"])*"|[^\W\d]\w*|:=|<>|<=|>=|\*\*|[+\-*/=<>&^(]', re.UNICODE)


def _st_tokens(source):
    """Keep offsets; a quote or // inside a nested block comment is just text."""
    pos = 0
    while token := _ST_TOKEN.search(source, pos):
        value = token.group()
        pos = token.end()
        if value == "(*":
            depth = 1
            for marker in re.finditer(r"\(\*|\*\)", source[pos:]):
                depth += 1 if marker.group() == "(*" else -1
                if depth == 0:
                    pos += marker.end()
                    break
            else:
                return
        elif value not in ("*)",) and not value.startswith(("//","'",'"')):
            yield token.start(), "()" if value=="(" else value


def _ladders(catalog, block):
    """Keep every source module, folding its identical main-entry mirror."""
    drawings = []
    module_records = set()
    for n in catalog.nodes:
        if n.parent not in ("programs", "entry") or not n.member:
            continue
        ladder = catalog.ladder(n.id)
        if ladder is None:
            continue
        plc = n.member.split("/")[0]
        fingerprint = (plc, ladder.instructions, ladder.wires, ladder.unparsed)
        drawings.append((n, ladder, plc, fingerprint))
        if n.parent == "programs":
            module_records.add(fingerprint)
    for n, ladder, plc, fingerprint in drawings:
        if n.parent == "entry" and not block and fingerprint in module_records:
            continue
        if block is not None and block != n.id:
            continue
        yield n, ladder, plc


def wire_occurrences(project, code, block=None):
    catalog = Catalog(project)
    if block is not None and (block not in catalog.by_id or catalog.ladder(block) is None):
        raise ValueError("请从本工程 --blocks 复制可读梯形图的 id。")
    matches = []
    unparsed = []
    for node, ladder, plc in _ladders(catalog, block):
        if ladder.unparsed:
            unparsed.append(dict(block_id=node.id, unparsed_rows=ladder.unparsed))
        for cell in ladder.wires:
            if cell.code == code:
                matches.append(dict(plc=plc, block_id=node.id, block=node.title,
                                    row=cell.row, column=cell.col, code=cell.code))
    return dict(vendor_software=VENDOR_VERSION, project_software=project.version,
                source_sha256=project.sha256, models=project.models, wire_code=code,
                geometry=asdict(WIRE_SHAPES[code]) if code in WIRE_SHAPES else None,
                vertical_anchor="单元左边缘" if code in WIRE_SHAPES and
                    (WIRE_SHAPES[code].up or WIRE_SHAPES[code].down) else None,
                coordinates="行列为零起始的工程源单元。", match_count=len(matches),
                matches=matches, unparsed=unparsed)


def occurrences(project, name, block=None):
    """Exact LAD mnemonic and ST identifier candidates; source is never executed."""
    key = name.strip().upper()
    if not key:
        raise ValueError("请输入完整助记符或 ST 标识符。")
    catalog = Catalog(project)
    matches = []
    skipped = []
    block_keys = {node.id: node.block for node in catalog.nodes
                  if node.parent in ("programs","entry") and node.member}
    if block is not None and block not in block_keys and block not in {b.key for b in project.blocks}:
        raise ValueError("指定程序块不存在，请从本工程 --blocks 结果复制 id 或 ST 的 block。")
    selected_st = block_keys.get(block) or block
    for b in project.blocks:
        if block is not None and selected_st != b.key:
            continue
        starts = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", b.source))]
        lines = b.source.splitlines()
        for pos, value in _st_tokens(b.source):
            if value.upper() == key:
                line = bisect_right(starts, pos)
                kind = "标识符候选" if value[0].isalnum() or value[0]=="_" else "操作符候选"
                matches.append(dict(language="ST", kind=kind, block=b.key,
                                    block_sha256=b.source_sha256, line=line,
                                    column=pos-starts[line-1]+1, text=lines[line-1]))
    for n, ladder, plc in _ladders(catalog, block):
        if ladder.unparsed:
            skipped.append({"block_id": n.id, "unparsed_rows": ladder.unparsed})
        for cell in ladder.instructions:
            # XDP saves logical operand slots separated by tabs. Keep empty slots.
            slots = cell.text.split("\t")
            if slots[0].strip().upper() != key:
                continue
            matches.append(dict(language="LD", kind="梯形图指令", plc=plc, block_id=n.id,
                                block=n.title, row=cell.row, column=cell.col,
                                mnemonic=slots[0], operands=slots[1:], raw=cell.text,
                                code=cell.code, flags=cell.flags))
    return dict(vendor_software=VENDOR_VERSION, project_software=project.version,
                models=project.models, source_sha256=project.sha256,
                match_count=len(matches), matches=matches, unparsed=skipped,
                coordinates="LD 行列从 0 开始，ST 行列从 1 开始。ST 为词法候选，需核对实例声明和调用语境。")
