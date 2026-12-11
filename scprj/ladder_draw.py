"""Present the stored LD connection graph. Screen positions are computed here."""
from html import escape
import math
import unicodedata


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in text)


def _short(text, limit=36):
    width = 0
    for i, c in enumerate(text):
        width += _width(c)
        if width > limit:
            return text[:i] + "…"
    return text


def node_labels(node):
    """Return the two visible diagram labels; full text remains in block details."""
    category = node.get("type", "")
    if category == "junction":
        return (f"J{node['id']}", "")
    if category == "call":
        return (_short(node.get("name") or "调用"), _short(node.get("instance", "")))
    name = {"contact": "触点", "coil": "线圈"}.get(category, category)
    return (f"{name} · 类型 {node.get('variant', '?')}", _short(node.get("operand", "")))


def node_size(node):
    """Return (width, height) for the node's visible body in diagram units."""
    if node["type"] == "junction":
        return 12, 12
    labels = node_labels(node)
    return max(96, 16 + max(map(_width, labels)) * 8), 54


def graph_positions(layout):
    """Map node ID to center (x,y), arranging parallel branches in separate rows."""
    nodes = {n["id"]: n for n in layout.get("nodes", [])}
    if not nodes:
        return {}
    predecessors = {i: set() for i in nodes}
    successors = {i: set() for i in nodes}
    for edge in layout.get("edges", []):
        a, b = edge["from"], edge["to"]
        if a in nodes and b in nodes:
            successors[a].add(b)
            predecessors[b].add(a)
    block_order = {i: n for n, i in enumerate(nodes)}
    indegrees = {i: len(source) for i, source in predecessors.items()}
    layer = [i for i in nodes if not indegrees[i]]
    layers = []
    seen = set()
    while layer:
        layers.append(layer)
        seen.update(layer)
        ready = []
        for source in layer:
            for target in successors[source]:
                indegrees[target] -= 1
                if not indegrees[target]:
                    ready.append(target)
        layer = sorted(ready, key=block_order.get)
    # Preserve every node if a different file contains a cycle. Its stored
    # edges still define the graph; the position fallback does not infer wires.
    remaining = [i for i in nodes if i not in seen]
    layers.extend(remaining[i:i+4] for i in range(0, len(remaining), 4))
    max_rows = max(map(len, layers))
    positions = {}
    start_x = 26
    for col in layers:
        width = max(max(32, node_size(nodes[i])[0]) for i in col)
        x = start_x + width / 2
        y = 66 + 44 * (max_rows - len(col))
        for row, node_id in enumerate(col):
            positions[node_id] = (x, y + 88 * row)
        start_x += width + 52
    return positions


def wire_points(source, target, positions):
    """Return an orthogonal polyline directed from source to target."""
    x1, y1 = positions[source["id"]]
    x2, y2 = positions[target["id"]]
    w1, h1 = node_size(source)
    w2, h2 = node_size(target)
    if x2 > x1:
        a, b = x1 + w1 / 2, x2 - w2 / 2
        middle = (a + b) / 2
        return [(a, y1), (middle, y1), (middle, y2), (b, y2)]
    route_y = min(y1 - h1 / 2, y2 - h2 / 2) - 18
    return [(x1 + w1 / 2, y1), (x1 + w1 / 2 + 8, y1),
            (x1 + w1 / 2 + 8, route_y), (x2 - w2 / 2 - 8, route_y),
            (x2 - w2 / 2 - 8, y2), (x2 - w2 / 2, y2)]


def graph_size(layout, positions):
    if not positions:
        return 120, 72
    nodes = layout["nodes"]
    width = max(positions[n["id"]][0] + node_size(n)[0] / 2 for n in nodes)
    height = max(positions[n["id"]][1] + max(24, node_size(n)[1] / 2) for n in nodes)
    return math.ceil(width + 24), math.ceil(height + 16)


def _xml(value):
    # MFC strings can include controls which are illegal XML 1.0 characters.
    return escape("".join(c for c in str(value) if ord(c) >= 32 or c in "\n\t\r"))


def network_svg(layout):
    """Return standalone SVG of all resolved nodes and wires; no external assets."""
    positions = graph_positions(layout)
    nodes = {n["id"]: n for n in layout.get("nodes", [])}
    width, height = graph_size(layout, positions)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="梯形图连接关系" '
             f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
             'font-family="Segoe UI, Microsoft YaHei, sans-serif">',
             '<title>梯形图连接关系</title>']
    for edge in layout.get("edges", []):
        source, target = nodes.get(edge["from"]), nodes.get(edge["to"])
        if source is None or target is None:
            continue
        points = wire_points(source, target, positions)
        coords = " ".join(f"{x:g},{y:g}" for x, y in points)
        ax, ay = points[-1]
        parts.append(f'<g><title>{source["id"]} → {target["id"]}</title>'
                     f'<polyline points="{coords}" fill="none" stroke="#576b79" stroke-width="1.6"/>'
                     f'<path d="M {ax-5:g} {ay-3:g} L {ax:g} {ay:g} L {ax-5:g} {ay+3:g}" '
                     'fill="none" stroke="#576b79" stroke-width="1.5"/></g>')
    for i, node in nodes.items():
        x, y = positions[i]
        title, subtitle = node_labels(node)
        if node["type"] == "junction":
            parts.append(f'<g><circle cx="{x:g}" cy="{y:g}" r="5" fill="#394d5e"/>'
                         f'<text x="{x:g}" y="{y+21:g}" text-anchor="middle" fill="#405668" '
                         f'font-size="11">{_xml(title)}</text></g>')
            continue
        w, h = node_size(node)
        detail = "\n".join(str(v) for v in (node.get("name"), node.get("operand"), node.get("instance")) if v)
        parts.append(f'<g><title>{_xml(detail)}</title>'
                     f'<rect x="{x-w/2:g}" y="{y-h/2:g}" width="{w}" height="{h}" rx="4" '
                     'fill="#f6f9fc" stroke="#718597"/>'
                     f'<text x="{x:g}" y="{y-3 if subtitle else y+5:g}" text-anchor="middle" '
                     f'fill="#173746" font-size="13" font-weight="600">{_xml(title)}</text>')
        if subtitle:
            parts.append(f'<text x="{x:g}" y="{y+15:g}" text-anchor="middle" fill="#334b57" '
                         f'font-size="12">{_xml(subtitle)}</text>')
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)
