from hashlib import sha256
from types import SimpleNamespace
import unittest

from instructions import SOFTWARE, ST_ARITHMETIC, find_instruction, instruction, instruction_sites, reference


class InstructionReferenceTests(unittest.TestCase):
    def test_every_entry_has_a_version_interface_example_and_source(self):
        rows = reference()["instructions"]
        self.assertEqual(len({r["name"].casefold() for r in rows}), 621)
        for row in rows:
            with self.subTest(name=row["name"]):
                self.assertEqual(row["software"], SOFTWARE)
                self.assertTrue(row.get("help_file") or row.get("pdf_section"))
                self.assertTrue(row["function"] and row["example"] and row["pins"])
                for pin in row["pins"]:
                    self.assertTrue(pin.get("types") or pin.get("type"))

    def test_help_discrepancies_and_known_alias(self):
        self.assertEqual(instruction("PID")["pdf_section"], "2.12.4")
        self.assertEqual(instruction("MC_AxesGroupReadActualPosition")["name"], "MC_AxesGroupReadActualPos")
        tappet = instruction("MC_SetCamTappet")
        pins = {p["name"]: p for p in tappet["pins"]}
        self.assertEqual(pins["MasterPos"]["role"], "输入")
        self.assertEqual(pins["PositiveCross"]["types"], ["TappetCrossMode"])
        self.assertFalse(instruction("Mds_UserDefine")["models"]["library_groups"])
        self.assertTrue(instruction("Serial_UserDefine")["models"]["library_groups"])

    def test_location_is_token_based_and_hashes_the_saved_source(self):
        source = "(* outer (* fb1() *) *)\r\r\nmsg := 'fb1()'; // fb1()\r\r\nIF a AND (b >= c) THEN fb1(IN:=b, Q=>q); END_IF;"
        block = dict(name="main", language="ST", offset=7, source=source, variables=[dict(name="fb1", type="TON")])
        project = SimpleNamespace(programs=[block], configuration={}, container={"file_sha256": "sample"})
        result = find_instruction(project, "ton")
        self.assertEqual(result["match_count"], 1)
        site = result["matches"][0]
        self.assertEqual((site["line"], site["column"], site["call"]), (3, 24, "fb1"))
        self.assertEqual(site["block_sha256"], sha256(source.encode()).hexdigest())
        self.assertEqual(find_instruction(project, "and")["matches"][0]["operator"], "AND")
        self.assertEqual(find_instruction(project, "ge")["matches"][0]["operator"], ">=")
        for name in ("eq", "gt", "if"):
            self.assertEqual(find_instruction(project, name)["match_count"], 0)

    def test_distinguishes_two_instances_and_networks(self):
        def network(number):
            node = dict(type="call", id=1, instance=f"timer{number}", name="TON")
            return dict(number=number, offset=number*100, layout=dict(nodes=[node]))

        project = SimpleNamespace(programs=[dict(name="timing",language="LD",offset=5,networks=[network(1),network(2)])],
                                  configuration={},container={"file_sha256":"sample"},lad_sha256=lambda block:"sample block")
        self.assertEqual(find_instruction(project, "ton")["match_count"], 2)
        result = find_instruction(project, "timer2")
        self.assertEqual(result["match_count"], 1)
        self.assertEqual(result["matches"][0]["network"], 2)

    def test_every_arithmetic_example_is_locatable(self):
        for name in ST_ARITHMETIC.values():
            source = instruction(name)["example"]["code"]
            block = dict(name="example", language="ST", offset=3, source=source)
            project = SimpleNamespace(programs=[block], configuration={}, container={"file_sha256":"sample"})
            with self.subTest(name=name, source=source):
                self.assertEqual(find_instruction(project, name)["match_count"], 1)

    def test_arithmetic_positions_and_literals(self):
        cases = [
            ("x := (+n * -k) / -(n + x-y);", ["*", "/", "+", "-"]),
            ("x := a**-2 + a * b;", ["**", "+", "*"]),
            ("x := 1E-5 + 1.2E+3 - LREAL#-3.5E-11;", ["+", "-"]),
            ("x := -2 + INT#-1 - -3 + DINT#16#FA_C0;", ["+", "-", "+"]),
            ("t := T#-1d2h_3m4.5s + TIME#1ms - T#2us;", ["+", "-"]),
            ("d := DATE#2026-12-10-D#2026-12-09;", ["-"]),
            ("d := DT#2026-12-10-18:01:02.001 - DATE_AND_TIME#2026-01-02-03:04:05;", ["-"]),
            ("t := TIME_OF_DAY#12:04:03.1-TOD#12:00:00;", ["-"]),
            ("CASE value OF -3..-1: q := -3; 2..+5: q := +2; END_CASE;", []),
            ("r := x / (* (* / *) - *) -y; // a + b\n {foo - 1} s := 'a - b';", ["/"]),
            ('x := "a $"+ b"; /* orphan / + - */ i := 0;', []),
            ("y := ptr^*arr[i-1] + %MW3;", ["*", "-", "+"]),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                block = dict(name="main", language="ST", offset=0, source=source)
                project = SimpleNamespace(programs=[block], configuration={})
                actual=[]
                for _, site in instruction_sites(project):
                    if site.get("name") not in ST_ARITHMETIC.values():
                        continue
                    column = site["column"]-1
                    op = site["operator"]
                    self.assertEqual(site["source_line"][column:column+len(op)], op)
                    actual.append(op)
                self.assertEqual(actual, expected)
