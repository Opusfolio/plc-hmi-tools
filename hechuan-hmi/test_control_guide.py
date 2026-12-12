import unittest
import sqlite3
from unittest.mock import patch

from control_guide import BASELINE, catalog, guide, inspect_control, locate, locate_setting


class ControlGuideTests(unittest.TestCase):
    def test_unverified_menu_entries_have_model_evidence_but_no_setting_mapping(self):
        for name in ('背景备份', '操作记录打印', 'SQL查询', 'SQL查询检视'):
            with self.subTest(name=name):
                card, = guide(name)['entries']
                availability = card['sample_verification']['availability']
                self.assertIn('V511P', availability['tested_disabled_models'])
                self.assertFalse(availability['enablement_confirmed'])
                with self.assertRaisesRegex(ValueError, '尚无已验证'):
                    locate_setting('x', name)

    def test_printer_rejects_duplicate_keys_and_setting_ids_must_be_unique(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE hmi_table(HTY TEXT, HMI TEXT)')
        db.execute('INSERT INTO hmi_table VALUES(?,?)', ('Panel', '{"HPT":"A","HPT":"B"}'))
        db.execute('CREATE TABLE history_table(EID INT)')
        db.executemany('INSERT INTO history_table VALUES(?)', [(6,), (6,)])
        db.commit()
        member = {'name': 'Cell.db', 'data': db.serialize()}
        db.close()
        with patch('writer._read_source', return_value=(None, b'fixture')), \
                patch('writer._package', return_value=(b'', [member], {})):
            with self.assertRaisesRegex(ValueError, '键重复'):
                locate_setting('x', '打印机型号')
            with self.assertRaisesRegex(ValueError, '多个相同记录号'):
                locate_setting('x', '资料取样', '6')

    def test_project_model_and_printer_use_actual_rowid_and_only_verified_fields(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE hmi_table(HTY TEXT, HMI TEXT)')
        db.execute('INSERT INTO hmi_table(rowid, HTY, HMI) VALUES(7, ?, ?)',
                   ('Synthetic', '{"HPT":"Printer","HPR":{"HBR":19200,"extra":"omit"},"other":42}'))
        db.commit()
        member = {'name': 'Cell.db', 'data': db.serialize()}
        db.close()
        with patch('writer._read_source', return_value=(None, b'fixture')), \
                patch('writer._package', return_value=(b'', [member], {})):
            self.assertEqual(locate_setting('x', 'HMI型号', '7')['records'],
                             [{'record_id': 7, 'properties': {'HTY': 'Synthetic'}}])
            self.assertEqual(locate_setting('x', '打印机型号', '7')['records'][0]['properties'],
                             {'HPT': 'Printer', 'HPR': {'HBR': 19200}})
            self.assertEqual(locate_setting('x', '打印机型号', '007')['match_count'], 0)

    def test_project_settings_use_their_own_database_and_record_id(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE recipeInfo_table(ItemIndex INT, RecipeName TEXT)')
        db.execute('INSERT INTO recipeInfo_table VALUES(7, ?)', ('合成配方',))
        db.commit()
        recipe = {'name':'recipe.db', 'data':db.serialize()}
        db.close()
        with patch('writer._read_source', return_value=(None,b'fixture')), \
                patch('writer._package', return_value=(b'', [recipe], {})):
            settings = locate_setting('fixture','配方数据库')
            self.assertTrue(settings['table_present'])
            self.assertEqual((settings['member'],settings['records'][0]['record_id']),('recipe.db',7))
            self.assertFalse(locate_setting('fixture','事件登录')['table_present'])
            with self.assertRaisesRegex(ValueError, '尚无已验证'):
                locate_setting('fixture','备份(背景)')

    def test_global_settings_return_only_the_calibrated_column(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE wholepara_table(OPA TEXT, RBA TEXT, unrelated TEXT)')
        db.execute('INSERT INTO wholepara_table VALUES(?,?,?)',
                   ('[1,1000,0,0,79,80]','[["",1,1,2,3,3,0,0,0,[]]]','unrelated-value'))
        db.commit()
        member = {'name':'Cell.db', 'data':db.serialize()}
        db.close()
        with patch('writer._read_source', return_value=(None,b'fixture')), \
                patch('writer._package', return_value=(b'',[member],{})):
            operation = locate_setting('fixture','操作记录设置')
            transfer = locate_setting('fixture','资料传输(背景)')
        self.assertEqual(operation['records'][0]['properties']['maximum_records'],1000)
        self.assertEqual(transfer['records'][0]['record_id'],1)
        self.assertNotIn('unrelated-value',str((operation,transfer)))

    def test_catalog_entries_and_primary_sources(self):
        data = catalog()
        entries = data['entries']
        self.assertEqual(len(entries), data['count'])
        self.assertEqual(len({entry['name'] for entry in entries}), len(entries))
        for entry in entries:
            with self.subTest(control=entry['name']):
                self.assertEqual(entry['software'], BASELINE)
                self.assertGreaterEqual(len(entry['properties']), 2)
                self.assertEqual(guide(entry['name'])['entries'], [entry])
                for key in ('minimum_example', 'binding_state_event', 'sources', 'vendor_support',
                            'tool_read', 'tool_write', 'sample_verification'):
                    self.assertTrue(entry[key])
                self.assertNotIn('<', entry['sources'][0]['chapter'])
        self.assertEqual(guide('复合式多功能按钮')['entries'][0]['name'], '复合式按钮')
        self.assertEqual(guide('功能键')['entries'][0]['sources'][0]['chapter'], '功能键')

    def test_same_name_overlap_and_inactive_function_mode(self):
        candidates = []
        for page, eid, mode in [(1, '10', 0), (2, '20', 0), (2, '21', 4)]:
            details = inspect_control(11, {'ESI': 0}, {'CTP': {'FBN': 3, 'FFF': mode}}, {})
            candidates.append(dict(details, object_id=eid, page=page, bounds=[[0, 0, 20, 10]]))
        with patch('writer.read_controls', return_value=('synthetic', candidates, [])):
            self.assertEqual(locate('synthetic', 'FK_0')['match_count'], 3)
            self.assertEqual(locate('synthetic', '功能键', point=(20, 5))['match_count'], 0)
            self.assertEqual(locate('synthetic', 'FK_0', switch=3, object_id='20', point=(19, 9))
                             ['candidates'][0]['name'], 'FK_0')
            self.assertEqual(locate('synthetic', '功能键', switch=3)['match_count'], 2)

    def test_missing_or_ambiguous_names_and_input_modes(self):
        display = inspect_control(15, {'ESI': 2}, {'CTP': {'IEF': 0}}, {})
        edit = inspect_control(15, {'ESI': 2}, {'CTP': {'IEF': 1}}, {})
        self.assertEqual((display['object_name'], edit['object_name']), ('ND_2', 'NE_2'))
        self.assertIsNone(inspect_control(15, {}, {'CTP': {'IEF': 1}}, {})['object_name'])
        with patch('writer.read_controls', return_value=('synthetic', [
                dict(display, page=1, object_id='1'), dict(edit, page=1, object_id='2')], [])):
            self.assertEqual(locate('synthetic', '数值输入')['candidates'][0]['object_id'], '2')
            self.assertEqual(locate('synthetic', '数值显示')['candidates'][0]['object_id'], '1')
            self.assertEqual(locate('synthetic', '矩形')['match_count'], 0)
            with self.assertRaisesRegex(ValueError, '未建立唯一'):
                locate('synthetic', '微信二维码显示')

    def test_eight_vendor_geometry_modes_and_family_lookup(self):
        shapes = ['直线', '自由线', '连接线', '弧', '椭圆/圆', '扇形', '矩形', '多边形']
        candidates = []
        for mode, name in enumerate(shapes):
            item = inspect_control(54, {'ESI': mode + 10}, {'CTP': {'MOD': mode}}, {})
            self.assertEqual((item['type_name'], item['object_name']), (name, f'DW_{mode + 10}'))
            candidates.append(dict(item, type=54, page=1, object_id=str(mode)))
        with patch('writer.read_controls', return_value=('synthetic', candidates, [])):
            self.assertEqual(locate('synthetic','几何图形')['match_count'], 8)
            self.assertEqual(locate('synthetic','矩形')['candidates'][0]['object_id'], '6')
        self.assertIsNone(inspect_control(54,{'ESI': 1},{'CTP':{'MOD':True}}, {})['object_name'])

    def test_two_scale_menu_entries_share_one_saved_type(self):
        obj = inspect_control(18,{'ESI': 2},{'CTP':{}},{})
        self.assertEqual((obj['type_name'],obj['object_name']), ('动态刻度','DS_2'))
        with patch('writer.read_controls', return_value=('synthetic',[dict(obj,type=18,page=10,object_id='8')],[])):
            self.assertEqual(locate('synthetic','刻度'),locate('synthetic','动态刻度'))
