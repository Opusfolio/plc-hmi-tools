"""Fixture tests for the serialized LD graph, independent of a PLC or editor."""
from pathlib import Path
import struct
import unittest
import xml.etree.ElementTree as ET

from format_reader import STRING_MARK
from ladder_draw import graph_positions, network_svg
from ladder_layout import parse_network


def fields(*values):
    return struct.pack(f"<{len(values)}i", *values)


def string(text):
    data = text.encode("utf-16-le")
    return STRING_MARK + bytes([len(data) // 2]) + data


def parallel():
    return (b"\0" * 13 + b"\x01" + fields(0) +
            fields(1, 1, 0, 2, 2, 0, 3, 0) +
            fields(2, 2, 0, 0) + string("A<&") + string("") +
            fields(3, 2, 0, 1) + string("B") + string("") +
            fields(4, 1, 2, 2, 0, 3, 0, 0) + fields(-1))


class LadderTests(unittest.TestCase):
    def test_parallel_branches_and_operands(self):
        data = parallel()
        graph = parse_network(data, 0, 13, len(data))
        self.assertEqual(graph["end"], len(data))
        self.assertEqual([(e["from"], e["to"]) for e in graph["edges"]],
                         [(1, 2), (1, 3), (2, 4), (3, 4)])
        self.assertEqual(graph["nodes"][1]["operand"], "A<&")
        self.assertEqual(graph["nodes"][2]["variant"], 1)
        pos = graph_positions(graph)
        self.assertEqual(pos[2][0], pos[3][0])
        self.assertNotEqual(pos[2][1], pos[3][1])
        root = ET.fromstring(network_svg(graph))
        ns = {"s": "http://www.w3.org/2000/svg"}
        self.assertEqual(len(root.findall(".//s:polyline", ns)), 4)
        self.assertIn("A<&", "".join(root.itertext()))

    def test_invalid_or_unsupported_rung(self):
        data = parallel()
        for damaged in (data[:-4], data[:-20] + fields(99, 0, 3, 0, 0, -1)):
            self.assertIsNone(parse_network(damaged, 0, 13, len(damaged)))


if __name__ == "__main__":
    unittest.main()
