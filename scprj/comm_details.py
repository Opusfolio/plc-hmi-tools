"""Additional fields of identified Sysctrl Studio 2.4/2.5 configuration records."""
from ipaddress import IPv4Address
import math
import struct


def _real(value):
    # JSON does not define NaN or infinities. Preserve their on-disk values
    # through the raw field, without presenting them as numerical setpoints.
    return value if math.isfinite(value) else None


def enrich_configuration(data, records, config):
    """Enrich axis and Modbus tables in-place. Return config for convenience."""
    indices = {row.offset: i for i, row in enumerate(records)}
    for axis in config.get("axes", []):
        i = indices[axis["offset"]]
        if i + 4 >= len(records):
            continue
        raw = data[records[i+2].end:records[i+3].offset]
        params = data[records[i+3].end:records[i+4].offset]
        if len(raw) != 43 or len(params) != 119:
            continue
        pulses, travel, ratio_a, ratio_b = struct.unpack_from("<IdII", params, 21)
        axis.update(axis_type_code=struct.unpack_from("<I", raw, 10)[0],
                    modulus_setting=_real(struct.unpack_from("<d", raw, 35)[0]),
                    pulses_per_revolution=pulses, travel_per_revolution=_real(travel),
                    gear_ratio_fields=[ratio_a, ratio_b],
                    settings_header_hex=raw.hex(), settings_body_hex=params.hex())

    objects = config.get("object_index", [])
    network_index = {n["offset"]: n for n in config.get("network_nodes", [])}
    for j, obj in enumerate(objects):
        if obj["kind"] not in {"MbsCom", "MbsTcp"}:
            continue
        net = network_index.get(obj["offset"])
        i = indices[obj["offset"]]
        limit = indices[objects[j + 1]["offset"]] if j + 1 < len(objects) else len(records)
        if net is None or i + 6 > limit or i + 6 >= len(records):
            continue
        role = records[i+5]
        if role.text not in ("Master", "Slave"):
            continue
        params = data[role.end:records[i+6].offset]
        preceding = data[records[i+4].end:role.offset]
        expected_length = 16 if obj["kind"] == "MbsCom" else 20
        if len(params) != expected_length:
            continue
        child_count = struct.unpack_from("<I", params, len(params) - 4)[0]
        net.update(role=role.text, declared_slave_count=child_count, slaves=[],
                   network_settings_hex=preceding.hex(), role_settings_hex=params.hex())
        if obj["kind"] == "MbsTcp":
            net["ipv4_setting"] = str(IPv4Address(int.from_bytes(params[:4], "little")))
        slave = None
        for n in range(i + 6, limit):
            row = records[n]
            if row.text in {"MbsComNode", "MbsTcpNode"} and n + 4 < len(records):
                label, comment, alias, following = records[n+1:n+5]
                addressing = data[comment.end:alias.offset]
                counts = data[alias.end:following.offset]
                settings_size = 12 if row.text == "MbsTcpNode" else 8
                if len(addressing) != 10 or len(counts) != settings_size or label.end != comment.offset:
                    slave = None
                    continue
                slave = {"name":label.text or alias.text, "comment":comment.text, "alias":alias.text,
                         "offset":row.offset, "declared_channels":struct.unpack_from("<I", counts, settings_size - 4)[0],
                         "station":struct.unpack_from("<I", addressing, 6)[0],
                         "channels":[], "node_settings_hex":addressing.hex()}
                if row.text == "MbsTcpNode":
                    slave["ipv4_setting"] = str(IPv4Address(int.from_bytes(counts[:4], "little")))
                net["slaves"].append(slave)
            elif row.text in ("Channel", "TChannel") and slave is not None and n + 7 < len(records):
                fields = records[n+1:n+7]
                settings = data[row.end:fields[0].offset]
                middle = data[fields[3].end:fields[4].offset]
                if len(settings) != 29 or len(middle) != 5 or settings[0] != 2:
                    continue
                if any(fields[k].end != fields[k+1].offset for k in (0,1,2,4)):
                    continue
                slave["channels"].append({
                    "offset":row.offset, "number":struct.unpack_from("<I", settings, 1)[0],
                    "local_addresses":[fields[0].text, fields[1].text],
                    "remote_addresses":[fields[2].text, fields[3].text],
                    "additional_text":[fields[4].text,fields[5].text],
                    "settings_hex":settings.hex(), "length_fields":list(struct.unpack_from("<HH", middle)),
                    "options_hex":middle.hex()})
        if len(net["slaves"]) != child_count:
            config["warnings"].append(f"Modbus @ {obj['offset']}: {len(net['slaves'])}/{child_count} substations parsed")
        for slave in net["slaves"]:
            if len(slave["channels"]) != slave["declared_channels"]:
                config["warnings"].append(f"{slave['name']}: {len(slave['channels'])}/{slave['declared_channels']} channels parsed")
    return config
