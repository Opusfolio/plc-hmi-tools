"""Recover the explicit connection graph stored in an LD network."""
import struct

from format_reader import read_string


class BadLayout(ValueError):
    """Unsupported or inconsistent network encoding."""


class Cursor:
    def __init__(self, data, start, end):
        self.data = data
        self.pos = start
        self.end = end

    def integer(self):
        if self.pos + 4 > self.end:
            raise BadLayout("truncated field")
        value = struct.unpack_from("<i", self.data, self.pos)[0]
        self.pos += 4
        return value

    def count(self):
        n = self.integer()
        if not 0 <= n <= (self.end - self.pos) // 4:
            raise BadLayout("invalid record count")
        return n

    def text(self):
        record = read_string(self.data, self.pos)
        if record is None or record.end > self.end:
            raise BadLayout("missing Unicode field")
        self.pos = record.end
        return record.text


def read_pins(cur):
    pins = []
    for _ in range(cur.count()):
        name = cur.text()
        start = cur.pos
        operand = cur.text()
        end = cur.pos
        pins.append({"name": name, "operand": operand, "operand_offset": start, "operand_end": end,
                     "flag": cur.integer()})
    return pins


def read_element(cur):
    kind = cur.integer()
    if kind in (0, 1):
        variant = cur.integer()
        operand = cur.text()
        element = {"type": ("contact" if kind == 0 else "coil"), "kind": kind,
                   "variant": variant, "operand": operand}
        if kind == 0:
            element["auxiliary"] = cur.text()
        return element
    if kind == 2:
        name = cur.text()
        flags = [cur.integer() for _ in range(3)]
        instance = cur.text()
        signature = [cur.integer() for _ in range(2)]
        return {"type": "call", "kind": kind, "name": name, "instance": instance,
                "flags": flags, "signature": signature, "inputs": read_pins(cur),
                "outputs": read_pins(cur)}
    raise BadLayout(f"unrecognized element kind {kind}")


def read_graph(data, start, end):
    if not 0 <= start < end <= len(data):
        raise BadLayout("invalid network bounds")
    cur = Cursor(data, start + 1, end)
    flags = [data[start], cur.integer()]
    nodes = {}
    wire_references = []
    while True:
        offset = cur.pos
        node_id = cur.integer()
        if node_id == -1:
            break
        if node_id <= 0 or node_id in nodes:
            raise BadLayout(f"invalid node id {node_id}")
        kind = cur.integer()
        if kind == 1:
            node = {"type": "junction"}
            for incoming in (True, False):
                for _ in range(cur.count()):
                    other, port = cur.integer(), cur.integer()
                    source, target = (other, node_id) if incoming else (node_id, other)
                    wire_references.append((source, target, other, port))
        elif kind == 2:
            node = read_element(cur)
        else:
            raise BadLayout(f"unrecognized node category {kind}")
        node.update(id=node_id, offset=offset)
        nodes[node_id] = node
    edges = []
    for source, target, other, port in wire_references:
        if other not in nodes or nodes[other].get("kind") != port:
            raise BadLayout(f"unresolved connection {source}->{target}, subtype {port}")
        edges.append({"from": source, "to": target})
    return {"flags": flags, "nodes": list(nodes.values()), "edges": edges, "end": cur.pos}


def parse_network(data, network_header_offset, body_start, end):
    """Read the network's numbered nodes and oriented wires, or None if unsupported."""
    if not 0 <= network_header_offset < body_start:
        return None
    try:
        return read_graph(data, body_start, end)
    except BadLayout:
        return None
