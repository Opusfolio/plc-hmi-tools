import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import xjp_writer
from xjp_writer import JsonDocument, WriterError, load_snapshot, save_copy
from xjp_envelope import unwrap_xjp, wrap_xjp, inspect_header


def shape(typ, name, text='原始文字'):
    return {'$type':'Hmi.'+typ, 'Property':{
        'CtrlName':name, 'Position':'160, 170', 'Size':'100, 40', 'X':160,'Y':170,'Width':100,'Height':40,
        'OutRectX':159,'OutRectY':169,'OutRectW':102,'OutRectH':42,
        'RotateAngle':0,'MirrorState':0,'AttachPointList':None,
        'Txt':{'Count':1,'TableNo':-1,'LabelName':'','DefaultText':[text],'ManualTxts':[text]},
        'Css':{'Fonts':{'Name':'微软雅黑','Size':16.0},'Colors':0,'MutiStyles':None},
        'ReadVar':{'VarInfo':{'Addr':1234,'RegType':13,'Password':'retain-password'}},
        'Unknown':{'Password':'retain-another-password','Exact':{'a/b~c':[None,True,123]}},
        'Action':{'Unrecognized':'do-not-change'},'FloatSentinel':1e99}}


def project_bytes():
    page={'WinId':1,'WinName':'[00001]fixture','pageConfig':{'cfg':{'CtxLocation':'150, 150'}},
          'Size':{'W':800,'H':480},'shapes':[shape('StaticStringControl','ST0'),
          {'$type':'Hmi.UnionShape','shapes':[shape('FunctionKeyControl','B0')]},
          shape('DigitalInputControl','DI0')]}
    prop=page['shapes'][2]['Property'];prop['FmtStr']='000.00';prop['Accuracy']={'Act':3,'Bct':2};prop['Txt']=None
    raw=json.dumps(page,ensure_ascii=False,indent=1).encode('utf8').replace(b'1e+99',b'1.00000000000000000000000000000000e+099')
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as archive:
        archive.comment=b'keep-archive-comment'
        archive.writestr('PageScreens/1',raw,compress_type=zipfile.ZIP_DEFLATED)
        info=zipfile.ZipInfo('Resource/original.bin',date_time=(2024,6,1,12,0,0));info.external_attr=0o100644<<16
        archive.writestr(info,bytes(range(256)))
        archive.writestr('Unknown/custom.json',b'{ "password" : "unchanged", "unknown" : 1.00000e+99 }')
        archive.writestr('ContextGroup/Context',b'{"Password":"original-password","$type":"Unknown.Context"}')
    return out.getvalue()


class WriterTests(unittest.TestCase):
    def test_file_browse_existing_suffix_slots_validate_the_final_list(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)/'file.xjp'
            dst = Path(directory)/'copy.xjp'
            browser=shape('FileBrowsingControl','FBC0')
            browser['Property'].update({'$type':'Hmi.Units.Component.FileBrowsing.FileBrowsingtUnit, Hmi.Units.Component',
                                        'SuffixNames':['pdf','CSV']})
            with zipfile.ZipFile(src,'x') as z:
                z.writestr('PageScreens/1',json.dumps({'WinId':1,'shapes':[browser]}))
            snapshot=load_snapshot(src)
            def edit(i,value):
                return dict(page=1,object_id='0',field=f'file_suffix:{i}',expected=('pdf','CSV')[i],value=value)
            for rejected in [['csv'],['.csv'],['C:/x']]:
                with self.assertRaises(WriterError):
                    save_copy(src,dst,[edit(0,rejected[0])],snapshot['source_sha256'])
                self.assertFalse(dst.exists())
            save_copy(src,dst,[edit(0,'csv'),edit(1,'PDF')],snapshot['source_sha256'])
            with zipfile.ZipFile(dst) as z:
                saved=json.loads(z.read('PageScreens/1'))
            browser['Property']['SuffixNames']=['csv','PDF']
            self.assertEqual(saved['shapes'],[browser])

    def test_point_graphic_stroke_isolated_from_vertices_and_coincident_neighbor(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)/'stroke.xjp'
            output = Path(directory)/'edited.xjp'
            poly = shape('GPolylineControl','PL1')
            prop = poly['Property']
            prop.update({'$type':'Hmi.Units.Component.GraphicPolyline.GPolyline, Hmi.Units.Component',
                         'Line':{'Color':0,'Weight':2},'Points':[{'X':160,'Y':170},{'X':240,'Y':200}]})
            unrelated = shape('GPolylineControl','legacy')
            unrelated['Property'].update({'$type':'Other.GPolyline','Line':{'Color':0}})
            with zipfile.ZipFile(source,'x') as z:
                z.writestr('PageScreens/1',json.dumps({'WinId':1,'shapes':[poly,unrelated]}))
            snapshot = load_snapshot(source)
            fields = {(f['object_id'], f['field']) for f in snapshot['fields']}
            self.assertIn(('0','stroke_color'),fields)
            self.assertNotIn(('1','stroke_color'),fields)
            self.assertTrue(all(('0',key) not in fields for key in ('x','y','width','height')))
            save_copy(source,output,[dict(page=1,object_id='0',field='stroke_color',expected='#000000',
                                          value='#285ca9')],snapshot['source_sha256'])
            with zipfile.ZipFile(output) as z:
                after = json.loads(z.read('PageScreens/1'))['shapes']
            poly['Property']['Line']['Color'] = 0xa95c28
            self.assertEqual(after,[poly,unrelated])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.source=self.folder/'source.xjp';self.source.write_bytes(project_bytes())

    def save(self, edits, out=None, source=None):
        source=source or self.source;out=out or self.folder/'copy.xjp'
        return save_copy(source,out,edits,hashlib.sha256(source.read_bytes()).hexdigest())

    def test_manifest_ids_and_multiple_nested_edits_preserve_raw_unknowns(self):
        source_bytes=self.source.read_bytes();snapshot=load_snapshot(self.source)
        self.assertTrue(any(f['object_id']=='1/0' and f['field']=='text:0' for f in snapshot['fields']))
        edits=[{'page':1,'object_id':'0','field':'text:0','value':'累计数量'},
               {'page':1,'object_id':'1/0','field':'x','value':29},
               {'page':1,'object_id':'1/0','field':'y','value':5},
               {'page':1,'object_id':'1/0','field':'width','value':120},
               {'page':1,'object_id':'1/0','field':'font_size:0','value':20},
               {'page':1,'object_id':'1/0','field':'font_color:0','value':'#123456'},
               {'page':1,'object_id':'2','field':'number_format','value':'00.0'}]
        result=self.save(edits);self.assertTrue(result['verified_crc']);self.assertTrue(result['source_unchanged'])
        self.assertEqual(self.source.read_bytes(),source_bytes)
        with zipfile.ZipFile(io.BytesIO(source_bytes)) as original, zipfile.ZipFile(result['output_path']) as output:
            self.assertEqual(output.comment,original.comment);self.assertIsNone(output.testzip())
            for name in original.namelist():
                if name!='PageScreens/1':self.assertEqual(output.read(name),original.read(name))
            raw=output.read('PageScreens/1');page=json.loads(raw)
            self.assertIn(b'1.00000000000000000000000000000000e+099',raw)
            self.assertIn(b'retain-password',raw)
            first=page['shapes'][0]['Property'];self.assertEqual(first['Txt']['DefaultText'],['累计数量']);self.assertEqual(first['Txt']['ManualTxts'],['累计数量'])
            nested=page['shapes'][1]['shapes'][0]['Property']
            self.assertEqual((nested['Position'],nested['X'],nested['Y'],nested['OutRectX'],nested['OutRectY']),('179, 155',179,155,178,154))
            self.assertEqual((nested['Size'],nested['Width'],nested['OutRectW']),('120, 40',120,122))
            self.assertEqual(nested['Css']['Fonts']['Size'],20);self.assertEqual(nested['Css']['Colors'],0x563412)
            self.assertEqual(page['shapes'][2]['Property']['Accuracy'],{'Act':2,'Bct':1})
            for index in (0,2):
                before=json.loads(original.read('PageScreens/1'))['shapes'][index]['Property']
                self.assertEqual(page['shapes'][index]['Property']['ReadVar'],before['ReadVar'])
                self.assertEqual(page['shapes'][index]['Property']['Unknown'],before['Unknown'])

    def test_reject_source_existing_target_and_hardlink(self):
        edit=[dict(page=1,object_id='0',field='text:0',value='copy')]
        before=self.source.read_bytes()
        with self.assertRaises(WriterError):self.save(edit,out=self.source)
        target=self.folder/'existing.xjp';target.write_bytes(b'keep')
        with self.assertRaises(WriterError):self.save(edit,out=target)
        self.assertEqual(target.read_bytes(),b'keep')
        linked=self.folder/'linked.xjp'
        try:os.link(self.source,linked)
        except OSError:pass
        else:
            with self.assertRaises(WriterError):self.save(edit,out=linked)
        self.assertEqual(self.source.read_bytes(),before)

    def test_windows_reserved_names_ads_and_invalid_endings_rejected(self):
        edit=[dict(page=1,object_id='0',field='text:0',value='copy')]
        names=['CON.xjp','prn.backup.xjp','AUX.xjp','NUL.xjp','COM1.xjp','COM9.xjp','LPT1.xjp','LPT9.xjp',
               'name.xjp ','name.xjp.','name.xjp:stream','bad\x01.xjp','CON .xjp']
        for name in names:
            with self.subTest(name=name),self.assertRaises(WriterError):self.save(edit,self.folder/name)
        with self.assertRaises(WriterError):self.save(edit,self.folder/'NUL'/'copy.xjp')
        self.assertEqual(list(self.folder.iterdir()),[self.source])

    def test_source_changed_since_snapshot_rejected(self):
        snapshot=load_snapshot(self.source);self.source.write_bytes(project_bytes()+b'changed')
        with self.assertRaisesRegex(WriterError,'已变化'):
            save_copy(self.source,self.folder/'copy.xjp',[dict(page=1,object_id='0',field='text:0',value='copy')],snapshot['source_sha256'])
        self.assertFalse((self.folder/'copy.xjp').exists())

    def test_change_during_generation_prevents_publication(self):
        original=xjp_writer._archive;calls=0
        def hook(raw):
            nonlocal calls
            calls+=1;result=original(raw)
            if calls==2:self.source.write_bytes(self.source.read_bytes()+b'manufacturer-new-save')
            return result
        with patch.object(xjp_writer,'_archive',side_effect=hook),self.assertRaisesRegex(WriterError,'生成期间已变化'):
            self.save([dict(page=1,object_id='0',field='text:0',value='copy')])
        self.assertFalse((self.folder/'copy.xjp').exists())

    def test_unknown_fields_references_values_and_duplicate_edits_rejected(self):
        base=dict(page=1,object_id='0',field='text:0',value='copy')
        cases=[dict(base,field='ReadVar/VarInfo/Addr',value=2),dict(base,object_id='99'),dict(base,page=99),
               dict(base,field='font_size:0',value=-1),dict(base,field='font_size:0',value=True),
               dict(base,field='font_color:0',value='red'),dict(base,value='\x00'),dict(base,value='\ud800'),
               dict(base,op='replace'),dict(base,object_id='../0'),dict(base,field='x',value=float('inf')),
               dict(base,object_id='2',field='number_format',value='#.##')]
        for item in cases:
            with self.subTest(field=item['field']),self.assertRaises(WriterError):self.save([item])
        with self.assertRaises(WriterError):self.save([base,base])
        self.assertFalse((self.folder/'copy.xjp').exists())

    def test_corrupt_crc_prevents_snapshot_and_copy(self):
        raw=bytearray(self.source.read_bytes())
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:info=archive.getinfo('Resource/original.bin')
        import struct
        nlen,elen=struct.unpack_from('<HH',raw,info.header_offset+26)
        raw[info.header_offset+30+nlen+elen]^=1;self.source.write_bytes(raw)
        with self.assertRaisesRegex(WriterError,'CRC'):load_snapshot(self.source)
        with self.assertRaisesRegex(WriterError,'CRC'):self.save([dict(page=1,object_id='0',field='text:0',value='copy')])
        self.assertFalse((self.folder/'copy.xjp').exists())

    def test_wrapped_versions_retained_and_random_salt_each_copy(self):
        for version in (0,1):
            source=self.folder/f'wrapped-{version}.xjp';raw=wrap_xjp(project_bytes(),version);source.write_bytes(raw)
            edit=[dict(page=1,object_id='0',field='text:0',value='copy')]
            a=self.folder/f'copy-{version}-a.xjp';b=self.folder/f'copy-{version}-b.xjp'
            self.save(edit,a,source);self.save(edit,b,source)
            self.assertEqual(inspect_header(a.read_bytes()).version,version)
            self.assertNotEqual(a.read_bytes()[30:46],b.read_bytes()[30:46])
            self.assertEqual(unwrap_xjp(a.read_bytes()),unwrap_xjp(b.read_bytes()))
            self.assertEqual(source.read_bytes(),raw)

    def test_json_scalar_patching_preserves_escapes_and_unknown_tokens(self):
        raw=b'\xef\xbb\xbf{ "text": "old", "unknown": 1.000000000000000000e+099, "a/b~c": [true,null] }'
        changed=JsonDocument(raw).replace({('text',):'new'})
        self.assertEqual(changed,raw.replace(b'"old"',b'"new"'))
        with self.assertRaises(WriterError):JsonDocument(b'{"x":1,"x":2}')

    def test_newer_digital_control_format_is_editable(self):
        raw=project_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as original:
            members={n:original.read(n) for n in original.namelist()}
        members['PageScreens/1']=members['PageScreens/1'].replace(b'Hmi.DigitalInputControl',b'Hmi.DigitalControl')
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as archive:
            for name,data in members.items():archive.writestr(name,data)
        self.source.write_bytes(out.getvalue())
        snapshot=load_snapshot(self.source)
        self.assertTrue(any(f['object_id']=='2' and f['field']=='number_format' for f in snapshot['fields']))
        result=self.save([dict(page=1,object_id='2',field='number_format',value='0000.000')])
        with zipfile.ZipFile(result['output_path']) as archive:page=json.loads(archive.read('PageScreens/1'))
        self.assertEqual(page['shapes'][2]['Property']['FmtStr'],'0000.000')
        self.assertEqual(page['shapes'][2]['Property']['Accuracy'],{'Act':4,'Bct':3})


if __name__=='__main__':unittest.main()
