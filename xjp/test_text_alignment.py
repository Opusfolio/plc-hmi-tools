import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from text_style import ALIGNMENTS
from xjp_reader import read_project
from xjp_writer import load_snapshot, save_copy, WriterError
from test_writer import project_bytes


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder/'source.xjp'
        with zipfile.ZipFile(io.BytesIO(project_bytes())) as source, zipfile.ZipFile(self.source,'w') as output:
            for entry in source.infolist():
                raw = source.read(entry)
                if entry.filename == 'PageScreens/1':
                    page = json.loads(raw)
                    page['shapes'][0]['Property']['Css'].update(Align=4, RowGap=3)
                    raw = json.dumps(page,ensure_ascii=False).encode()
                output.writestr(entry,raw)

    def test_reader_retains_alignment_row_gap_and_confirmed_nine_modes(self):
        report = read_project(self.source)
        variant = report['pages'][0]['objects'][0]['variants'][0]
        self.assertEqual((variant['align'],variant['row_gap']),(4,3))
        self.assertEqual(report['text_alignments'][4],dict(name='Middle_Left',horizontal='left',vertical='middle'))
        self.assertEqual(set(ALIGNMENTS),{0,1,2,4,5,6,8,9,10})

    def test_save_all_modes_only_changes_existing_style_alignment(self):
        original = self.source.read_bytes()
        snapshot = load_snapshot(self.source)
        field = next(f for f in snapshot['fields'] if f['object_id']=='0' and f['field']=='text_align:0')
        self.assertEqual(len(field['choices']),9)
        with zipfile.ZipFile(self.source) as archive: before = {n:archive.read(n) for n in archive.namelist()}
        for value in ALIGNMENTS:
            target = self.folder/f'align-{value}.xjp'
            save_copy(self.source,target,[dict(page=1,object_id='0',field='text_align:0',value=value)],snapshot['source_sha256'])
            with zipfile.ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                for name, raw in before.items():
                    if name!='PageScreens/1':self.assertEqual(archive.read(name),raw)
                expected = json.loads(before['PageScreens/1'])
                expected['shapes'][0]['Property']['Css']['Align']=value
                self.assertEqual(json.loads(archive.read('PageScreens/1')),expected)
            self.assertEqual(read_project(target)['pages'][0]['objects'][0]['variants'][0]['align'],value)
        self.assertEqual(self.source.read_bytes(),original)

    def test_reject_undefined_enums_and_boolean_without_creating_copy(self):
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        for index,value in enumerate((3,7,11,-1,True,'Middle_Left')):
            target = self.folder/f'rejected-{index}.xjp'
            with self.assertRaises(WriterError):
                save_copy(self.source,target,[dict(page=1,object_id='0',field='text_align:0',value=value)],digest)
            self.assertFalse(target.exists())

    def test_actual_canvas_text_function_places_all_nine_multiline_blocks(self):
        node = shutil.which('node')
        if not node:self.skipTest('Node.js not installed for pure renderer checks')
        payload = self.folder/'alignments.json'
        payload.write_text(json.dumps(ALIGNMENTS),encoding='utf-8')
        script = self.folder/'renderer-test.js'
        script.write_text(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8');
const source=html.slice(html.indexOf('function text(o,v){'),html.indexOf('function alarm(o){'));
const modes=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
const expected={0:['center',50,36],1:['center',50,10],2:['center',50,62],
4:['left',0,36],5:['left',0,10],6:['left',0,62],8:['right',100,36],9:['right',100,10],10:['right',100,62]};
let calls=[];
const ctx={save(){},restore(){},measureText(){return {fontBoundingBoxAscent:10,fontBoundingBoxDescent:2}},
fillText(value,x,y){calls.push([value,this.textAlign,this.textBaseline,x,y])}};
const scope=vm.createContext({ctx,data:{text_alignments:modes}});vm.runInContext(source,scope);
for(const [mode,[horizontal,x,y]] of Object.entries(expected)){
  calls=[];scope.text({width:100,height:80},{text:'first\r\nsecond',align:+mode,font:'Arial',font_size:12,row_gap:4});
  assert.deepEqual(calls,[['first',horizontal,'alphabetic',x,y],['second',horizontal,'alphabetic',x,y+16]]);
}
calls=[];scope.text({width:100,height:80},{text:'single',align:0,font:'Arial',font_size:12});
assert.deepEqual(calls,[['single','center','alphabetic',50,44]]);
calls=[];scope.text({width:100,height:80},{text:'unknown',align:99,font:'Arial',font_size:12});
assert.deepEqual(calls,[['unknown','center','alphabetic',50,44]]);
scope.data={}; // Existing running viewers have raw Align but no new enum metadata.
for(const [mode,[horizontal,x,y]] of Object.entries(expected)){
  calls=[];scope.text({width:100,height:80},{text:'first\r\nsecond',align:+mode,font:'Arial',font_size:12,row_gap:4});
  assert.deepEqual(calls,[['first',horizontal,'alphabetic',x,y],['second',horizontal,'alphabetic',x,y+16]]);
}
''',encoding='utf-8')
        result = subprocess.run([node,str(script),str(Path(__file__).with_name('viewer.html')),str(payload)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__=='__main__':unittest.main()
