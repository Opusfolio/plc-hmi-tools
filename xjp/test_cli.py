import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from test_writer import project_bytes
from xjp_reader import read_project
from control_text import caption_records, library_index


class DirectEditingCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / 'source.xjp'
        self.source.write_bytes(project_bytes())

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).parent),
                               str(self.source), *map(str,args)], capture_output=True, text=True, encoding='utf-8')

    def test_fields_then_direct_save_copy_and_stale_snapshot_rejected(self):
        before = self.source.read_bytes()
        fields = self.run_cli('--fields')
        self.assertEqual(fields.returncode, 0, fields.stderr)
        snapshot = json.loads(fields.stdout)
        plan = self.folder / 'edits.json'
        field = next(f for f in snapshot['fields'] if f['object_id']=='0' and f['field']=='text:0')
        edit = dict(page=field['page'], object_id=field['object_id'], field=field['field'],
                    expected=field['value'], value='Local label')
        plan.write_text(json.dumps([edit]), encoding='utf-8')
        target = self.folder / 'copy.xjp'
        saved = self.run_cli('--edits',plan,'--save-copy',target,'--expected-sha256',snapshot['source_sha256'])
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(read_project(target)['pages'][0]['objects'][0]['variants'][0]['text'], 'Local label')
        self.assertEqual(self.source.read_bytes(), before)
        self.source.write_bytes(before + b'newer-save')
        stale = self.run_cli('--edits',plan,'--save-copy',self.folder/'stale.xjp','--expected-sha256',snapshot['source_sha256'])
        self.assertNotEqual(stale.returncode, 0)
        self.assertFalse((self.folder/'stale.xjp').exists())

    def test_save_requires_complete_explicit_arguments(self):
        before = hashlib.sha256(self.source.read_bytes()).hexdigest()
        target = self.folder/'never.xjp'
        incomplete = self.run_cli('--save-copy',target)
        self.assertNotEqual(incomplete.returncode,0)
        self.assertFalse(target.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),before)

    def test_cli_rejects_missing_or_wrong_type_in_mixed_manifest(self):
        snapshot = json.loads(self.run_cli('--fields').stdout)
        fields = {f['field']:f for f in snapshot['fields'] if f['object_id']=='0'}
        valid = dict(page=1, object_id='0', field='text:0', expected=fields['text:0']['value'], value='Label')
        width = dict(page=1, object_id='0', field='width', value=99)
        original = fields['width']['value']
        self.assertIs(type(original), int)
        plan = self.folder/'guard.json'
        target = self.folder/'rejected.xjp'
        args = ('--edits',plan,'--save-copy',target,'--expected-sha256',snapshot['source_sha256'])
        for invalid in [width, dict(width,expected=float(original)), dict(width,expected=str(original))]:
            plan.write_text(json.dumps([valid,invalid]),encoding='utf8')
            for path in [Path(__file__).parent]:
                rejected = subprocess.run([sys.executable, '-X','utf8',str(path),str(self.source),*map(str,args)],
                                          capture_output=True)
                self.assertNotEqual(rejected.returncode,0)
                self.assertIn(b'expected',rejected.stderr)
                self.assertFalse(target.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),snapshot['source_sha256'])

    def test_locate_overlapping_controls_then_guard_old_value(self):
        cli = Path(__file__).resolve().parents[1] / 'control-query'
        result = subprocess.run([sys.executable, str(cli), str(self.source), '--page', '1',
                                 '--text', '原始文字', '--at', '10', '20', '--limit', '1'],
                                capture_output=True, check=True)
        report = json.loads(result.stdout)
        self.assertEqual(report['match_count'], 2)
        self.assertEqual(len(report['candidates']), 1)
        control = report['candidates'][0]
        self.assertEqual((control['object_id'], control['name']), ('0', 'ST0'))
        field = next(f for f in control['fields'] if f['field'] == 'text:0')
        edit = dict(page=1, object_id='0', field=field['field'], expected='其他文字', value='单项修改')
        plan = self.folder / 'edits.json'
        target = self.folder / 'target.xjp'
        plan.write_text(json.dumps([edit]), encoding='utf-8')
        args = ('--edits', plan, '--save-copy', target, '--expected-sha256', report['source_sha256'])
        self.assertNotEqual(self.run_cli(*args).returncode, 0)
        self.assertFalse(target.exists())
        edit['expected'] = field['value']
        plan.write_text(json.dumps([edit]), encoding='utf-8')
        self.assertEqual(self.run_cli(*args).returncode, 0)
        labels = read_project(target)['pages'][0]['objects']
        self.assertEqual([c['variants'][0]['text'] for c in labels[:2]], ['单项修改','原始文字'])

    def test_caption_resolves_by_id_and_preserves_state_and_language(self):
        prop = {'Items': [{'Txt': {'DefaultText': ['关','开'], 'TableNo': -1, 'Id': 7, 'LabelName': '状态'}}]}
        status = dict(Id=7, Langs={'$values': [{'$values': ['关','Off']}, {'$values': ['开','On']}]})
        rows = [dict(status, Id=3), status]
        context = {'DataTables': {'StrStatusDT': {'StringStatusDt': {'$values': rows}}}}
        def read_caption():
            library = library_index({'ContextGroup/Context': json.dumps(context).encode()})
            caption, = caption_records(prop, library)
            return caption
        self.assertEqual(read_caption()['state_languages'], [['关','Off'], ['开','On']])
        rows.append(status)
        self.assertNotIn('state_languages', read_caption())


if __name__ == '__main__': unittest.main()
