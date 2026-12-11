"""Read the configuration records found in Sysctrl Studio 2.4 / 2.5 archives."""
import re
import struct

from format_reader import iter_strings


# CPU identifiers from the [CFG] section of the vendor's cpu_list.ini.
CPU_MODELS = {
    0x0180: "M311", 0x0181: "M312", 0x0182: "M301", 0x0183: "M302", 0x0184: "M310",
    0x0103: "M511S", 0x0104: "M501S", 0x01A0: "M500S",
    0x0205: "M511", 0x0206: "M512", 0x0207: "M513", 0x0208: "M514",
    0x0300: "M211-20MT4", 0x0301: "M211-20MR", 0x0302: "M211-32MT6",
    0x0303: "M211-32MR", 0x0304: "M211-42MT8", 0x0305: "M211-42MR",
    0x0306: "M211-60MT10", 0x0307: "M211-60MR", 0x0320: "M212-32MT4",
    0x0321: "M212-60MT8", 0x0400: "M100-14MT3", 0x0401: "M100-14MR",
    0x0402: "M100-20MT4", 0x0403: "M100-20MR", 0x0404: "M100-24MT6",
    0x0405: "M100-24MR", 0x0406: "M100-30MT6", 0x0407: "M100-30MR",
    0x0408: "M100-40MT6", 0x0409: "M100-40MR", 0x040A: "M100-48MT6",
    0x040B: "M100-48MR", 0x040C: "M100-60MT6", 0x040D: "M100-60MR",
    0x040E: "M100-80MT6", 0x040F: "M100-80MR",
}


def variable(data, rows, index):
    """Read the six contiguous string fields of a declaration."""
    item = rows[index:index + 7]
    if len(item) != 7 or item[0].text != "Var" or item[1].offset != item[0].end + 4:
        return None
    if any(a.end != b.offset for a, b in zip(item[1:], item[2:])):
        return None
    _, name, comment, typ, address, extra, initial = (r.text for r in item)
    result = {"offset": item[0].offset, "name": name, "type": typ, "address": address,
              "initial_value": initial, "comment": comment}
    if extra:
        result["other_value"] = extra
    return result


def _declarations(data, rows, index, count, label, warnings):
    values = []
    for j in range(index, min(index + count * 7, len(rows)), 7):
        entry = variable(data, rows, j)
        if entry is None:
            break
        values.append(entry)
    if len(values) != count:
        warnings.append(f"{label} @ {rows[index - 1].end}: {len(values)}/{count} declarations parsed")
    return values


def parse_configuration(data, records=None):
    rows = list(iter_strings(data)) if records is None else records
    result = {key: [] for key in ("object_index", "tasks", "global_tables", "type_tables",
                                  "axes", "network_nodes", "hardware_parameters", "hardware_settings",
                                  "traces", "warnings")}
    meta = result["metadata"] = {}
    warnings = result["warnings"]
    if len(rows) >= 2 and rows[0].text == "Sysctrl Studio":
        meta["product"] = rows[0].text
        meta["archive_version"] = rows[1].text
    if len(rows) >= 4 and rows[2].text.casefold().endswith(".scprj"):
        meta["saved_path"] = rows[2].text
    current_type_table = None
    in_hardware = False
    ethercat_node = None
    pdo = None
    scalar_types = frozenset("BOOL BYTE SINT USINT WORD INT UINT DWORD DINT UDINT REAL LINT ULINT LWORD LREAL".split())
    for i in range(len(rows) - 2):
        tag, label, icon = rows[i:i + 3]
        name = label.text
        gap = label.offset - tag.end
        kind = tag.text
        is_node = gap in (2, 3, 4) and label.end == icon.offset and icon.text.casefold().endswith(".ico")
        if is_node:
            result["object_index"].append({"offset": tag.offset, "kind": kind, "name": name, "icon": icon.text})
        if is_node and kind == "CfgBox":
            in_hardware = True
        if is_node and kind == "PrgBox":
            in_hardware = False
        if is_node and kind != "ENode":
            ethercat_node = None
            pdo = None
        if i < 40 and re.fullmatch(r"Sysctrl Studio \d+(?:\.\d+)+", kind):
            meta.setdefault("saved_with", kind)
        if i < 20 and re.fullmatch(r"[\w]+@DDF@PLC@[0-9A-Fa-f]+@[0-9A-Fa-f]+@.*", kind):
            cpu = int(kind.split("@")[4], 16)
            meta["device_descriptor"] = kind
            meta["cpu_id"] = f"0x{cpu:04X}"
            if cpu in CPU_MODELS:
                meta["cpu_model"] = CPU_MODELS[cpu]
        if i + 5 >= len(rows):
            continue
        tail = data[rows[i + 4].end:rows[i + 5].offset]
        if kind == "Dtt" and is_node:
            current_type_table = {"offset": tag.offset, "name": name, "types": []}
            result["type_tables"].append(current_type_table)
        elif kind == "Udt" and gap == 4 and current_type_table is not None:
            if label.end != icon.offset or icon.end != rows[i + 3].offset or len(tail) < 4:
                continue
            count = int.from_bytes(tail[:4], "little")
            members = _declarations(data, rows, i + 5, count, name, warnings)
            definition = {"offset": tag.offset, "name": name, "type": rows[i+3].text, "comment": icon.text,
                          "members": members, "declared_count": count}
            if rows[i+4].text:
                definition["additional_text"] = rows[i+4].text
            current_type_table["types"].append(definition)
        elif kind == "Vdt" and is_node and icon.text.casefold() == "vdt.ico":
            current_type_table = None
            if len(tail) < 4:
                warnings.append(f"Unknown global table layout @ {tag.offset}")
                continue
            count = int.from_bytes(tail[:4], "little")
            result["global_tables"].append({"offset": tag.offset, "name": name, "declared_count": count,
                "variables": _declarations(data, rows, i + 5, count, name, warnings)})
        elif kind == "Task" and is_node:
            task = {"offset": tag.offset, "name": name, "calls": [], "settings_hex": tail.hex()}
            result["tasks"].append(task)
            if len(tail) < 21 or tail[0] != 4:
                warnings.append(f"Unknown task settings @ {tag.offset}")
                continue
            task["interval_us"] = struct.unpack_from("<I", tail, 6)[0]
            task["priority"] = struct.unpack_from("<H", tail, 10)[0]
            task["declared_call_count"] = count = struct.unpack_from("<I", tail, 17)[0]
            for j in range(i + 5, min(i + 5 + 3 * count, len(rows) - 2), 3):
                header, call, marker = rows[j:j + 3]
                if header.text != "TaskCall" or marker.text.casefold() != "task_call.ico":
                    break
                descriptor = data[marker.end:marker.end + 2]
                entry = {"offset": header.offset, "name": call.text}
                if descriptor in (b"\x00\x00", b"\x00\x01"):
                    entry["disabled"] = bool(descriptor[1])
                task["calls"].append(entry)
            if len(task["calls"]) != count:
                warnings.append(f"Unknown task calls @ {tag.offset}")
        elif in_hardware and kind == "Axis" and gap == 2:
            settings = data[icon.end:rows[i+3].offset]
            axis = {"offset":tag.offset, "name":name, "comment":icon.text}
            if len(settings) == 43:
                axis["axis_number"] = struct.unpack_from("<I",settings,6)[0]
                axis["unit"] = rows[i+3].text
            result["axes"].append(axis)
        elif in_hardware and kind in {"Ecat","ENode","MbsCom","MbsTcp","MbsComNode"} and gap == 4:
            node = {"offset":tag.offset, "kind":kind, "name":name}
            if rows[i + 3].text:
                node["descriptor"] = rows[i + 3].text
            result["network_nodes"].append(node)
            ethercat_node = node if kind == "ENode" else None
            pdo = None
        elif in_hardware and ethercat_node and kind and "pdo" in kind.lower() and gap >= 2:
            index = struct.unpack_from("<H", data, tag.end)[0]
            if 0x1600 <= index <= 0x17FF or 0x1A00 <= index <= 0x1BFF:
                pdo = {"offset": tag.offset, "name":kind, "index":f"0x{index:04X}", "entries":[]}
                ethercat_node.setdefault("pdo_mappings", []).append(pdo)
        elif in_hardware and pdo and gap == 8 and name in scalar_types and kind:
            index, subindex, bits = struct.unpack_from("<HHI", data, tag.end)
            if 0 < bits <= 128:
                descriptor = {"offset": tag.offset, "name":kind, "type":name, "index":f"0x{index:04X}",
                              "bit_length":bits, "subindex":None if subindex == 0xffff else subindex}
                if icon.text:
                    descriptor["object_label"] = icon.text
                if rows[i+3].text:
                    descriptor["mapped_variable"] = rows[i+3].text
                pdo["entries"].append(descriptor)
        elif in_hardware and kind == "Param" and gap == 1 and i+13 < len(rows):
            dtype, display, access = rows[i+2:i+5]
            if dtype.end == display.offset and display.end == access.offset:
                param = {"offset":tag.offset,"name":name,"type":dtype.text,"format":display.text,
                         "access":access.text}
                raw_fields = [r.text for r in rows[i+5:i+14]]
                if any(raw_fields):
                    param["additional_fields"] = raw_fields
                result["hardware_parameters"].append(param)
        elif in_hardware and kind in {"BaseSet", "ComPort", "DiFilter", "DataProc", "HiSpeedDi", "HiSpeedDo"} and 4 <= gap <= 64:
            settings = data[tag.end:label.offset]
            result["hardware_settings"].append({"offset":tag.offset, "kind":kind,
                "index":int.from_bytes(settings[:4], "little"), "settings_hex":settings[4:].hex()})
        elif in_hardware and kind == "Trace" and is_node and i + 6 < len(rows):
            trace = {"offset":tag.offset, "name":name, "channels":[]}
            result["traces"].append(trace)
            header = data[rows[i+5].end:rows[i+6].offset]
            if len(header) != 16:
                warnings.append(f"Unknown trace settings @ {tag.offset}")
                continue
            count = struct.unpack_from("<I", header, 12)[0]
            for j in range(i+6, min(i+6+2*count, len(rows)-1), 2):
                field, annotation = rows[j:j+2]
                if annotation.offset != field.end + 38:
                    break
                trace["channels"].append({"offset":field.offset,"variable":field.text,
                                          "annotation":annotation.text})
            if len(trace["channels"]) != count:
                warnings.append(f"Unknown trace channels @ {tag.offset}")
    return result
