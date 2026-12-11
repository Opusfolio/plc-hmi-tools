import copy,hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from canvas_origin import load_origin_snapshot,save_origin_copy
from xjp_writer import WriterError
from xjp_envelope import wrap_xjp,unwrap_xjp
from io import BytesIO

class OriginTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.w=Path(self.tmp.name);self.src=self.w/'source.xjp'
        self.prop=dict(Position='0, 12',X=0,Y=12,Size='100, 48',Width=100,Height=48,OutRectX=-1,OutRectY=11,OutRectW=102,OutRectH=50,RotateAngle=0,MirrorState=0,RotateCenter=None,AttachPointList=None,ApCalculatorList=None,ReadVar={'VarInfo':{'Addr':1234,'RegType':13}},PressStates=[{'Name':'unmodified-action'}],Unknown={'Decimal':1e99})
        self.page=dict(WinId=1,Size={'W':800,'H':480},pageConfig={'cfg':dict(CtxLocation='0, 0',Width=800,Height=480,CtxWidth=800,CtxHeight=480,Rect='0, 0, 800, 480')},shapes=[{'Property':self.prop}])
        self.write()
    def write(self,wrapped=False):
        b=BytesIO()
        with zipfile.ZipFile(b,'w') as z:
            raw=json.dumps(self.page).encode().replace(b'1e+99',b'1.000000000000000e+099')
            z.writestr('PageScreens/1',raw);z.writestr('PageScreens/25010',b'{"WinId":25010,"native":"keep"}');z.writestr('ContextGroup/Context',b'{"secret":"preserve","device":"preserve"}');z.writestr('resource.bin',b'keep')
        self.src.write_bytes(wrap_xjp(b.getvalue(),1) if wrapped else b.getvalue())
    def save(self,**kw):
        a=dict(source=self.src,out=self.w/'copy.xjp',page_numbers=[1],expected_sha256=load_origin_snapshot(self.src)['source_sha256']);a.update(kw);return save_origin_copy(**a)
    def test_origin_and_geometry_move_together_without_touching_actions_or_unknown_bytes(self):
        before=self.src.read_bytes();r=self.save()
        with zipfile.ZipFile(self.src) as a,zipfile.ZipFile(r['output_path']) as b:
            self.assertEqual(a.namelist(),b.namelist());self.assertIsNone(b.testzip())
            for n in a.namelist():
                if n!='PageScreens/1':self.assertEqual(a.read(n),b.read(n))
            raw=b.read('PageScreens/1');self.assertIn(b'1.000000000000000e+099',raw);p=json.loads(raw);q=p['shapes'][0]['Property']
            self.assertEqual(p['pageConfig']['cfg']['CtxLocation'],'300, 300');self.assertEqual((q['X']-300,q['Y']-300),(0,12));self.assertEqual((q['OutRectX'],q['OutRectY']),(299,311));self.assertEqual(q['ReadVar'],self.prop['ReadVar']);self.assertEqual(q['PressStates'],self.prop['PressStates'])
        self.assertEqual(self.src.read_bytes(),before)
    def test_preserves_aesenc_format(self):
        self.write(True);r=self.save();raw=Path(r['output_path']).read_bytes();self.assertTrue(raw.startswith(b'AESENC'));self.assertEqual(load_origin_snapshot(r['output_path'])['pages'][0]['origin'],[300,300])
    def test_rejects_overwrite_or_changed_source(self):
        self.save()
        with self.assertRaises(WriterError):self.save()
        with self.assertRaises(WriterError):self.save(expected_sha256='0'*64)
        with self.assertRaises(WriterError):self.save(out=self.src)
    def test_rejects_unknown_grouped_or_rotated_geometry(self):
        self.prop['RotateAngle']=30;self.write()
        with self.assertRaises(WriterError):self.save()
        self.prop['RotateAngle']=0;self.page['shapes'][0]['shapes']=[];self.write()
        with self.assertRaises(WriterError):self.save()
    def test_rejects_missing_page(self):
        with self.assertRaises(WriterError):self.save(page_numbers=[99])

if __name__=='__main__':unittest.main()
