"""XDPPro 3.8.2_20261106 instruction reference and offline occurrence search."""
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path

from catalog import Catalog
from ladder_view import WIRE_SHAPES
from st_calls import code_tokens as _st_tokens, st_matches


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
        for pin in record.get("pins", []):
            for variant in member_db["types"][key]:
                for member in variant["members"]:
                    if member["name"] == pin["name"]:
                        pin.setdefault("observed_types", []).append(dict(
                            type=member["type"], exports=len(variant["source_hashes"]),
                            source="原厂 HMI_Label 实例成员，文件摘要见 observed_instance_members"))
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
        "工具能读": "可检索已解析 LD 单元的完整指令和有序操作数，ST 可区分声明、注释、字符串和调用，按实例或类型查行列和有序实参。",
        "工具能写": " ".join(write) or "尚未验证此条目的专用工程写入。",
        "已用样本验证": dict(工程集去重数=sample_db["distinct_projects"],**observed)
                      if observed else "本次实样扫描未命中本名称"}
    if "pin_declaration" in record:
        declaration = record["pin_declaration"]
        capabilities = record["capabilities"]
        capabilities["厂家支持"] = (
            f"{declaration['library']} {declaration['library_version']} 已查到公开声明，"
            "适用 CPU 和固件见 models。")
        capabilities["工具能写"] = "既有 ST 正文可按工程与块 SHA256 核对后整块替换。库声明只读。"
        capabilities["已用样本验证"] = dict(
            工程集去重数=sample_db["distinct_projects"], **observed,
            公开声明核实行数=len(record["pins"]), 依据截图=declaration["screenshot"])
        if not observed:
            capabilities["已用样本验证"]["工程命中"] = "本次实样扫描未命中本名称"
    record["manual_sections"] = [dict(data["sections"][section],
                                      manual=data["manuals"][section.split(":")[0]])
                                 for section in record.get("sections", [])]
    if record.get("lad_signatures"):
        record["trigger_type_note"]="lad_signatures 的 trigger 为编辑器给各编码保存的 TriggerType 属性。指令的实际执行条件和持续行为见 execution 及厂家规格表。"
    return {"vendor_software": VENDOR_VERSION, "mnemonic": key, **record}


def _ladders(catalog, block):
    """Keep every source module, folding its identical main-entry mirror."""
    drawings = []
    module_records = set()
    for n in catalog.nodes:
        if n.parent not in ("programs", "entry") or not n.member:
            continue
        if block is not None and block != n.id:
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
        yield n, ladder, plc


def wire_occurrences(project, code, block=None):
    catalog = Catalog(project, programs_only=True)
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


def occurrences_many(project, names, block=None, *, calls_only=False, instance=None):
    """Search multiple terms with a single per-snapshot parse and LAD decode."""
    matches = {name.strip().upper(): [] for name in names}
    if not matches or "" in matches:
        raise ValueError("请输入完整助记符或 ST 标识符。")
    if instance is not None:
        instance = instance.strip()
        if not instance:
            raise ValueError("实例名不能为空。")
        calls_only = True
    catalog = Catalog(project, programs_only=True)
    block_keys = {n.id: n.block for n in catalog.nodes
                  if n.parent in ("programs", "entry") and n.member}
    if block is not None and block not in block_keys and block not in {b.key for b in project.blocks}:
        raise ValueError("指定程序块不存在，请从本工程 --blocks 结果复制 id 或 ST 的 block。")
    selected = block_keys.get(block) or block
    if project.blocks and (block is None or selected in {b.key for b in project.blocks}):
        st_matches(catalog, selected, matches, calls_only, instance)
    skipped = []
    if not calls_only:
        for node, ladder, plc in _ladders(catalog, block):
            if ladder.unparsed:
                skipped.append(dict(block_id=node.id, unparsed_rows=ladder.unparsed))
            for cell in ladder.instructions:
                # Preserve empty tab-separated positions in XDPPro's saved operands.
                slots = cell.text.split("\t")
                key = slots[0].strip().upper()
                if key in matches:
                    matches[key].append(dict(language="LD", kind="梯形图指令", plc=plc,
                                             block_id=node.id, block=node.title, row=cell.row,
                                             column=cell.col, mnemonic=slots[0], operands=slots[1:],
                                             raw=cell.text, code=cell.code, flags=cell.flags))
    result = dict(vendor_software=VENDOR_VERSION, project_software=project.version,
                  models=project.models, source_sha256=project.sha256, unparsed=skipped,
                  coordinates="LD 行列从 0 开始，ST 正文从 1 开始，声明由 member 和行路径定位。")
    queries = {}
    for key, items in matches.items():
        counts = Counter(item.get("source_kind", "lad") for item in items)
        queries[key] = dict(match_count=len(items), st_call_count=counts["call"],
                            source_counts=dict(counts), matches=items)
    if len(queries) == 1:
        return {**result, **next(iter(queries.values()))}
    return dict(**result, queries=queries)


def occurrences(project, name, block=None, *, calls_only=False, instance=None):
    return occurrences_many(project, [name], block, calls_only=calls_only, instance=instance)
