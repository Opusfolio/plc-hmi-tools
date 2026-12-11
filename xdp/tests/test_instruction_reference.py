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
        self.assertIn("MotionType",reference("BMC_A_PLSR")["unconfirmed_pin_types"])
        self.assertEqual([],reference("A_MOVEZEROPOSITION")["body_name_hits"])
        self.assertIn('BMC_A_GEARIN',reference()['handbook_library_name_only'])

    def test_st_locations_ignore_strings_and_nested_comments(self):
        st = """(* IF ' (* IF *) // *)Flag := 'IF'; // IF
IF enabled THEN value := prefixIF + 1; END_IF;"""
        found = [(pos,word) for pos,word in _st_tokens(st) if word == "IF"]
        self.assertEqual([(st.index("IF enabled"), "IF")], found)
        self.assertEqual(sum(w==":=" for _,w in _st_tokens(st)), 2)
