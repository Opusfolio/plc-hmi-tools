"""TouchWin Pro 2.4.1.260820r · isolated event leaves and direct display bindings."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from control_guide import find_controls
from xjp_writer import load_snapshot, read_controls, save_copy, WriterError


def button(name, target=2):
    switch = {'$type': 'Hmi.Units.Component.FunctionKey.SwitchScreenKeyFunc',
              'Name': 'SwitchScreen', 'Func': 4, 'Action': 2, 'WinNo': target, 'PswUsed': False}
    notify = {'$type': 'Hmi.Units.Component.FunctionKey.SetCoilKeyFunc',
              'Name': 'SetCoil', 'Func': 0, 'Opt': 1, 'PromptNoPerm': False}
    return {'$type': 'Hmi.Units.Component.FunctionKey.FunctionKeyControl',
            'Property': {'$type': 'Hmi.Units.Component.FunctionKey.FunctionKeyUnit, Hmi.Units.Component',
                         'WinNo': 1, 'CtrlName': name, 'PressStates': [switch],
                         'ReleaseStates': [notify],
                         'Txt': {'DefaultText': ['Stop', 'Go'], 'LabelName': 'Mode', 'Id': 8}}}


def display(addr):
    name = 'Number' + str(addr)
    info = dict(DevId=1, DBId=2, StaNo=1, RegType=13, Addr=addr, Addr2=-1, RawAddr=0,
                OffSetLevel=-1, OffsetVarID={'IsNull': True}, CtrlName=name, LabelType=0,
                UsedLabelType=0, IsBool=False, Count=2, DataType=4, DataFmt=3)
    return {'$type': 'Hmi.Units.Component.Digital.DigitalControl',
            'Property': {'$type': 'Hmi.Units.Component.Digital.DigitalUnit, Hmi.Units.Component',
                         'WinNo': 1, 'CtrlName': name, 'AllowInput': False, 'IsRwDiff': False,
                         'ReadVar': {'VarInfo': info, 'VarID': {'IsNull': False, 'VID': 1},
                                     'UsedWindowNumber': -1},
                         'WriteVar': {'VarInfo': None, 'VarID': {'IsNull': True}}}}


class ActionBindingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src = Path(folder.name) / 'source.xjp'
        self.dst = Path(folder.name) / 'copy.xjp'
        self.shapes = [button('A'), button('B'), display(10), display(11)]

    def prepare(self):
        with zipfile.ZipFile(self.src, 'w') as z:
            for page, shapes in [(1, self.shapes), (2, []), (3, []), (20001, [])]:
                z.writestr(f'PageScreens/{page}', json.dumps(dict(WinId=page, shapes=shapes)))
        self.digest = hashlib.sha256(self.src.read_bytes()).hexdigest()

    def test_target_and_release_preserve_neighbors_and_index_all_references(self):
        self.prepare()
        selected = find_controls(self.src, '', 1, None, 2, 'PressStates', 0, 1,
                                 object_id='0', references=True)
        self.assertEqual(selected['match_count'], 1)
        item, = selected['candidates']
        self.assertEqual(len(item['page_references'][0]['references']), 2)
        self.assertEqual(len(item['text_references'][0]['references']), 2)
        self.assertFalse(any(f['field'].startswith('text:') for f in item['fields']))
        edits = [dict(page=1, object_id='0', field='target_page:PressStates:0', expected=2, value=3),
                 dict(page=1, object_id='0', field='permission_prompt:ReleaseStates:0', expected=False, value=True),
                 dict(page=1, object_id='2', field='read_address', expected=10, value=11)]
        for edit in edits:
            for stale in [dict(edit, expected=edit['value']), {k:v for k,v in edit.items() if k!='expected'}]:
                with self.assertRaises(WriterError):
                    save_copy(self.src, self.dst, [stale], self.digest)
        for invalid in [dict(edits[0],value=4),dict(edits[0],value=20001),dict(edits[0],value=True),
                        dict(edits[1],expected=0),dict(edits[1],value=1),dict(edits[2],value=12)]:
            with self.assertRaises(WriterError):
                save_copy(self.src, self.dst, [invalid], self.digest)
        self.assertFalse(self.dst.exists())
        save_copy(self.src, self.dst, edits, self.digest)
        expected = copy.deepcopy(self.shapes)
        expected[0]['Property']['PressStates'][0]['WinNo'] = 3
        expected[0]['Property']['ReleaseStates'][0]['PromptNoPerm'] = True
        expected[2]['Property']['ReadVar']['VarInfo']['Addr'] = 11
        with zipfile.ZipFile(self.dst) as z:
            self.assertEqual(json.loads(z.read('PageScreens/1'))['shapes'], expected)

    def test_invalid_targets_and_indirect_or_write_bindings_excluded(self):
        self.shapes[0]['Property']['PressStates'][0]['Action'] = 0
        self.shapes[1]['Property']['PressStates'][0]['PswUsed'] = True
        for change in [{'UsedLabelName':'LabelX'}, {'OffsetVarID':{'IsNull':False}},
                       {'DataType':8}, {'RegType':12}]:
            item = display(12)
            item['Property']['ReadVar']['VarInfo'].update(change)
            self.shapes.append(item)
        item = display(14)
        item['Property']['AllowInput'] = True
        self.shapes.append(item)
        item = display(15)
        item['Property']['WriteVar']['VarID']['IsNull'] = False
        self.shapes.append(item)
        self.prepare()
        fields = load_snapshot(self.src)['fields']
        self.assertEqual([f['value'] for f in fields if f['field']=='read_address'], [10,11])
        self.assertFalse(any(f['field'].startswith('target_page:') for f in fields))

    def test_repeated_lookup_isolated_and_same_length_resave_invalidated(self):
        self.prepare()
        original, controls, fields = read_controls(self.src, 1)
        controls[0]['actions'].clear()
        fields.clear()
        _, again, intact = read_controls(self.src, 1)
        self.assertTrue(intact)
        self.assertEqual(again[0]['actions'][0]['numbered_target_page'], 2)
        self.shapes[0] = button('A', 3)
        self.prepare()
        latest, modified, _ = read_controls(self.src, 1)
        self.assertNotEqual(original, latest)
        self.assertEqual(modified[0]['actions'][0]['numbered_target_page'], 3)

    def test_multi_state_text_requires_exact_original_even_with_legacy_python_signature(self):
        text = dict(DefaultText=['idle','run','1'],ManualTxts=['idle','run','1'],TableNo=-1,Id=-1)
        self.shapes[0]['Property']['Txt'] = text
        self.prepare()
        snapshot = load_snapshot(self.src)
        field, = [f for f in snapshot['fields'] if f['object_id']=='0' and f['field']=='text:2']
        self.assertTrue(field['requires_expected'])
        edit = dict(page=1,object_id='0',field='text:2',value='01')
        for invalid in [edit,dict(edit,expected=1),dict(edit,expected='2')]:
            with self.assertRaises(WriterError):
                save_copy(self.src,self.dst,[invalid],snapshot['source_sha256'])
            self.assertFalse(self.dst.exists())
        save_copy(self.src,self.dst,[dict(edit,expected=field['value'])],snapshot['source_sha256'])
        with zipfile.ZipFile(self.dst) as z:
            actual = json.loads(z.read('PageScreens/1'))['shapes'][0]['Property']['Txt']
        self.assertEqual(actual['DefaultText'],['idle','run','01'])
        self.assertEqual(actual['ManualTxts'],actual['DefaultText'])

    def test_ambiguous_or_malformed_other_page_rejected(self):
        for bad_page in ['{"WinId":2,"WinId":3}', '{"WinId":1}', '{"WinId":5,"nested":1e999}',
                         '[' * 121 + '1' + ']' * 121]:
            self.prepare()
            with zipfile.ZipFile(self.src,'a') as z:
                z.writestr('PageScreens/7', bad_page)
            with self.assertRaises(WriterError):
                read_controls(self.src, 1)
