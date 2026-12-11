"""XDPPro 3.8.2_20261106 saved line cells and public CLT flags."""
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from ladder_view import LINE, decode, page_layout


def grid(wires, instructions=""):
    root = ET.Element("Module")
    nodes = ET.SubElement(root, "LadNodes")
    ET.SubElement(nodes, "CompressLines").text = wires
    ET.SubElement(nodes, "CompressLadNodes").text = instructions
    return decode(root, "")


class LadderWireLayout(unittest.TestCase):
    def test_independent_vendor_probes_and_unrecognized_code(self):
        # Dark samples from the manufacturer's isolated control screenshot.
        # Probes are upper/lower at the left boundary and center horizontal.
        for code,(up,down,horizontal) in {
                1:(1,0,0),2:(0,1,0),3:(1,1,0),10:(0,0,1),
                11:(1,0,1),12:(0,1,1),13:(1,1,1),14:(0,0,0)}.items():
            with self.subTest(code=code):
                drawing=grid(f"0:4,{code},")
                self.assertEqual(code,drawing.wires[0].code)
                _,_,items=page_layout(drawing)
                lines={tuple(round(v,5) if isinstance(v,float) else v for v in item)
                       for item in items if item[0]=="line"}
                x,y=62+128*4,105+76*.45
                self.assertEqual(bool(up),("line",x,105,x,y,LINE) in lines)
                self.assertEqual(bool(down),("line",x,y,x,105+76,LINE) in lines)
                self.assertEqual(bool(horizontal),("line",x,y,x+128,y,LINE) in lines)
                if code==14:
                    self.assertTrue(any("线码 14" in str(item) for item in items))

    def test_instruction_junctions_and_sparse_rows(self):
        drawing=grid("0:2,12,\n4:2,1,", "1:2,1,2,LD\tM0,")
        _,_,items=page_layout(drawing)
        x=62+128*2
        self.assertIn(("line",x,181,x,105+76*1.45,LINE),items)
        # There is an empty row between physical row 1 and row 4.
        self.assertIn(("line",x,333,x,105+76*3.45,LINE),items)
        self.assertFalse(any(item[0]=="line" and item[1]==x and
                             item[3]==x and item[2]<310<item[4] for item in items))
