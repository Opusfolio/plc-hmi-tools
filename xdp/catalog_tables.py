"""Column values for XML objects that do not have a dedicated engineering view."""
from collections import Counter


def field_value(element):
    if len(element):
        return f"{len(element)} 项"
    return element.text or ""


def record_keys(children):
    if not children or any(row.tag != children[0].tag for row in children):
        return ()
    keys = tuple(dict.fromkeys(field.tag for row in children for field in row))
    if len(keys) > 24 or any(len(set(f.tag for f in row)) != len(row) for row in children):
        return ()
    return keys


def has_additional_xml(element):
    children = list(element)
    if not children:
        return False
    if all(child.tag == children[0].tag and not len(child) for child in children):
        return bool(element.attrib or any(child.attrib for child in children))
    if record_keys(children):
        return bool(element.attrib or any(row.attrib or (row.text or "").strip() or
                    any(len(field) or field.attrib for field in row) for row in children))
    return any((node is not element and len(node) > 16) or (len(node) and (node.text or "").strip())
               for node in element.iter())


def xml_table(element):
    """Render repeated records as rows, other XML objects as field/value pairs."""
    children = list(element)
    if children and all(child.tag == children[0].tag for child in children):
        if all(not len(child) for child in children):
            return ("序号（从 0 起）", children[0].tag), tuple(
                (str(i), child.text or "") for i, child in enumerate(children))
        keys = record_keys(children)
        if keys:
            rows = []
            for item in children:
                record = {field.tag: field_value(field) for field in item}
                rows.append(tuple(record.get(key, "") for key in keys))
            return keys, tuple(rows)
    rows = []

    def collect(node, path):
        for attr, val in node.attrib.items():
            rows.append((f"{path}/@{attr}".lstrip("/"), val))
        if not len(node):
            rows.append((path or node.tag, node.text or ""))
            return
        if path and len(node) > 16:
            rows.append((path, field_value(node)))
            return
        counts = Counter(child.tag for child in node)
        seen = Counter()
        for child in node:
            tag = child.tag
            seen[tag] += 1
            label = f"{tag}[{seen[tag]}]" if counts[tag] > 1 else tag
            collect(child, f"{path}/{label}" if path else label)

    collect(element, "")
    return ("字段", "值"), tuple(rows)
