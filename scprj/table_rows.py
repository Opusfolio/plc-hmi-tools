"""Column labels and table projections for the SCPrj desktop browser."""

LABELS = {
    "name": "名称", "type": "数据类型", "kind": "类别", "language": "语言",
    "address": "地址", "initial_value": "初始值", "comment": "注释",
    "other_value": "附加值", "variable": "变量", "annotation": "标注",
    "offset": "归档偏移", "end": "结束偏移", "index": "索引", "icon": "图标", "text": "文本",
    "interval_us": "周期（微秒）", "priority": "优先级", "disabled": "已禁用",
    "declared_call_count": "声明调用数", "declared_count": "声明数量",
    "calls": "调用程序", "variables": "变量", "members": "成员", "types": "数据类型",
    "unit": "单位", "axis_number": "轴号", "axis_type_code": "轴类型编号",
    "modulus_setting": "模数设置", "pulses_per_revolution": "每转脉冲数",
    "travel_per_revolution": "每转行程", "gear_ratio_fields": "齿轮比参数",
    "format": "格式", "access": "访问方式", "variable_name": "变量名",
    "channels": "通道", "declared_channels": "声明通道数", "role": "角色",
    "slaves": "从站", "declared_slave_count": "声明从站数", "descriptor": "设备描述",
    "station": "站号", "alias": "别名", "number": "编号",
    "local_addresses": "本地地址", "remote_addresses": "远程地址",
    "pdo_mappings": "PDO 映射", "entries": "映射项", "additional_text": "附加文字",
    "bit_length": "位数", "subindex": "子索引", "mapped_variable": "映射变量", "object_label": "对象标签",
    "table_number": "表号", "point_count": "点数", "points": "凸轮点",
    "master_position": "主轴位置", "slave_position": "从轴位置",
    "velocity": "速度", "acceleration": "加速度", "direction": "方向",
    "settings_hex": "设置（十六进制）", "numeric_settings": "数值设置",
    "attribute_text": "属性", "additional_fields": "附加字段",
    "declared_channel_count": "声明通道数", "unparsed": "解析说明",
}


def label(key):
    return LABELS.get(key, key)


def cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list) and all(not isinstance(x, (dict, list)) for x in value):
        return "，".join(str(x) for x in value)
    if isinstance(value, (list, dict)):
        return f"{len(value)} 项"
    return value


def record_table(records, columns=None):
    if columns is None:
        if not records or not all(isinstance(row, dict) for row in records):
            return ("序号", "值"), [(i, cell(v)) for i, v in enumerate(records, 1)]
        keys = dict.fromkeys(key for row in records for key in row)
        order = ["name", "variable", "number", "index", "type", "kind", "comment"]
        first = [k for k in order if k in keys]
        columns = first + [k for k in keys if k not in first and k != "offset"]
        if "offset" in keys:
            columns.append("offset")
    return (tuple(label(key) for key in columns),
            [tuple(cell(row.get(key)) for key in columns) for row in records])


def variables(records):
    return record_table(records, ("name", "type", "address", "initial_value", "comment"))


def properties(record):
    return ("字段", "值"), [(label(key), cell(value)) for key, value in record.items()]


def network(network):
    layout = network.get("layout")
    if layout is None:
        return record_table(network.get("text_records", ()), ("offset", "text"))
    rows = []
    names = {"call": "调用", "junction": "连接点", "contact": "触点", "coil": "线圈"}
    for node in layout["nodes"]:
        kind = names.get(node["type"], node["type"])
        base = (node["id"], kind, node.get("name", ""), node.get("instance", ""))
        if node["type"] == "call" and (node.get("inputs") or node.get("outputs")):
            for side, direction in (("inputs", "输入"), ("outputs", "输出")):
                for pin in node.get(side, []):
                    rows.append((*base, direction, pin.get("name", ""), pin.get("operand", "")))
        else:
            rows.append((*base, "", "", node.get("operand", "")))
    return ("节点", "元件", "指令", "实例", "方向", "引脚", "操作数"), rows


def subcollections(record):
    for key, value in record.items():
        if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(x, dict) for x in value)):
            yield key, value
