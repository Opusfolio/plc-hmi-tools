import unittest

from lad_pins import interface, literal_type_ok


class TypeTests(unittest.TestCase):
    def test_buffer_addresses_are_not_scalar_literals(self):
        node=dict(id=1,name="Socket_Send",instance="fb",inputs=[])
        pin=dict(name="SendAddr",operand="%MB10",flag=0)
        with self.assertRaisesRegex(ValueError, "存储地址"):
            interface({"edges":[]},node,pin,"inputs",[dict(name="fb",type="Socket_Send")])

    def test_input_type_and_range(self):
        for value,typ in [("USINT#255","USINT"),("-128","SINT"),("1.2e-3","REAL"),
                          ("T#0.5s","TIME"),("BOOL#false","BOOL"),("WORD#65535","WORD")]:
            self.assertTrue(literal_type_ok(value,typ), (value,typ))
        for value,typ in [("256","USINT"),("-1","UINT"),("DINT#4","USINT"),("1E65","REAL"),
                          ("T#0.1ns","TIME"),("xxx","BOOL"),("32768","INT")]:
            self.assertFalse(literal_type_ok(value,typ), (value,typ))
