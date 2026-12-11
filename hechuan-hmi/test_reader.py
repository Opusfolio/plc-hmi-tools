import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from reader import read_project, image_bundle,clock_format,string_format,scene
from system_assets import rcc_files,styled_svg
import subprocess
import sys


def fixture():
    con=sqlite3.connect(':memory:')
    con.execute('CREATE TABLE window_table(WNB INT,WTY TEXT,WDA TEXT)')
    con.execute('CREATE TABLE element_table(EID INT,EBN INT,ETY INT,BEW INT,EDA TEXT,PCN TEXT)')
    con.execute('CREATE TABLE location_table(URI INT,UNA TEXT,STA INT,WOR INT,BIT INT,LEN INT,UES TEXT)')
    con.execute('CREATE TABLE account_table(name TEXT,password TEXT)')
    con.execute('INSERT INTO account_table VALUES(?,?)',('admin','do-not-export'))
    con.execute('INSERT INTO window_table VALUES(11,?,?)',('测试',json.dumps([800,480,0,'#fff',0,'#abc','#fff',1,0,0])))
    con.execute('INSERT INTO location_table VALUES(8,?,1,100,2,1,?)',('4x_Bit',json.dumps(['','100.2','','MODBUS'])))
    con.execute('INSERT INTO element_table VALUES(77,11,9,4002,?,?)',(json.dumps({'OBS':{'NOR':[0,0,10,20,80,40,0]},'CTP':{'RED':8,'WRI':8},'FOM':{'VDF':9}}), '{}'))
    con.commit()
    data=con.serialize();con.close()
    return b'header'+data


class ReaderTests(unittest.TestCase):
    def test_positional_history_configuration_is_preserved(self):
        row = dict(EID=7, EBN=10, ETY=43, BEW=1, PCN={},
                   EDA={'OBS':{'NOR':[0,0,10,20,30,40,0]}, 'CTP':[1,2]})
        tables = {'window_table':[dict(WNB=10, WTY='测试',WDA=[800,480,0,0,0,0,0])],
                  'element_table':[row]}
        obj, = scene(tables)[0]['objects']
        self.assertEqual(obj['data']['CTP'], [1,2])
        self.assertEqual(obj['bindings'], [])

    def test_binding_join_and_geometry_without_source_write(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'工程.hmi';raw=fixture();p.write_bytes(raw)
            result=read_project(p)
            self.assertEqual(p.read_bytes(),raw)
        obj=result['pages'][0]['objects'][0]
        self.assertEqual((obj['x'],obj['y'],obj['width'],obj['height']),(10,20,80,40))
        self.assertEqual([b['role'] for b in obj['bindings']],['读取','写入'])
        self.assertEqual(obj['bindings'][0]['address'],'100.2')
        self.assertEqual(obj['bindings'][0]['driver'],'MODBUS')
        self.assertEqual(obj['data']['FOM']['VDF'],9)
        self.assertNotIn('do-not-export',json.dumps(result))

    def test_skips_encrypted_and_rejects_other_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'test.hmi';p.write_bytes(b'AESENCanything')
            self.assertTrue(read_project(p)['skipped'])
            with self.assertRaisesRegex(ValueError,'只接受'):
                read_project(p.with_suffix('.txp'))

    def test_image_directory_uses_lengths_for_unicode_names(self):
        png=b'\x89PNG\r\n\x1a\nexample';name='图片.png'.encode()
        entry=bytes([10+len(name),7])+struct.pack('>II',0,len(png))+name
        bundle=b'IMG02'+struct.pack('>HI',1,len(entry))+entry+png
        result=image_bundle(bundle)
        self.assertEqual(result['图片.png']['sha256'],hashlib.sha256(png).hexdigest())
        self.assertEqual(image_bundle(bundle[:-1]),{})
        self.assertEqual(image_bundle(b'IMG02\0\1\xff\xff\xff\xff'),{})

    def test_unverified_clock_and_string_formats_stay_opaque(self):
        self.assertIsNone(clock_format(36,{'CTP':{'IDM':0,'TMY':999}}))
        self.assertIsNone(string_format(16,{'CTP':{'IDF':99,'IVT':1,'WNU':14}}))

    def test_cli_refuses_overwriting_source(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'工程.hmi';raw=fixture();p.write_bytes(raw)
            completed=subprocess.run([sys.executable,str(Path(__file__).with_name('__main__.py')),str(p),'--summary','--out',str(p)],capture_output=True)
            self.assertNotEqual(completed.returncode,0)
            self.assertEqual(p.read_bytes(),raw)

    def test_svg_tint_preserves_gradient_and_removes_external_image(self):
        raw=b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path id="grad_0_0_1" d="M0 0L20 20" fill="url(#gradient)"/><image href="https://example.invalid/image.png"/></svg>'
        result=styled_svg(raw,'#00ffff',{},':/PictureLibrary/test.svg')
        self.assertIn(b'fill:#00ffff',result)
        self.assertIn(b'url(#gradient)',result)
        self.assertNotIn(b'https://',result)
        with self.assertRaises(ValueError):rcc_files(b'qres'+b'\0'*16)

if __name__=='__main__':unittest.main()
