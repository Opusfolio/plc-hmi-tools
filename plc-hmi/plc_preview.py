"""Summarise the verified temporary copy; all format writes stay in native backends."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def xml_values(root):
    """Index native element text and attributes by indexed path, including repeated siblings."""
    values = {}
    def visit(element, path):
        values[path] = element.text or ""
        for name, value in element.attrib.items():
            values[f"{path}/@{name}"] = value
        counts = Counter()
        for child in element:
            counts[child.tag] += 1
            visit(child, f"{path}/{child.tag}[{counts[child.tag]}]")
    visit(root, ".")
    return values


def xdp_changes(original, target, plan):
    from xdp_core import load_project

    # The writer preserves archive membership and verifies every member before returning.
    fields = []
    with ZipFile(BytesIO(original._snapshot)) as before, ZipFile(target) as after:
        for name in before.namelist():
            old, new = before.read(name), after.read(name)
            if old == new:
                continue
            try:
                left, right = xml_values(ET.fromstring(old)), xml_values(ET.fromstring(new))
            except ET.ParseError:
                left = right = {}
            changed = sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))
            if changed:
                fields.extend(dict(member=name, path=key, before=left.get(key), after=right.get(key))
                              for key in changed)
            else:
                fields.append(dict(member=name, field="member_sha256",
                                   before=sha256(old).hexdigest(), after=sha256(new).hexdigest()))
    targets = []
    updated = load_project(target)
    new_sources = {block.key: block.source for block in updated.blocks}
    config_values = {}
    for group, items in plan.items():
        if group != "source_sha256":
            for item in items:
                identity = {k: v for k, v in item.items()
                            if k not in ("source", "value", "old", "expected_block_sha256")}
                row = dict(operation=group, target=identity)
                if group == "st":
                    block = original.get_block(item["block"])
                    row.update(before=block.source, after=new_sources.get(block.key))
                elif group == "config":
                    member = item["member"]
                    if member not in config_values:
                        config_values[member] = {f.path: f.value for f in updated.config_fields(member)}
                    row.update(before=item["old"], after=config_values[member].get(item["path"]))
                targets.append(row)
    return {"targets": targets, "changes": fields}


def scprj_changes(original, updated, plan):
    from writer import unique
    from lad_pins import locate
    rows = []
    for edit in plan.get("st", []):
        old = unique(original.programs, edit["block"], "ST")
        new = unique(updated.programs, edit["block"], "ST")
        rows.append(dict(operation="st", block=new["name"], before=old["source"], after=new["source"]))
    for edit in plan.get("globals", []):
        table = unique(updated.configuration["global_tables"], edit["table"], "变量表")
        var = unique(table["variables"], edit["name"], "变量")
        rows.append(dict(operation="globals", table=table["name"], name=var["name"], before=None,
                         after={key: var[key] for key in ("type", "address", "initial_value", "comment")}))
    for edit in plan.get("lad", []):
        block = unique(updated.programs, edit["block"], "LAD")
        net, = (n for n in block["networks"] if n["title"] == edit["title"])
        rows.append(dict(operation="lad", block=block["name"], network=net["number"], title=net["title"],
                         before=None, after=[n["operand"] for n in net["layout"]["nodes"] if n["type"] != "junction"]))
    for edit in plan.get("lad_pins", []):
        old = locate(original, edit)[3]
        new = locate(updated, edit)[3]
        target = {k: edit[k] for k in ("block", "network", "node", "instruction", "instance", "direction", "pin")}
        rows.append(dict(operation="lad_pins", **target, before=old["operand"], after=new["operand"]))
    return rows
