import hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from xjp_author import create_new_project
from xjp_writer import WriterError

class AuthorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.w=Path(self.tmp.name);self.src=self.w/'blank.xjtmp'
        with zipfile.ZipFile(self.src,'w') as z:z.writestr('ContextGroup/Context','{}');z.writestr('PagesGroup/Pages','{}');z.writestr('Unknown/native.bin',b'keep-native')
        self.sha=hashlib.sha256(self.src.read_bytes()).hexdigest();self.ctx={'Setting':{'ScreenWidth':800,'ScreenHeight':480,'SelSeries':{'Width':800,'Height':480}},'Macros':{'macros':{}}}
        self.label='PLC1/Fixture/Request';self.data=dict(DevId=1,DBId=2,StaNo=1,RegType=20,Addr=100,Addr2=-1,Count=1,DataType=1,DataFmt=3,LHBytes=0,IsBool=False,UsedLabelName=self.label)
        self.prop=dict(X=0,Y=0,Width=100,Height=48,Position='0, 0',Size='100, 48',WinNo=1,CtrlName='Button0',PressStates=[{'Name':'SetCoil','Opt':0,'WriteVarIdRef':{'VarInfo':self.data}}],ReleaseStates=[])
        self.page={'WinId':1,'Size':{'W':800,'H':480},'Tempelement':{'TopWinId':0,'BottomWinId':0},'shapes':[{'$type':'Hmi.Units.Component.FunctionKey.FunctionKeyControl','Property':self.prop}]}
    def save(self,**kw):
        args=dict(template=self.src,output=self.w/'new.xjp',context=self.ctx,pages=[self.page],global_pages={},labels={self.label:self.data.copy()},allowed_writes={self.label},expected_sha256=self.sha);args.update(kw);return create_new_project(**args)
    def test_new_copy_preserves_unknown_template_members(self):
        r=self.save();self.assertTrue(r['verified_crc']);self.assertTrue(r['source_unchanged'])
        with zipfile.ZipFile(r['output_path']) as z:self.assertEqual(z.read('Unknown/native.bin'),b'keep-native')
    def test_accepts_native_editor_margin_without_changing_screen_coordinates(self):
        self.page['pageConfig']={'cfg':{'CtxLocation':'300, 300'}}
        self.prop.update(X=300,Y=300,Position='300, 300')
        r=self.save()
        with zipfile.ZipFile(r['output_path']) as z:
            p=json.loads(z.read('PageScreens/1'));self.assertEqual(p['shapes'][0]['Property']['X']-300,0)
    def test_refuses_unapproved_feedback_write(self):
        with self.assertRaises(WriterError):self.save(allowed_writes=set())
    def test_refuses_address_changed_after_conversion(self):
        expected=self.data.copy();expected['Addr']+=1
        with self.assertRaises(WriterError):self.save(labels={self.label:expected})
    def test_refuses_existing_output_and_original(self):
        self.save()
        with self.assertRaises(WriterError):self.save()
        with self.assertRaises(WriterError):self.save(output=self.src)
    def test_refuses_changed_source(self):
        with self.assertRaises(WriterError):self.save(expected_sha256='0'*64)
    def test_refuses_out_of_screen_and_unknown_actions(self):
        self.prop['X']=799
        with self.assertRaises(WriterError):self.save()
        self.prop['X']=0;self.prop['PressStates'][0]['Name']='RunMacro'
        with self.assertRaises(WriterError):self.save()
    def test_refuses_missing_navigation(self):
        self.prop['PressStates']=[dict(Name='SwitchScreen',Action=2,WinNo=2)]
        with self.assertRaises(WriterError):self.save()

    def test_numbered_navigation_rejects_start_screen_mode(self):
        self.prop['PressStates']=[dict(Name='SwitchScreen',Action=0,WinNo=1)]
        with self.assertRaises(WriterError):self.save()
        self.prop['PressStates'][0]['Action']=2
        self.assertTrue(self.save()['verified_crc'])

    def test_shared_bottom_requires_reciprocal_page_list(self):
        self.page['Tempelement']['BottomWinId']=99
        layer=dict(WinId=99,Size=self.page['Size'],Tempelement=dict(TopWinId=0,BottomWinId=0),shapes=[])
        with self.assertRaises(WriterError):self.save(pages=[self.page,layer])
        layer['UsedBtmWinIds']=[1]
        self.assertTrue(self.save(pages=[self.page,layer])['verified_crc'])

if __name__=='__main__':unittest.main()
