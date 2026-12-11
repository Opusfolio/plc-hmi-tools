"""Read serialized cam tables and index CNC containers in the sampled M-series format."""
import math
import struct

from format_reader import iter_strings


def _read_cam(data, rows, index, stop, end):
    tag, label = rows[index:index + 2]
    result = {"name": label.text, "offset": tag.offset, "end": end}
    if (stop - index < 7 or data[tag.end:label.offset] != bytes.fromhex("02010102")
            or rows[index + 5].offset - rows[index + 4].end != 17
            or rows[index + 6].offset != rows[index + 5].end):
        result["unparsed"] = "未知的凸轮表头布局"
        return result
    preamble = rows[index + 4].end
    start = rows[index + 6].end
    if start + 17 > end:
        result["unparsed"] = "凸轮表头不完整"
        return result
    table_no, first, second = struct.unpack_from("<Bdd", data, preamble)
    scale, flags, count = struct.unpack_from("<d5sI", data, start)
    if not all(math.isfinite(v) for v in (first, second, scale)):
        result["unparsed"] = "未识别的凸轮参数编码"
        return result
    records = start + 17
    if count > (end - records) // 122:
        result["unparsed"] = "凸轮点数量超出此对象范围"
        return result
    values = []
    for i in range(count):
        offset = records + 122 * i
        master, slave, velocity, acceleration = struct.unpack_from("<4d", data, offset)
        # Match the four ordered LREAL outputs from HCFA's MC_GetCamPoint.
        # Other numeric slots include interpolation caches; the final point's
        # unused cache may contain arbitrary bytes. Preserve it by offset.
        if not all(math.isfinite(x) for x in (master, slave, velocity, acceleration)):
            result["unparsed"] = "凸轮点包含未识别的数值编码"
            return result
        values.append({"index": i, "offset": offset, "master_position": master,
                       "slave_position": slave, "velocity": velocity, "acceleration": acceleration,
                       "additional_fields_offset": offset + 32, "end": offset + 122})
    result.update(table_number=table_no, point_count=count, points=values,
                  attribute_text=[rows[index + 5].text, rows[index + 6].text],
                  numeric_settings=[first, second, scale], flags_hex=flags.hex(),
                  trailer_offset=records + 122 * count)
    return result


def parse_technology(data, records=None):
    rows = list(iter_strings(data)) if records is None else records
    objects = [i for i in range(len(rows) - 2)
               if rows[i + 1].offset - rows[i].end in (2, 3, 4)
               and rows[i + 1].end == rows[i + 2].offset
               and rows[i + 2].text.lower().endswith(".ico")]
    result = {"cams": [], "cnc": []}
    for pos, index in enumerate(objects):
        item, label, icon = rows[index:index + 3]
        stop = objects[pos + 1] if pos + 1 < len(objects) else len(rows)
        end = rows[stop].offset if stop < len(rows) else len(data)
        if item.text == "Cam" and icon.text.lower() == "cam.ico":
            result["cams"].append(_read_cam(data, rows, index, stop, end))
        elif item.text == "CncBox" and icon.text.lower() == "cncbox.ico":
            group = {"name": label.text, "offset": item.offset, "end": end}
            if index + 4 < stop and rows[index + 4].end + 4 <= end:
                group["declared_count"], = struct.unpack_from("<I", data, rows[index + 4].end)
            if group.get("declared_count") != 0:
                group["unparsed"] = "CNC 程序明细的布局尚未验证"
            result["cnc"].append(group)
    return result
