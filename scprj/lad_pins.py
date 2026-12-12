"""Bind stored scalar FB pins without changing the native LAD connection graph."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
import re

from format_reader import read_string
from instructions import reference


INTEGER_BITS = {"SINT":8,"INT":16,"DINT":32,"LINT":64,"USINT":8,"UINT":16,"UDINT":32,"ULINT":64,
                "BYTE":8,"WORD":16,"DWORD":32,"LWORD":64}
SCALARS = set(INTEGER_BITS) | {"BOOL", "REAL", "LREAL", "TIME"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def one(items, message):
    matches = list(items)
    check(len(matches)==1, f"{message} 匹配 {len(matches)} 项，需要唯一目标。")
    return matches[0]


def requests(changes):
    fields = {"block", "expected_block_sha256", "network", "node", "instruction", "instance",
              "direction", "pin", "expected", "value"}
    items = changes.get("lad_pins", [])
    check(isinstance(items,list), "lad_pins 必须是数组。")
    for q in items:
        check(isinstance(q,dict) and set(q)==fields, "lad_pins 字段不完整或含未知字段。")
        for k in ("network","node"):
            check(type(q[k]) is int and q[k]>0, f"lad_pins.{k} 必须为正整数。")
        for k in fields - {"network","node"}:
            v = q[k]
            check(isinstance(v,str) and v.strip()==v and not re.search(r"[\r\n\x00]",v)
                  and (k=="expected" or v), f"lad_pins.{k} 须为单行文本。")
        check(q["direction"] in ("inputs","outputs"), "direction 只能为 inputs 或 outputs。")
        check(re.fullmatch(r"[0-9a-fA-F]{64}", q["expected_block_sha256"]), "LAD 块 SHA256 无效。")
        check(q["expected"]!=q["value"], "LAD 引脚的新值须与原值不同。")
    return items


def locate(project, q):
    block = one((b for b in project.programs if b["name"]==q["block"] and b["status"]=="ld_networks"), "LAD 块")
    net = one((n for n in block["networks"] if n["number"]==q["network"]), "LAD 网络")
    graph = net["layout"]
    check(graph is not None, "LAD 网络结构未完全识别。")
    node = one((n for n in graph["nodes"] if n["id"]==q["node"] and n["type"]=="call"
                and n["name"]==q["instruction"] and n["instance"]==q["instance"]), "调用节点、指令和实例")
    pin = one((p for p in node[q["direction"]] if p["name"]==q["pin"]), "指定方向的引脚")
    return block, graph, node, pin


def terminal_output(graph, node):
    edges = graph["edges"]
    destinations = [e["to"] for e in edges if e["from"]==node["id"]]
    # Native edges identify the node but do not encode a named FB pin. A terminal
    # junction with no consumers cannot carry a value to another operator.
    if not destinations:
        return True
    if len(destinations)!=1:
        return False
    target = destinations[0]
    return (any(n["id"]==target and n["type"]=="junction" for n in graph["nodes"])
            and not any(e["from"]==target for e in edges)
            and sum(e["to"]==target for e in edges)==1)


def literal_type_ok(value, typ):
    value = value.upper()
    if typ=="TIME":
        m = re.fullmatch(r"(?:T|TIME)#(\d+(?:\.\d+)?)(MS|US|NS|D|H|M|S)", value)
        if not m:
            return False
        ns = {"D":86400000000000,"H":3600000000000,"M":60000000000,"S":1000000000,
              "MS":1000000,"US":1000,"NS":1}
        duration = Decimal(m[1]) * ns[m[2]]
        return duration==duration.to_integral_value() and duration <= (1<<63)-1
    if value.startswith(typ+"#"):
        value = value[len(typ)+1:]
    if typ=="BOOL":
        return value in ("TRUE","FALSE","0","1")
    if typ in INTEGER_BITS:
        if not re.fullmatch(r"[+-]?\d+(?:_\d+)*", value):
            return False
        bits = INTEGER_BITS[typ]
        signed = typ in ("SINT","INT","DINT","LINT")
        return -(1<<(bits-1))*signed <= int(value) < 1<<(bits-int(signed))
    if typ in ("REAL","LREAL") and re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:E[+-]?\d+)?", value):
        return Decimal(value).copy_abs() <= Decimal("3.4028234663852886e38" if typ=="REAL" else "1.7976931348623157e308")
    return False


@lru_cache(maxsize=1)
def definitions():
    return {r["name"].casefold():r for r in reference()["instructions"] if r["kind"]=="FB"}


def default_supported(node, pin, fb, meta, metadata, incoming):
    """Only the M511S CamIn layout with an independent EN wire has native controls."""
    if (metadata.get("archive_version") != "2.5.0.1859" or metadata.get("cpu_model") != "M511S"
            or node["name"] != "MC_CamIn" or pin["name"] != "MasterAbsolute"
            or meta.get("default") != "FALSE" or meta["types"] != ["BOOL"]
            or incoming != 1 or node["inputs"][0]["operand"] != "???"
            or node["flags"] != [0, 1, 1] or node["signature"] != [0, 0]):
        return False
    for direction, enable, role, flag in (("inputs", "EN", "输入", 0), ("outputs", "ENO", "输出", 1)):
        expected = [enable] + [p["name"] for p in fb["pins"] if p["role"] == role]
        if [(p["name"], p["flag"]) for p in node[direction]] != [(name, flag) for name in expected]:
            return False
    return True


def interface(graph, node, pin, direction, declarations, metadata=None):
    output = direction=="outputs"
    check(pin["operand"]!="???", "连线占位符不能作为可写的引脚操作数。")
    check(pin["flag"]==int(output), "引脚存储标志与方向不符。")
    check(pin["name"].upper() not in {"EN","ENO"}, "EN、ENO 使能流未开放文本绑定。")
    if output:
        check(terminal_output(graph,node), "输出有相连的后续节点，无法区分连线使用哪个输出。")
    else:
        incoming = sum(e["to"]==node["id"] for e in graph["edges"])
        placeholders = sum(p["operand"]=="???" for p in node["inputs"])
        check(not incoming or incoming==placeholders==1, "存在进入该调用的连线，输入占位关系不能唯一核实。")
    fb = definitions().get(node["name"].casefold())
    check(fb and node["instance"] and fb["models"].get("library_groups"), "仅支持有厂家接口及当前库符号的已声明功能块实例。")
    instance = one((v for v in declarations if v["name"].casefold()==node["instance"].casefold()), "实例声明")
    check(instance["type"].casefold()==node["name"].casefold(), "实例类型与调用名不一致。")
    meta = one((p for p in fb["pins"] if p["name"].casefold()==pin["name"].casefold()
                and p["role"]==("输出" if output else "输入")), "厂家引脚与方向")
    if not output and not pin["operand"]:
        check(default_supported(node, pin, fb, meta, metadata or {}, incoming),
              "输入端未保存显式操作数，保留其缺省或连线状态。")
    check(not re.search(r"%[IQM]",meta.get("range",""),re.I), "厂家规定该引脚绑定指定的硬件或存储地址，保留只读。")
    types = {t.upper() for t in meta["types"]} & SCALARS
    check(types, "该方向的引脚类型尚未开放标量绑定。")
    return types, meta


def binding_details(graph, node, pin, direction):
    """An edge names nodes. Only a separate operand can name the output used."""
    operand = pin["operand"]
    if operand == "???":
        return dict(binding="wire_placeholder")
    if direction == "inputs":
        if operand:
            return dict(binding="explicit")
        fb = definitions().get(node["name"].casefold(), {})
        meta = next((p for p in fb.get("pins", []) if p["role"] == "输入" and p["name"] == pin["name"]), {})
        return dict(binding="empty_input", manual_default=meta.get("default"))
    result = dict(binding="explicit" if operand else "empty_output")
    if terminal_output(graph, node):
        result["output_path"] = "terminal"
        return result
    result["output_path"] = "continued"
    result["next_nodes"] = [e["to"] for e in graph["edges"] if e["from"] == node["id"]]
    if node["instance"]:
        member = (node["instance"] + "." + pin["name"]).casefold()
        result["network_references"] = [
            dict(node=n["id"], instruction=n["name"], pin=p["name"], operand=p["operand"])
            for n in graph["nodes"] if n["type"] == "call" and n["id"] != node["id"]
            for p in n["inputs"] if p["operand"].casefold() == member]
    return result


def fields(project, block, network, *, instance=None, pin_name=None):
    from writer import VAR_LAYOUT
    result=[]
    graph = network["layout"]
    check(graph is not None, "LAD 网络尚未解析。")
    declarations = [*block["variables"], *(v for t in project.configuration["global_tables"] for v in t["variables"])]
    digest = project.lad_sha256(block)
    for node in graph["nodes"]:
        if node["type"]!="call":
            continue
        if instance is not None and node["instance"] != instance:
            continue
        for direction in ("inputs","outputs"):
            for pin in node[direction]:
                if pin_name is not None and pin["name"] != pin_name:
                    continue
                selector=dict(block=block["name"], expected_block_sha256=digest, network=network["number"],
                              node=node["id"], instruction=node["name"], instance=node["instance"], direction=direction,
                              pin=pin["name"], expected=pin["operand"])
                entry = dict(selector=selector, operand_offset=pin["operand_offset"], operand_end=pin["operand_end"],
                             **binding_details(graph, node, pin, direction))
                try:
                    check(project.configuration["metadata"].get("archive_version") in VAR_LAYOUT, "此归档版本尚未验证写回。")
                    types, meta = interface(graph,node,pin,direction,declarations,project.configuration["metadata"])
                    entry.update(types=sorted(types), manual_range=meta.get("range",""), writable=True)
                    if entry["binding"] == "empty_input":
                        entry["choices"] = ["FALSE", "TRUE"]
                except ValueError as exc:
                    entry.update(writable=False, reason=str(exc))
                result.append(entry)
    return result


def pin_edits(project, items, additions, encode, layouts):
    if not items:
        return []
    globals_ = [v for t in project.configuration["global_tables"] for v in t["variables"]]
    extra = [dict(name=v["name"], type="BOOL", planned=True) for v in additions]
    declaration_version, trailer_size = layouts[project.configuration["metadata"]["archive_version"]]
    records = {s.offset:i for i,s in enumerate(project.records)}
    edits=[]
    for q in items:
        block, graph, node, pin = locate(project, q)
        check(project.lad_sha256(block)==q["expected_block_sha256"].lower(), "LAD 块 SHA256 与清单不一致。")
        check(pin["operand"]==q["expected"], f"{q['pin']} 的原值与 expected 不一致。")
        check(q["value"]!="???", "连线占位符不能作为可写的引脚操作数。")
        output = q["direction"]=="outputs"
        declarations = [*block["variables"], *globals_]
        types, meta = interface(graph,node,pin,q["direction"],declarations,project.configuration["metadata"])
        new = q["value"]
        if not output and not pin["operand"]:
            check(new in ("FALSE", "TRUE"), "缺省 MasterAbsolute 只接受 FALSE 或 TRUE。")
        matches = [v for v in [*declarations, *extra] if v["name"].casefold()==new.casefold()]
        if matches:
            v = one(matches, "操作数声明")
            check(v["type"].upper() in types and not v.get("address") and not v.get("other_value"),
                  "需要同类型、未绑定硬件地址的标量变量。")
            if output and not v.get("planned"):
                if "flags_hex" in v:
                    check(v["flags_hex"]=="04000000", "尚未验证该局部声明允许作为输出。")
                else:
                    pos = records[v["offset"]]
                    seq = project.records[pos:pos+7]
                    check(project.raw[seq[0].end:seq[1].offset]==declaration_version
                          and project.raw[seq[-1].end:seq[-1].end+trailer_size]==bytes(trailer_size),
                          "尚未验证该全局声明允许作为输出。")
        else:
            check(not output and any(literal_type_ok(new,t) for t in types),
                  "输入须使用匹配类型的标量或常量，输出须为已声明的可写变量。")
            number = new.split("#")[-1].replace("_","")
            bounds = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*[~～]\s*([+-]?\d+(?:\.\d+)?)\s*", meta.get("range",""))
            if bounds and re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?", number):
                check(Decimal(bounds[1])<=Decimal(number)<=Decimal(bounds[2]), "输入常量超出厂家引脚表列出的范围。")
        rec = read_string(project.raw, pin["operand_offset"])
        check(rec and rec.text==pin["operand"] and rec.end==pin["operand_end"], "无法核实引脚操作数字节边界。")
        edits.append((pin["operand_offset"], pin["operand_end"], encode(new)))
    return edits


def semantics(obj):
    if isinstance(obj,list):
        return [semantics(v) for v in obj]
    if isinstance(obj,dict):
        offsets = {"offset","end","body_start","operand_offset","operand_end"}
        return {k:semantics(v) for k,v in obj.items() if k not in offsets}
    return obj


def verify_pins(before, after, items):
    if not items:
        return
    # Compare all pre-existing networks including nodes, every pin, and all
    # edges. An optional separately verified append may extend the new tail.
    by_block = defaultdict(list)
    for q in items:
        by_block[q["block"]].append(q)
    for block in before.programs:
        if "networks" not in block:
            continue
        name = block["name"]
        other = one((b for b in after.programs if b["name"]==name and "networks" in b), "回读 LAD 块")
        expected = deepcopy(block["networks"])
        for q in by_block[name]:
            net = one((n for n in expected if n["number"]==q["network"]), "比对网络")
            node = one((n for n in net["layout"]["nodes"] if n["id"]==q["node"]), "比对节点")
            pin = one((p for p in node[q["direction"]] if p["name"]==q["pin"]), "比对引脚")
            strings = net["text_records"]
            strings[:] = [r for r in strings if r["offset"]!=pin["operand_offset"]]
            strings.append({"offset":pin["operand_offset"], "text":q["value"]})
            strings.sort(key=lambda r:r["offset"])
            pin["operand"] = q["value"]
        check(semantics(expected)==semantics(other["networks"][:len(expected)]), f"{name} 有未获授权的 LAD 语义差异。")
