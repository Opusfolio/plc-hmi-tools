"""Write a separately verified .scprj copy using supported ST, GVL and LD edits."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import re
import struct
import zlib

from format_reader import MAGIC, MAX_ARCHIVE_SIZE, STRING_MARK, native_mask, read_string
from project_view import Project
import lad_pins


# Version-specific on-disk layout of an unbound, non-retained global declaration.
VAR_LAYOUT = {"2.4.0.1450": (bytes.fromhex("01 01 00 00"), 7),
              "2.5.0.1859": (bytes.fromhex("02 01 00 00"), 11)}
RESERVED = set("""TRUE FALSE AND OR XOR NOT MOD IF THEN ELSIF ELSE END_IF CASE OF
END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT RETURN EXIT
VAR END_VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_GLOBAL VAR_TEMP VAR_EXTERNAL CONSTANT
RETAIN NON_RETAIN AT PROGRAM END_PROGRAM FUNCTION END_FUNCTION FUNCTION_BLOCK END_FUNCTION_BLOCK
TYPE END_TYPE STRUCT END_STRUCT ARRAY BOOL BYTE WORD DWORD LWORD SINT INT DINT LINT USINT
UINT UDINT ULINT REAL LREAL TIME LTIME DATE TOD DT CHAR WCHAR STRING WSTRING""".split())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cstring(text):
    encoded = text.encode("utf-16-le")
    units = len(encoded) // 2
    if units < 255:
        prefix = bytes([units])
    elif units < 65534:
        prefix = b"\xff" + struct.pack("<H", units)
    else:
        prefix = b"\xff\xff\xff" + struct.pack("<I", units)
    return STRING_MARK + prefix + encoded


def integers(*values):
    return struct.pack("<" + "i" * len(values), *values)


def unique(items, name, label):
    matches = [entry for entry in items if entry["name"].casefold() == name.casefold()]
    require(len(matches) == 1, f"{label}“{name}”匹配 {len(matches)} 项，无法唯一确定。")
    return matches[0]


def operations(changes, key, required, optional=()):
    items = changes.get(key, [])
    require(isinstance(items, list), f"{key} 必须是数组。")
    for item in items:
        require(isinstance(item, dict) and set(required) <= item.keys()
                and item.keys() <= set(required) | set(optional), f"{key} 的字段错误。")
        for field, value in item.items():
            require(isinstance(value, str) and "\0" not in value, f"{key}.{field} 必须是文本。")
            if field not in ("source", "comment"):
                require(value and value == value.strip() and "\n" not in value and "\r" not in value,
                        f"{key}.{field} 必须是非空的单行文本。")
    return items


def global_edits(project, groups, indices, version):
    """Insert immediately before the global table trailer, keeping its existing flags."""
    raw, rows = project.raw, project.records
    declaration_version, flags_length = VAR_LAYOUT[version]
    edits = []
    for table_name, additions in groups.items():
        table = unique(project.configuration["global_tables"], table_name, "全局表")
        i = indices[table["offset"]]
        tag, label, icon, attr1, attr2 = rows[i:i+5]
        require(raw[tag.end:label.offset] == bytes.fromhex("01 01 01 02")
                and raw[icon.end:attr1.offset] == bytes.fromhex("00 00 00 00 00 00 01 00 00 00 00")
                and not attr1.text and not attr2.text, f"{label.text} 的表头属性不支持写回。")
        count = table["declared_count"]
        count_offset = attr2.end
        require(count == len(table["variables"]) and raw[count_offset:count_offset+4] == integers(count),
                "全局表计数校验失败。")
        if count:
            last = indices[table["variables"][-1]["offset"]]
            require(raw[rows[last].end:rows[last + 1].offset][:2] == declaration_version[:2],
                    "变量记录版本与归档不符。")
            insert = rows[last+6].end + flags_length
            next_index = last + 7
        else:
            insert = count_offset + 4
            next_index = i + 5
        boundary = rows[next_index].offset if next_index < len(rows) else len(raw)
        require(raw[insert:boundary] == bytes(4), "无法定位全局表的结束标记。")
        new_records = bytearray()
        for item in additions:
            fields = (item["name"], item.get("comment", ""), "BOOL", "", "", "FALSE")
            new_records.extend(cstring("Var") + declaration_version
                               + b"".join(cstring(x) for x in fields) + bytes(flags_length))
        edits += [(count_offset, count_offset+4, integers(count+len(additions))),
                  (insert, insert, new_records)]
    return edits


def rung_bytes(ordinal, top, request):
    contact, coil = request["contact"], request["coil"]
    header = struct.pack("<IIIB", ordinal, top, top+130, 0)
    comment = f"仅内部变量：{contact} 触点驱动 {coil} 线圈"
    return b"".join((
        header, cstring(""), cstring(request["title"]), cstring(comment),
        b"\x01", integers(0),                             # native graph header
        integers(1, 1, 0, 1, 2, 0),                     # left rail -> contact
        integers(2, 2, 0, 0), cstring(contact), cstring(""),
        integers(3, 1, 1, 2, 0, 1, 4, 1),              # contact -> join -> coil
        integers(4, 2, 1, 0), cstring(coil), integers(-1),
    ))


def ladder_edits(project, groups, variables):
    edits = []
    for name, additions in groups.items():
        block = unique(project.programs, name, "程序块")
        require(block["status"] == "ld_networks", f"{name} 不是已识别的 LAD 程序块。")
        nets = block["networks"]
        first, last = nets[0], nets[-1]
        require(all(n["layout"] is not None for n in nets), f"{name} 包含未识别的 LAD 网络。")
        count_offset = first["offset"] - 4
        anchor = last["layout"]["end"]
        require(project.raw[count_offset:first["offset"]] == integers(len(nets))
                and project.raw[anchor:last["end"]] == bytes(4)
                and last["flags"] == 0 and last["layout"]["flags"] == [1, 0],
                f"{name} 的 LAD 尾部布局不支持写回。")
        titles = {n["title"] for n in nets}
        locals_ = {v["name"].casefold() for v in block["variables"]}
        data = bytearray()
        for index, request in enumerate(additions):
            require(request["title"] not in titles, f"{name} 的网络标题重复：{request['title']}")
            titles.add(request["title"])
            for var in (request["contact"], request["coil"]):
                declaration = unique(variables, var, "全局 BOOL")
                require(var.casefold() not in locals_ and declaration["type"].upper() == "BOOL"
                        and not declaration["address"], f"{name} 的操作数 {var} 必须是无地址的全局 BOOL。")
            data.extend(rung_bytes(len(nets)+index, last["bottom"] + 130*index, request))
        edits += [(count_offset, count_offset+4, integers(len(nets)+len(additions))), (anchor, anchor, data)]
    return edits


def collect_edits(project, st, additions, lad, pins=()):
    version = project.configuration["metadata"]["archive_version"]
    require(version in VAR_LAYOUT, f"尚未验证此归档版本的写回：{version}")
    variables = [v for table in project.configuration["global_tables"] for v in table["variables"]]
    names = {v["name"].casefold() for v in variables}
    names.update(b["name"].casefold() for b in project.programs)
    names.update(v["name"].casefold() for b in project.programs for v in b["variables"])
    variable_groups, rung_groups = defaultdict(list), defaultdict(list)
    for item in additions:
        name = item["name"]
        require(name.isidentifier() and name.upper() not in RESERVED and name.casefold() not in names,
                f"变量名无效或已占用：{name}")
        names.add(name.casefold())
        variables.append(dict(name=name, type="BOOL", address=""))
        variable_groups[item["table"].casefold()].append(item)
    for item in lad:
        rung_groups[item["block"].casefold()].append(item)
    indices = {r.offset:i for i,r in enumerate(project.records)}
    edits = global_edits(project, variable_groups, indices, version)
    edits.extend(ladder_edits(project, rung_groups, variables))
    edits.extend(lad_pins.pin_edits(project, pins, additions, cstring, VAR_LAYOUT))
    for item in st:
        block = unique(project.programs, item["block"], "程序块")
        require(block["status"] == "ok" and block["language"] == "ST", "目标必须是可读的 ST 程序块。")
        if "expected_block_sha256" in item:
            digest = hashlib.sha256(block["source"].encode("utf-8")).hexdigest()
            require(item["expected_block_sha256"].lower() == digest, f"{block['name']} 原正文摘要不匹配。")
        start, end = block["source_offset"], block["source_end"]
        rec = read_string(project.raw, start)
        require(rec is not None and rec.end == end and rec.text == block["source"], "ST 源码记录不匹配。")
        edits.append((start, end, cstring(item["source"])))
    return edits


def splice(raw, edits):
    pieces = []
    cursor = 0
    size = len(raw)
    for start, end, replacement in sorted(edits, key=lambda edit:edit[0]):
        require(cursor <= start <= end <= len(raw), "存在重复或重叠的写回范围。")
        size += len(replacement) - (end - start)
        pieces.extend((memoryview(raw)[cursor:start], replacement))
        cursor = end
    require(size <= MAX_ARCHIVE_SIZE, "修改后的工程超过归档大小上限。")
    pieces.append(memoryview(raw)[cursor:])
    return b"".join(pieces)


def verify_spans(original, final, edits):
    """Compare bytes across all untouched spans in the unpacked archive after file readback."""
    old, new = memoryview(original), memoryview(final)
    left = right = 0
    for start, end, replacement in sorted(edits, key=lambda item:item[0]):
        size = start-left
        require(old[left:start]==new[right:right+size], "未指定的原始归档字节发生变化。")
        right += size
        require(new[right:right+len(replacement)]==replacement, "写回记录原始字节与清单不符。")
        left, right = end, right+len(replacement)
    require(old[left:]==new[right:], "归档末尾的未指定字节发生变化。")


def verify_edits(project, st, additions, lad):
    for item in st:
        require(unique(project.programs, item["block"], "ST")["source"] == item["source"],
                "ST 回读不一致。")
    for item in additions:
        table = unique(project.configuration["global_tables"], item["table"], "变量表")
        var = unique(table["variables"], item["name"], "变量")
        require((var["type"], var["initial_value"], var["address"], var["comment"])
                == ("BOOL", "FALSE", "", item.get("comment","")), "全局变量回读不一致。")
    for item in lad:
        block = unique(project.programs, item["block"], "LAD")
        network, = (n for n in block["networks"] if n["title"] == item["title"])
        graph = network["layout"]
        require(graph is not None, "LAD 网络回读失败。")
        actual = [(n["type"], n["operand"], n["variant"]) for n in graph["nodes"] if n["type"] != "junction"]
        require(actual == [("contact",item["contact"],0), ("coil",item["coil"],0)]
                and [(e["from"],e["to"]) for e in graph["edges"]] == [(1,2),(2,3),(3,4)],
                "LAD 操作数或连线回读不一致。")


def write_copy(project_path, output_path, changes: dict) -> Path:
    """Apply one JSON plan to a verified .scprj, and publish one new file in its own directory."""
    source, destination = Path(project_path).resolve(), Path(output_path).resolve()
    require(source.suffix.lower() == destination.suffix.lower() == ".scprj", "输入和输出均须为 .scprj。")
    require(source.parent != destination.parent, "请为修改副本指定独立目录。")
    require(isinstance(changes,dict) and changes.keys() <= {"source_sha256","st","globals","lad","lad_pins"}, "写回计划字段无效。")
    st = operations(changes,"st",("block","source"),("expected_block_sha256",))
    additions = operations(changes,"globals",("table","name"),("comment",))
    lad = operations(changes,"lad",("block","title","contact","coil"))
    pins = lad_pins.requests(changes)
    require(st or additions or lad or pins, "计划中没有写回操作。")
    require(not pins or "source_sha256" in changes, "修改 LAD 引脚必须提供源工程 SHA256。")
    if destination.exists():
        raise FileExistsError(destination)
    parent = destination.parent
    if parent.exists():
        require(parent.is_dir() and not any(parent.iterdir()), "输出目录必须为空，请选择新的独立目录。")
    original = Project.open(source)
    if "source_sha256" in changes:
        expected = changes["source_sha256"]
        require(isinstance(expected,str) and re.fullmatch(r"[0-9a-fA-F]{64}",expected), "source_sha256 无效。")
        require(expected.lower() == original.container["file_sha256"], "原工程 SHA-256 与计划不一致。")
    edits = collect_edits(original, st, additions, lad, pins)
    raw = splice(original.raw, edits)
    compressed = zlib.compress(raw, 6)
    mask = native_mask(len(compressed) + 8)
    translation = bytes(value ^ mask for value in range(256))
    # The key depends on the NEW size, including the 4-byte stored length.
    wrapped = MAGIC + (struct.pack("<I", len(raw)) + compressed).translate(translation)
    try:
        parent.mkdir()
        created_dir = True
    except FileExistsError:
        created_dir = False
    stage = parent / ".scprj-writing.tmp"
    owns_stage = False
    try:
        # Exclusive per-directory staging also serializes writers using different destination names.
        with stage.open("xb") as stream:
            owns_stage = True
            stream.write(wrapped)
        require(list(parent.iterdir()) == [stage], "输出目录已有其他文件。")
        reopened = Project.open(stage)
        require(reopened.raw == raw, "工程重新解包后与预期字节不一致。")
        verify_edits(reopened, st, additions, lad)
        if pins:
            verify_spans(original.raw, reopened.raw, edits)
        lad_pins.verify_pins(original, reopened, pins)
        require(hashlib.sha256(source.read_bytes()).hexdigest() == original.container["file_sha256"],
                "生成副本期间源工程已变化，请重新读取。")
        if os.name == "nt":
            os.rename(stage, destination)  # Windows refuses to replace an existing file.
        else:
            os.link(stage, destination)
            stage.unlink()
        owns_stage = False
    except BaseException:
        if owns_stage:
            stage.unlink(missing_ok=True)
        if created_dir:
            try:
                parent.rmdir()  # only remove our own still-empty directory
            except OSError:
                pass
        raise
    return destination
