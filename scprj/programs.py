"""Extract POU declarations, ST implementations and ordered LD networks."""
import struct

from configuration import variable
from format_reader import iter_strings
from ladder_layout import parse_network


class UnrecognizedPOU(ValueError):
    """The object boundary was found, but the implementation layout is unknown."""


def _object_boundaries(rows):
    """Named, icon-bearing nodes delimit POU objects. Internal Vdt/St/Ld have no icon."""
    return [i for i in range(len(rows) - 2)
            if rows[i + 1].offset - rows[i].end in (2, 3, 4)
            and rows[i + 1].end == rows[i + 2].offset
            and rows[i + 2].text.lower().endswith(".ico")]


def _implementation_header(data, records, marker):
    if marker + 5 >= len(records):
        return False
    tag, label, icon, field1, field2, _ = records[marker:marker + 6]
    version = data[tag.end:label.offset]
    return (len(version) == 4 and version[1:] == b"\x01\x01\x02"
            and not any(r.text for r in (label, icon, field1, field2))
            and label.end == icon.offset and field1.end == field2.offset
            and data[icon.end:field1.offset] == bytes.fromhex("0000000000000100000000"))


def _networks(data, records, marker, object_end):
    first = marker + 5
    first_string = records[first].offset
    prefix_length = first_string - records[first - 1].end
    if prefix_length < 17:
        raise UnrecognizedPOU("LD 网络表头不完整")
    expected, = struct.unpack_from("<I", data, first_string - 17)
    if not 0 < expected <= (len(records) - first) // 3:
        raise UnrecognizedPOU("LD 网络数量与记录不符")

    boundaries = []
    top = 0
    for j in range(first, len(records) - 2):
        r, title, note = records[j:j + 3]
        if r.end != title.offset or title.end != note.offset:
            continue
        ordinal, start, bottom, flag = struct.unpack_from("<IIIB", data, r.offset - 13)
        if ordinal == len(boundaries) and start == top and bottom > start:
            if not boundaries and j != first:
                raise UnrecognizedPOU("首个 LD 网络与网络表起点不符")
            boundaries.append((j, bottom, flag))
            top = bottom
            if len(boundaries) == expected:
                break
    if len(boundaries) != expected:
        raise UnrecognizedPOU(f"仅识别出 {len(boundaries)}/{expected} 个 LD 网络")

    result = []
    top = 0
    for ordinal, (start, bottom, flag) in enumerate(boundaries):
        header, title, comment = records[start:start + 3]
        stop = boundaries[ordinal + 1][0] if ordinal + 1 < len(boundaries) else len(records)
        end = records[stop].offset - 13 if stop < len(records) else object_end
        network = {"number": ordinal + 1, "offset": header.offset - 13, "end": end,
                   "body_start": comment.end, "top": top, "bottom": bottom,
                   "header_text": header.text, "title": title.text, "comment": comment.text,
                   "flags": flag,
                   "text_records": [{"offset": v.offset, "text": v.text}
                                    for v in records[start + 3:stop] if v.text]}
        network["layout"] = parse_network(data, network["offset"], network["body_start"], end)
        result.append(network)
        top = bottom
    return result


def _decode_one(data, records, result):
    if len(records) < 13 or data[records[0].end:records[1].offset] != bytes.fromhex("03010102"):
        raise UnrecognizedPOU("无法识别该 POU 头部")
    if result["language"] not in {"ST", "LD"}:
        raise UnrecognizedPOU("未支持的 POU 语言")
    flags = data[records[2].end:records[3].offset]
    # These are the two observed flag sets for normal plain-source POU objects.
    if (flags not in (bytes.fromhex("0000000000000100000000"), bytes.fromhex("0001000000000100000000"))
            or records[3].text or records[4].text):
        raise UnrecognizedPOU("具有未验证的 POU 属性，未解析正文")
    kind_field = data[records[4].end:records[5].offset]
    if len(kind_field) != 4:
        raise UnrecognizedPOU("无法识别 POU 类型字段")
    kind = int.from_bytes(kind_field, "little")
    result.update(kind={0: "PG", 1: "FB", 2: "FUN"}.get(kind, str(kind)),
                  return_type=records[6].text)
    if records[7].text != "Vdt" or not _implementation_header(data, records, 7):
        raise UnrecognizedPOU("未找到 POU 局部变量表")
    count_offset = records[11].end
    if records[12].offset < count_offset + 4:
        raise UnrecognizedPOU("缺少局部变量数量")
    variable_count, = struct.unpack_from("<I", data, count_offset)
    if variable_count > (len(records) - 12) // 7:
        raise UnrecognizedPOU("变量表声明数量超出数据范围")
    j = 12
    local = []
    for _ in range(variable_count):
        entry = variable(data, records, j)
        if entry is None:
            raise UnrecognizedPOU("局部变量表的记录布局未知")
        e = records[j + 6].end
        if e + 4 <= result["end"]:
            entry["flags_hex"] = data[e:e + 4].hex()
        local.append(entry)
        j += 7
    result["variables"] = local
    # FBs and functions may have an additional child in other formats. Match
    # the implementation header itself, not strings in comments or code.
    code_tag = {"ST": "St", "LD": "Ld"}[result["language"]]
    markers = [i for i in range(j, len(records)) if records[i].text == code_tag
               and _implementation_header(data, records, i)]
    if len(markers) != 1:
        raise UnrecognizedPOU(f"{code_tag} 正文节点数量为 {len(markers)}")
    marker = markers[0]
    if code_tag == "St":
        source = records[marker + 5]
        if source.offset != records[marker + 4].end:
            raise UnrecognizedPOU("ST 源码字符串与节点不相邻")
        result.update(source=source.text, source_offset=source.offset, source_end=source.end,
                      status="ok")
    else:
        result["networks"] = _networks(data, records, marker, result["end"])
        result["status"] = "ld_networks"


def extract_programs(data, records=None):
    """Keep on-disk order and duplicate names. Never substitute a sibling's source."""
    rows = list(iter_strings(data)) if records is None else records
    boundaries = _object_boundaries(rows)
    result = []
    for pos, start in enumerate(boundaries):
        if rows[start].text != "Pou":
            continue
        stop = boundaries[pos + 1] if pos + 1 < len(boundaries) else len(rows)
        end = rows[stop].offset if stop < len(rows) else len(data)
        icon = rows[start + 2].text
        language = {"st.ico": "ST", "ld.ico": "LD"}.get(icon.lower(), icon)
        record = {"name": rows[start + 1].text, "offset": rows[start].offset,
                  "end": end, "icon": icon, "language": language,
                  "kind": "", "variables": [], "status": "unsupported"}
        try:
            _decode_one(data, rows[start:stop], record)
        except UnrecognizedPOU as exc:
            record["reason"] = str(exc)
        result.append(record)
    return result
