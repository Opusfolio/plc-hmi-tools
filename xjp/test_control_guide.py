"""TouchWin Pro 2.4.1.260820r · control catalog and target selection regression."""
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from control_guide import find_controls, reference
from test_writer import shape


class ControlGuideTests(unittest.TestCase):
    def test_toolbox_entries_resolve_by_exact_type_and_old_names(self):
        index = reference('')
        self.assertEqual(index['总数'], 63)
        for entry in index['控件']:
            self.assertEqual(reference(entry['名称']), reference(entry['保存类型']))
        self.assertEqual(reference('数值输入')['保存类型'], 'DigitalControl')
        with self.assertRaises(ValueError):
            reference('键')

    def test_direct_switch_filter_distinguishes_mode_phase_type_and_page(self):
        base_action = {'$type': 'Hmi.Units.Component.FunctionKey.SwitchScreenKeyFunc',
                       'Name':'SwitchScreen', 'Action':2, 'Func':4, 'WinNo':2}
        shapes = []
        for i, (typ, phase, overrides) in enumerate([
            ('FunctionKeyControl','PressStates', {}),
            ('FunctionKeyControl','PressStates', {'Action':0}),
            ('FunctionKeyControl','ReleaseStates', {}),
            ('StaticStringControl','PressStates', {}),
            ('FunctionKeyControl','PressStates', {'WinNo':3}),
            ('FunctionKeyControl','PressStates', {'$type':'OtherType'}),
        ]):
            item = shape(typ, 'S' + str(i))
            item['Property'][phase] = [dict(base_action, **overrides)]
            shapes.append(item)
        shapes.append(shape('ScreenCallControl', 'C0'))
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / 'test.xjp'
            with zipfile.ZipFile(project, 'w') as z:
                for member, page, contents in [(1,1,shapes), (2,2,[]), (3,9,[])]:
                    z.writestr(f'PageScreens/{member}', json.dumps({'WinId':page, 'shapes':contents}))
            def query(term='', page=2, phase='PressStates'):
                return find_controls(project, term, 1, (161,171), page, phase, 0, 20)
            self.assertEqual([c['name'] for c in query()['candidates']], ['S0'])
            self.assertEqual(query('功能键', phase='ReleaseStates')['candidates'][0]['name'], 'S2')
            self.assertEqual(query(page=3)['match_count'], 0)
            call, = query('画面调用', page=None, phase=None)['candidates']
            available = {f['field'] for f in call['fields']}
            self.assertIn('x', available)
            self.assertNotIn('width', available)


if __name__ == '__main__':
    unittest.main()
