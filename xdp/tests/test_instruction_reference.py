"""XDPPro 3.8.2_20261106 reference/lookup regressions."""
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from instruction_reference import _st_tokens, reference


class InstructionReference(unittest.TestCase):
    def test_models_and_example_sources_are_scoped(self):
        self.assertNotIn('LD$>', reference()['handbook'])
        cmp16 = str(reference('LD=')['models'])
        cmp64 = str(reference('QLD=')['models'])
        self.assertIn('XD 全系列', cmp16)
        self.assertNotIn('XD 全系列', cmp64)
        self.assertIn('XL5H', cmp64)
        tmr = reference('tmr')
        self.assertIn('条件导通后', tmr['execution'][0]['condition'])
        self.assertIn('手册', tmr['example']['kind'])
        self.assertTrue(tmr['manual_sections'])
        self.assertIn('已用样本验证', tmr['capabilities'])
        mover = reference('BMC_A_MoveR')
        self.assertEqual(16,len(mover["pins"]))
        self.assertEqual(["Execute","Axis","Pos"],[p["name"] for p in mover["pins"][:3]])
        self.assertEqual([],mover["unconfirmed_pin_types"])
        self.assertEqual([], reference("BMC_A_PLSR")["unconfirmed_pin_types"])
        self.assertEqual([],reference("A_MOVEZEROPOSITION")["body_name_hits"])
        self.assertIn('BMC_A_GEARIN',reference()['handbook_library_name_only'])

    def test_st_locations_ignore_strings_and_nested_comments(self):
        st = """(* IF ' (* IF *) // *)Flag := 'IF'; // IF
IF enabled THEN value := prefixIF + 1; END_IF;"""
        found = [(pos,word) for pos,word in _st_tokens(st) if word == "IF"]
        self.assertEqual([(st.index("IF enabled"), "IF")], found)
        self.assertEqual(sum(w==":=" for _,w in _st_tokens(st)), 2)

    def test_pin_evidence_distinguishes_registers_members_and_declarations(self):
        plsr = reference('BMC_A_PLSR')
        registers = {pin['name']:pin['related_lad_parameter'] for pin in plsr['pins']
                     if 'related_lad_parameter' in pin}
        self.assertEqual(15, len(registers))
        self.assertEqual('S1+5', registers['AccTime']['address'])
        self.assertEqual(173, registers['CurSegment']['pdf_page'])
        reset = {p['name']:p for p in reference('BMC_A_Reset')['pins']}
        self.assertEqual('UINT', reset['ErrCode']['observed_types'][0]['type'])
        self.assertEqual(7, reset['Execute']['observed_types'][0]['exports'])
        self.assertNotIn('observed_types', reset['Axis'])
        cutter = {p['name']:p for p in reference('RC_RotatingCutter')['pins']}
        self.assertEqual('UINT', cutter['ErrorID']['type'])
        self.assertIn('35 页', cutter['ErrorID']['source'])

    def test_library_pin_order_and_types_match_public_rows(self):
        declarations = {
            "BMC_A_PLSR": ("V1.1.2", 1, 7, [
                ("Execute", "BOOL"), ("Axis", "BMC_AXIS_REF"), ("SegmentTotal", "UDINT"),
                ("pPLSRData", "BMC_AXIS_PLSRDATA*"), ("MotionType", "UDINT"), ("StartSegment", "UDINT"),
                ("AccDecType", "UINT"), ("AccTime", "UINT"), ("DecTime", "UINT"),
                ("StartVel", "LREAL"), ("EndVel", "LREAL"), ("DefaultVel", "LREAL"),
                ("SendMode", "UINT"), ("ErrCode", "UINT"), ("CurSegment", "UINT"),
                ("Done", "BOOL"), ("Busy", "BOOL"), ("Active", "BOOL"), ("Abort", "BOOL"), ("Err", "BOOL"),
            ]),
            "BMC_A_Reset": ("V1.1.2", 1, 4, [
                ("Execute", "BOOL"), ("Axis", "BMC_AXIS_REF"), ("ErrCode", "UINT"),
                ("Done", "BOOL"), ("Busy", "BOOL"), ("Err", "BOOL"),
            ]),
            "RC_RotatingCutter": ("V1.0.21", 2, 4, [
                ("Enable", "BOOL"), ("MasterAxis", "BMC_AXIS_REF"), ("SlaveAxis", "BMC_AXIS_REF"),
                ("InData", "RC_INPARAM"), ("InBit", "RC_INBIT"), ("InConfig", "RC_INCONFIG"),
                ("InProbe", "RC_PROBECONFIG"), ("OutBit", "RC_OUTBIT"), ("Error", "BOOL"),
                ("ErrorID", "UINT"), ("OutData", "RC_OUTDATA"),
            ]),
        }
        for name, (version, refs, outputs, rows) in declarations.items():
            with self.subTest(pou=name):
                record = reference(name)
                declaration = record["pin_declaration"]
                self.assertEqual((version, name), (declaration["library_version"], declaration["pou_name"]))
                self.assertEqual([], record["unconfirmed_pin_types"])
                pins = record["pins"]
                self.assertEqual(rows, [(pin["name"], pin["type"]) for pin in pins])
                self.assertEqual(list(range(1, len(rows)+1)), [pin["declaration_row"] for pin in pins])
                directions = ["VAR_INPUT"] + ["VAR_IN_OUT"] * refs
                directions += ["VAR_INPUT"] * (len(rows) - len(directions) - outputs)
                directions += ["VAR_OUTPUT"] * outputs
                self.assertEqual(directions, [pin["io"] for pin in pins])
