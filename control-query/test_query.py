"""Cross-format selection rules. No vendor program or real project required."""
from collections import defaultdict
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock


cli = runpy.run_path(str(Path(__file__).with_name("__main__.py")))


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.parse = cli["filters"]().parse_args
        self.button = dict(page=7, object_id="8", bounds=[[390, 230, 20, 20]], actions=[
            dict(event="PressStates", numbered_target_page=1),
            dict(event="ReleaseStates", numbered_target_page=2)])

    def test_filters_must_match_one_action(self):
        matches = cli["action_matches"]
        self.assertTrue(matches(self.button, "PressStates", 1))
        self.assertFalse(matches(self.button, "PressStates", 2))
        self.assertTrue(matches(self.button, "ReleaseStates", 2))
        self.assertFalse(matches(dict(switch_to=2), "ReleaseStates", 2))
        self.assertTrue(matches(dict(switch_to=2), None, 2))

    def test_count_before_limit_and_bounds(self):
        rows = [dict(self.button, object_id=str(i)) for i in (0, 4, 8)]
        def find(x):
            return cli["query"](rows, defaultdict(list),
                                self.parse(["--at", str(x), "240", "--limit", "1"]))
        self.assertEqual(find(390)["match_count"], 3)
        self.assertEqual(len(find(400)["candidates"]), 1)
        self.assertEqual(find(410)["match_count"], 0)

    def test_mixed_queries_have_one_snapshot(self):
        reader = Mock()
        project = Path("test.HMI")
        queries = [self.parse(["--page", "10", "--object-id", "655361", "--type", "54"]),
                   self.parse(["--page", "10", "--type", "54"])]
        cli["read_snapshot"](reader, project, queries)
        reader.assert_called_once_with(project, 10, object_id=None, control_type="54")
        reader.reset_mock()
        cli["read_snapshot"](reader, project, queries[:1])
        reader.assert_called_once_with(project, 10, object_id="655361", control_type="54")
        reader.reset_mock()
        path = Path("test.xjp")
        cli["read_snapshot"](reader, path, queries + [self.parse(["--page", "7"])])
        reader.assert_called_once_with(path, None)

    def test_intersection_excludes_touching_edges(self):
        for left, count in [(409,1),(410,0),(389,0)]:
            q = self.parse(['--intersects',str(left),'239','1','2'])
            self.assertEqual(cli['query']([self.button], defaultdict(list), q)['match_count'],count)

    def test_binding_and_role_must_match_one_record(self):
        row = dict(self.button, bindings=[dict(role='读取',address='12',reference=1),
                                          dict(role='写入',address='10',reference=2)])
        q = self.parse(['--role','写入','--binding','12'])
        self.assertEqual(cli['query']([row], defaultdict(list), q)['match_count'], 0)
        q.binding = '10'
        result = cli['query']([row], defaultdict(list), q)
        self.assertEqual(result['match_count'], 1)
        peer = dict(row, page=2, bindings=[dict(role='读取',reference=2)])
        scope = cli['binding_scope']([row,peer],[result])
        self.assertEqual([x['count'] for x in scope], [1,2])

    def test_nested_exports_and_mismatch(self):
        from variable_lookup import labels
        name, entries = labels(b'<HMI_Label><Header><ProjectName>P</ProjectName></Header>'
            b'<Table plc="PLC1" name="T"><Variable name="x"><Element name="a" mapAddress="D0"/>'
            b'<Element name="a" mapAddress="D1"/></Variable></Table></HMI_Label>')
        self.assertEqual(name, 'P')
        self.assertEqual(len(entries['PLC1','T','x','a']), 2)
        with self.assertRaises(ValueError):
            labels(b'<Table/>')

    def test_same_number_different_page(self):
        fields = [dict(page=p, object_id="8", field="text:0", value=str(p), kind="text")
                  for p in (7, 8)]
        candidates = cli["query"]([self.button, dict(self.button, page=8)],
                                  cli["field_index"](fields), self.parse(["--page", "7"]))
        self.assertEqual(candidates["match_count"], 1)
        self.assertEqual(candidates["candidates"][0]["fields"][0]["value"], "7")
