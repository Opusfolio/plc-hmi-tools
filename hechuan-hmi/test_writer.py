"""Synthetic writer fixtures; private project values stay outside .tools."""
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
import subprocess
import sys
from unittest.mock import patch
import writer
from writer import WriterError,load_snapshot,save_copy


def fixture(trigger=False, extra_rows=()):
    connection=sqlite3.connect(':memory:')
    connection.execute('CREATE TABLE window_table(WNB INT PRIMARY KEY,WTY TEXT,WDA TEXT)')
    connection.execute('INSERT INTO window_table VALUES(10,?,?)',('合成画面','[800,480]'))
    connection.execute('CREATE TABLE element_table(EID INT PRIMARY KEY,EBN INT,ETY INT,BEW INT,EDA TEXT,PCN TEXT,UNKNOWN BLOB)')
    connection.execute('CREATE TABLE opaque_table(K TEXT,V BLOB)')
    connection.execute('INSERT INTO opaque_table VALUES(?,?)',('opaque',b'\0\xff\x80keep'))
    raw=' { "OBS" : {"NOR" : [0,0,10,20,80,40,0]}, "TEX":{"TCB":[["合成标签","Label"],["待机","Idle"]]}, "unknown" : {"ratio":1.2300000e-20,"escaped":"keep\\u4f60","flags":[null,true,17]} } '
    pcn=' {"unknown":"keep\\u4f60", "actions" : [1,2,3], "address" : {"opaque":true}} '
    connection.execute('INSERT INTO element_table VALUES(1,10,1,4001,?,?,?)',(raw,pcn,b'\xffunknown'))
    linked=json.dumps({'OBS':{'NOR':[0,0,3,4,50,60,0]},'TEX':{'TCB':['共享词库文字'],'TFL':{'TBI':99},'UID':'synthetic-link'}},ensure_ascii=False)
    connection.execute('INSERT INTO element_table VALUES(2,10,1,4002,?,?,?)',(linked,pcn,b'linked'))
    vector=json.dumps({'OBS':{'NOR':[0,0,0,0,80,40,0]},'CTP':{'POL':[[0,0],[80,40]]}})
    connection.execute('INSERT INTO element_table VALUES(3,10,54,4003,?,?,?)',(vector,pcn,b'vector'))
    rotated=json.dumps({'OBS':{'NOR':[0,0,0,0,80,40,45]}})
    connection.execute('INSERT INTO element_table VALUES(4,10,1,4004,?,?,?)',(rotated,pcn,b'rotation'))
    if trigger:connection.execute("CREATE TRIGGER hidden_action AFTER UPDATE ON element_table BEGIN DELETE FROM opaque_table; END")
    for eid, typ, ctp in extra_rows:
        body = {'OBS':{'NOR':[0,0,20,30,40,50,0]},'CTP':ctp}
        connection.execute('INSERT INTO element_table VALUES(?,10,?,1,?,?,?)',
                           (eid,typ,json.dumps(body),'{}',b'unchanged'))
    connection.commit();database=connection.serialize();connection.close()
    members=[('proInfo.txt',2,b'unknown-info'),('Cell.db',1,database),('opaque.bin',9,b'\0opaque\xffmember'),('proImgData',7,b'IMG02 opaque bytes preserved')]
    table_size=sum(10+len(name.encode()) for name,_,_ in members)
    header=bytearray(writer.MAGIC+struct.pack('>HI',len(members),table_size));offset=11+table_size
    for name,kind,payload in members:
        encoded=name.encode();header.extend(bytes([10+len(encoded),kind])+struct.pack('>II',offset,len(payload))+encoded);offset+=len(payload)
    return bytes(header)+b''.join(payload for _,_,payload in members)


class WriterTests(unittest.TestCase):
    def test_lookup_decoder_matches_scalar_span_validation(self):
        for raw in ('{"a":1,"a":2}', '{"a":1e999}', '{"a":NaN}', '['*81 + '1' + ']'*81):
            with self.subTest(raw=raw), self.assertRaises(WriterError):
                writer._read_value(raw)
        raw = '{"a": [0, null, -3.5, "中文", true]}'
        self.assertEqual(writer._read_value(raw), writer.JsonDocument(raw).value)

    def test_exact_lookup_equals_filtered_project_view(self):
        from control_guide import locate
        all_controls = locate(self.source)['candidates']
        self.assertEqual(locate(self.source, object_id='2', page=10)['candidates'], [all_controls[1]])
        self.assertEqual(locate(self.source, object_id='02')['match_count'], 0)
        self.assertEqual(locate(self.source, object_id='2', page=9)['match_count'], 0)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.source=self.folder/'source.hmi';self.original=fixture();self.source.write_bytes(self.original)
        self.snapshot=load_snapshot(self.source)

    def tearDown(self):self.temp.cleanup()

    def edit(self,field,value,identity='1'):
        old = next((item['value'] for item in self.snapshot['fields']
                    if item['page']==10 and item['object_id']==identity and item['field']==field), None)
        return dict(page=10,object_id=identity,field=field,expected=old,value=value)

    def test_rejects_missing_or_inexact_expected_value(self):
        edits = [dict(page=10,object_id='1',field='x',value=20),
                 dict(self.edit('x',20),expected=10.0), dict(self.edit('x',20),expected=True)]
        for edit in edits:
            out=self.folder/'refused.hmi'
            with self.subTest(edit=edit), self.assertRaisesRegex(WriterError, 'expected|旧值'):
                save_copy(self.source,out,[edit],self.snapshot['source_sha256'])
            self.assertFalse(out.exists())

    def test_new_copy_preserves_unknown_database_and_member_bytes(self):
        out=self.folder/'copy.hmi';long_text='合成编辑'*700
        result=save_copy(self.source,out,[self.edit('x',25),self.edit('width',120),self.edit('text:0:0',long_text)],self.snapshot['source_sha256'])
        self.assertEqual(self.source.read_bytes(),self.original)
        before=writer._package(self.original)[1];after=writer._package(out.read_bytes())[1]
        self.assertEqual([r['name'] for r in before],[r['name'] for r in after])
        for a,b in zip(before,after):
            if a['name']!='Cell.db':self.assertEqual(a['data'],b['data'])
        old=writer._database(next(r['data'] for r in before if r['name']=='Cell.db'))
        new=writer._database(next(r['data'] for r in after if r['name']=='Cell.db'))
        try:
            self.assertEqual(old.execute('SELECT * FROM opaque_table').fetchall(),new.execute('SELECT * FROM opaque_table').fetchall())
            self.assertEqual(old.execute('SELECT EID,PCN,UNKNOWN FROM element_table ORDER BY EID').fetchall(),new.execute('SELECT EID,PCN,UNKNOWN FROM element_table ORDER BY EID').fetchall())
            original=old.execute('SELECT EDA FROM element_table WHERE EID=1').fetchone()[0]
            actual=new.execute('SELECT EDA FROM element_table WHERE EID=1').fetchone()[0]
            expected=original.replace('[0,0,10,20,80,40,0]','[0,0,25,20,120,40,0]').replace('"合成标签"',json.dumps(long_text,ensure_ascii=False))
            self.assertEqual(actual,expected)
            self.assertEqual(old.execute('SELECT EDA FROM element_table WHERE EID<>1 ORDER BY EID').fetchall(),new.execute('SELECT EDA FROM element_table WHERE EID<>1 ORDER BY EID').fetchall())
        finally:old.close();new.close()
        self.assertTrue(result['verified_other_members']);self.assertFalse(result['vendor_open_verified'])
        self.assertNotEqual(self.snapshot['source_sha256'],hashlib.sha256(out.read_bytes()).hexdigest())
        self.assertGreater(len(out.read_bytes()),len(self.original))

    def test_manifest_excludes_linked_text_vectors_and_rotated_geometry(self):
        fields={(r['object_id'],r['field']) for r in self.snapshot['fields']}
        self.assertIn(('1','text:0:1'),fields)
        self.assertNotIn(('2','text:0:0'),fields)
        self.assertNotIn(('3','x'),fields)
        self.assertNotIn(('4','x'),fields)
        self.assertTrue(any(r['object_id']=='2' for r in self.snapshot['excluded']))

    def test_supported_shape_and_fixed_qr_keep_dependent_fields_unchanged(self):
        self.source.write_bytes(fixture(extra_rows=[
            (5,54,{'MOD':7,'WXI':[255,1,1,0],'POL':[[20,30],[10,20],[30,40]]}),
            (6,34,{'MOD':0,'NRE':0,'STR':'Qr_123','STL':[]}),
            (7,54,{'MOD':9,'WXI':[255,1,1,0]}),
            (8,34,{'MOD':1,'NRE':0,'STR':'Dynamic','STL':[]})]))
        snapshot = load_snapshot(self.source)
        self.snapshot = snapshot
        fields = {(r['object_id'],r['field']) for r in snapshot['fields']}
        self.assertNotIn(('7','outline_width'),fields)
        self.assertNotIn(('8','qr_string'),fields)
        self.assertNotIn(('5','x'),fields)
        self.assertNotIn(('6','width'),fields)
        out = self.folder/'target.hmi'
        for value in ('TOO_LONG','汉字','a b',''):
            with self.assertRaises(WriterError):
                save_copy(self.source,out,[self.edit('qr_string',value,'6')],snapshot['source_sha256'])
        save_copy(self.source,out,[self.edit('outline_width',4,'5'),self.edit('qr_string','NEW_1','6')],
                  snapshot['source_sha256'])
        after = {(r['object_id'],r['field']):r['value'] for r in load_snapshot(out)['fields']}
        self.assertEqual((after['5','outline_width'],after['6','qr_string']), (4,'NEW_1'))

    def test_rejects_invalid_or_non_whitelisted_edits(self):
        cases=[[self.edit('width',0)],[self.edit('x',True)],[self.edit('x',1.2)],
               [self.edit('text:0:0','bad\0text')],[self.edit('address',123)],
               [self.edit('text:0:0','修改','2')],[self.edit('x',1),self.edit('x',2)],[],
               [dict(self.edit('x',1),sql='unexpected')]]
        for index,edits in enumerate(cases):
            out=self.folder/f'invalid{index}.hmi'
            with self.subTest(index=index),self.assertRaises(WriterError):save_copy(self.source,out,edits,self.snapshot['source_sha256'])
            self.assertFalse(out.exists())
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_find_language_field_and_guard_old_value(self):
        cli = Path(__file__).resolve().parents[1] / 'control-query'
        report = json.loads(subprocess.check_output([sys.executable, str(cli), str(self.source),
                                                     '--page', '10', '--text', 'Idle']))
        self.assertEqual(report['match_count'], 1)
        control, = report['candidates']
        field, = (f for f in control['fields'] if f['value'] == 'Idle')
        edit = self.edit(field['field'], 'Running', control['object_id'])
        target = self.folder / 'copy.hmi'
        with self.assertRaisesRegex(WriterError, '旧值'):
            save_copy(self.source, target, [dict(edit, expected='待机')], report['source_sha256'])
        self.assertFalse(target.exists())
        save_copy(self.source, target, [dict(edit, expected='Idle')], report['source_sha256'])
        actual = {f['field']: f['value'] for f in load_snapshot(target)['fields'] if f['object_id'] == '1'}
        self.assertEqual([actual['text:1:0'], actual['text:1:1']], ['待机', 'Running'])

    def test_never_overwrites_source_or_existing_destination(self):
        out=self.folder/'exists.hmi';out.write_bytes(b'keep')
        for target in (self.source,out,self.folder/'NUL.hmi',self.folder/'copy.hmi:stream',self.folder/'other.txp'):
            with self.subTest(target=target),self.assertRaises(WriterError):save_copy(self.source,target,[self.edit('x',1)],self.snapshot['source_sha256'])
        self.assertEqual(out.read_bytes(),b'keep');self.assertEqual(self.source.read_bytes(),self.original)

    def test_source_changed_after_snapshot_rejected(self):
        self.source.write_bytes(self.original+b'changed')
        out=self.folder/'stale.hmi'
        with self.assertRaisesRegex(WriterError,'已变化'):save_copy(self.source,out,[self.edit('x',1)],self.snapshot['source_sha256'])
        self.assertFalse(out.exists())

    def test_source_changed_during_generation_rejected(self):
        original_package=writer._package;calls=0
        def changed(raw):
            nonlocal calls
            calls+=1;result=original_package(raw)
            if calls==2:self.source.write_bytes(self.original+b'new-user-save')
            return result
        out=self.folder/'late-change.hmi'
        with patch('writer._package',side_effect=changed),self.assertRaisesRegex(WriterError,'生成期间已变化'):
            save_copy(self.source,out,[self.edit('x',1)],self.snapshot['source_sha256'])
        self.assertFalse(out.exists())

    def test_opaque_triggers_and_unknown_package_layout_refused(self):
        self.source.write_bytes(fixture(trigger=True))
        with self.assertRaisesRegex(WriterError,'触发器'):load_snapshot(self.source)
        self.source.write_bytes(self.original+b'unknown-tail')
        with self.assertRaisesRegex(WriterError,'包尾'):load_snapshot(self.source)
        self.source.write_bytes(b'AESENCprivate')
        with self.assertRaisesRegex(WriterError,'加密'):load_snapshot(self.source)

    def test_source_changes_after_write_rolls_back_only_new_copy(self):
        out=self.folder/'late-save.hmi';read_bytes=Path.read_bytes;changed=False
        def read(path):
            nonlocal changed
            if path == self.source.resolve() and out.exists() and not changed:
                changed=True;self.source.write_bytes(self.original+b'user-new-save')
            return read_bytes(path)
        with patch.object(Path,'read_bytes',read),self.assertRaisesRegex(WriterError,'保存期间变化'):
            save_copy(self.source,out,[self.edit('x',1)],self.snapshot['source_sha256'])
        self.assertFalse(out.exists())
        self.assertEqual(self.source.read_bytes(),self.original+b'user-new-save')

    def test_cli_manifest_and_edits(self):
        cli=Path(__file__).with_name('cli.py')
        result=subprocess.run([sys.executable,str(cli),str(self.source),'--fields'],capture_output=True,check=True)
        manifest=json.loads(result.stdout.decode('utf-8'))
        self.assertEqual(manifest['source_sha256'],self.snapshot['source_sha256'])
        edits=self.folder/'edits.json'
        out=self.folder/'cli-copy.hmi'
        cmd=[sys.executable,str(cli),str(self.source),'--edits',str(edits),'--save-copy',str(out),
             '--expected-sha256',manifest['source_sha256']]
        for invalid in ('[{"page":10,"object_id":"1","field":"x","value":20}]',
                        '[{"page":10,"object_id":"1","field":"x","expected":20,"expected":10,"value":20}]'):
            edits.write_text(invalid, encoding='utf-8')
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode, 0)
            self.assertFalse(out.exists())
        edits.write_text(json.dumps([self.edit('text:0:1','Synthetic edit')]),encoding='utf-8')
        completed=subprocess.run(cmd,capture_output=True,check=True)
        report=json.loads(completed.stdout.decode('utf-8'))
        self.assertFalse(report['vendor_open_verified']);self.assertTrue(out.is_file())
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_duplicate_json_keys_refused(self):
        with self.assertRaises(WriterError):writer.JsonDocument('{"a":1,"a":2}')

if __name__=='__main__':unittest.main()
