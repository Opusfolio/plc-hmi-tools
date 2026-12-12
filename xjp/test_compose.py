"""Synthetic, offline XJP authoring regression tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from xjp_compose import MODELS, SWITCH, COIL
from xjp_writer import _sha, WriterError, compose_copy


def shape(page, typ='GRectangleControl', name='R0'):
    model = MODELS[typ]
    p = {'$type':model['property'], 'CtrlName':name, 'WinNo':page, 'Position':'300, 300', 'Size':'20, 20',
         'X':300,'Y':300,'Width':20,'Height':20,'OutRectX':300,'OutRectY':300,'OutRectW':20,'OutRectH':20,
         'MinSize':'1, 1','MaxSize':'0, 0'}
    if typ=='GRectangleControl':
        p.update(UseLine=False,Line={'Weight':1,'Color':0}, Fill={'BackColor':0})
    else:
        p.update(PressStates=[{'$type':SWITCH,'Name':'SwitchScreen','Action':2,'WinNo':1,'PswUsed':False,
                               'PromptNoPerm':False,'Func':4,'PermRange':0}],ReleaseStates=[])
    return {'$type':model['shape'],'Property':p,'CtrlIdx':page<<16,'Order':0}


def page(pid):
    return dict(WinId=pid,WinName='Page'+str(pid),pageConfig=dict(cfg=dict(CtxLocation='300, 300')),
                Size=dict(W=800,H=480),Tempelement=dict(TopWinId=0,BottomWinId=0),shapes=[shape(pid)])


class ComposeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src = Path(folder.name)/'src.xjp'
        self.out = self.src.with_name('copy.xjp')
        self.pages = [page(1),page(2)]
        self.tables = {}
        self.ref = dict(page=1,object_id='0',type='GRectangleControl',expected='R0')
        self.item = dict(page=2,template=self.ref,bounds=[30,40,40,40])
        self.plan = dict(controls=[self.item])

    def save(self):
        with ZipFile(self.src,'w') as z:
            z.writestr('ContextGroup/Context',json.dumps({'$type':'Hmi.Project.VerConvert.ProjectLoader.Project_Loader_V3+ContextGroup, Hmi.Project','Ver':3,'Info':{'FmtVer':20401},'DataTables':self.tables}))
            z.writestr('unknown.bin',b'keep')
            for d in self.pages:
                z.writestr('PageScreens/'+str(d['WinId']),json.dumps(d,indent=2))
        self.sha = _sha(self.src.read_bytes())

    def run_plan(self):
        self.save()
        return compose_copy(self.src,self.out,self.plan,self.sha)

    def refused(self):
        with self.assertRaises(WriterError):
            self.run_plan()
        self.assertFalse(self.out.exists())

    def test_grid_cross_page_identity_and_preservation(self):
        self.item.update(grid=dict(rows=2,columns=3,dx=45,dy=45),set={'fill_color':dict(expected=0,value='#123456')})
        result = self.run_plan()
        self.assertEqual(len(result['changed']),6)
        with ZipFile(self.out) as z, ZipFile(self.src) as before:
            for k in ('PageScreens/1','unknown.bin','ContextGroup/Context'):
                self.assertEqual(z.read(k),before.read(k))
            s = json.loads(z.read('PageScreens/2'))['shapes']
            self.assertEqual(s[0],self.pages[1]['shapes'][0])
            self.assertEqual([v['CtrlIdx'] for v in s],[(2<<16)+i for i in range(7)])
            self.assertEqual(s[-1]['Property']['Position'],'420, 385')
            self.assertEqual(s[-1]['Property']['Fill']['BackColor'],0x563412)
        self.assertEqual(_sha(self.src.read_bytes()),self.sha)

    def test_invalid_or_colliding_items_are_atomic(self):
        for bad in [dict(page=True),dict(page=20001),dict(name='r0'),dict(bounds=[795,30,10,10]),
                    dict(bounds=[0,0,20,20]),dict(allow_overlap=1),dict(template=dict(self.ref,expected='X')),
                    dict(template=dict(self.ref,object_id='90')),dict(set={'fill_color':dict(expected=False,value='#000000')}),
                    dict(grid=dict(rows=1001,columns=1,dx=1,dy=1)),dict(script='no')]:
            with self.subTest(bad=bad):
                self.plan['controls']=[self.item,dict(self.item,**bad)]
                self.refused()

    def test_blank_copy_and_original_template(self):
        self.plan['pages']=[dict(page=3,name='A',mode='copy',from_page=1,expected='Page1'),
                            dict(page=4,name='B',mode='blank',from_page=2,expected='Page2')]
        self.item['page']=4
        self.assertEqual(self.run_plan()['new_pages'],[3,4])
        with ZipFile(self.out) as z:
            for n in (3,4):
                obj=json.loads(z.read(f'PageScreens/{n}'))['shapes'][0]
                self.assertEqual(obj['Property']['WinNo'],n)
                self.assertEqual(obj['CtrlIdx'],n<<16)

    def test_auto_number_reserves_explicit_ids_and_accepts_new_page_name(self):
        self.plan['pages']=[dict(name='Test',mode='blank',from_page=1,expected='Page1'),
                            dict(page=3,name='Other',mode='blank',from_page=2,expected='Page2'),
                            dict(name='Last',mode='blank',from_page=1,expected='Page1')]
        del self.item['page']
        self.item['new_page']='Test'
        result=self.run_plan()
        self.assertEqual(result['new_pages'],[4,3,5])
        self.assertEqual(result['changed'][0]['page'],4)

    def test_template_free_controls_and_new_page_reference(self):
        self.plan={'pages':[dict(page=3,name='独立页',mode='blank',from_page=1,expected='Page1'),
                            dict(page=4,name='目标页',mode='blank',from_page=2,expected='Page2')],
                   'controls':[dict(page=3,create=dict(type='GRectangleControl'),bounds=[0,0,120,40]),
                               dict(page=3,create=dict(type='StaticStringControl',text='新标题'),bounds=[5,50,110,30]),
                               dict(page=3,create=dict(type='FunctionKeyControl',text='返回',target_page=4),bounds=[5,90,110,40])]}
        self.assertEqual(len(self.run_plan()['changed']),3)
        with ZipFile(self.out) as z:
            objs=json.loads(z.read('PageScreens/3'))['shapes']
            self.assertEqual(objs[1]['Property']['Txt']['ManualTxts'],['新标题'])
            self.assertEqual(objs[2]['Property']['PressStates'][0]['WinNo'],4)
            self.assertEqual(json.loads(z.read('PageScreens/4'))['UsedCtrls'],{'3':['FB2']})
            self.assertEqual(len({s['CtrlIdx'] for s in objs}),3)

    def test_reject_missing_label_or_ambiguous_creation_mode(self):
        self.item['by_label']=dict(type='DigitalControl',expected='D0',role='read',label='PLC/A')
        self.refused()
        del self.item['template']
        self.refused()
        self.item.pop('by_label')
        self.item['create']=dict(type='FunctionKeyControl',text='返回',target_page=True)
        self.refused()

    def test_public_layer_collision(self):
        self.pages[0]['UsedBtmWinIds']=[2]
        self.pages[1]['Tempelement']['BottomWinId']=1
        self.pages[1]['shapes']=[]
        self.item['bounds']=[0,0,20,20]
        self.refused()
        self.item['allow_overlap']=True
        self.assertEqual(self.run_plan()['changed'][0]['overlaps'],['1:0'])

    def test_reject_unknown_dependency_or_stale_output(self):
        p=self.pages[0]['shapes'][0]['Property']
        p['NewVendorRef']=1
        self.refused()
        del p['NewVendorRef']
        self.run_plan()
        before=self.out.read_bytes()
        for dst,h in [(self.src,self.sha),(self.out,self.sha),(self.src.with_name('bad.xjp'),'0'*64)]:
            with self.assertRaises(WriterError):
                compose_copy(self.src,dst,self.plan,h)
        self.assertEqual(self.out.read_bytes(),before)

    def test_shared_status_demands_explicit_detachment_and_reserves_stale_names(self):
        from xjp_compose import local_text
        s=shape(1,'FunctionKeyControl','FB0'); self.pages[0]['shapes']=[s]
        self.ref.update(type='FunctionKeyControl',expected='FB0')
        s['Property']['Txt']=dict(local_text(['A','B']),Id=18,LabelName='S018')
        self.tables={'StrStatusDT':{'StringStatusDt':[dict(Id=18,Langs=[['A','A1'],['B','B1']],
                      UsedCtrls={'1':{'$values':['FB0']},'2':{'$values':['FB1']}})]}}
        self.refused()
        self.item['set']={'texts':dict(expected=['A','B'],value=['C','D'])}
        result=self.run_plan()
        self.assertEqual(result['changed'][0]['name'],'FB2')
        with ZipFile(self.out) as new, ZipFile(self.src) as old:
            self.assertEqual(new.read('ContextGroup/Context'),old.read('ContextGroup/Context'))
            txt=json.loads(new.read('PageScreens/2'))['shapes'][-1]['Property']['Txt']
            self.assertEqual(txt,local_text(['C','D']))

    def test_refuse_registered_switch_and_counted_resource(self):
        s=shape(1,'FunctionKeyControl','FB0'); self.pages[0]['shapes']=[s]
        self.ref.update(type='FunctionKeyControl',expected='FB0')
        self.pages[0]['UsedCtrls']={'1':['FB0']}
        self.refused()
        self.pages[0]['UsedCtrls']={}
        s['Property']['Keys']=[{'KeyVal':'K','Item':{'Key':'K','IsShare':False,'RefCount':1,
              '$type':'Hmi.Project.Units.Resource.CustomDrawingResourceItem'}}]
        self.refused()
        s['Property']['Keys'][0]['Item']['RefCount']=0
        self.assertIn('reverse_warning',self.run_plan()['changed'][0]['actions'][0])

    def test_function_key_rejects_unverified_actions(self):
        s=shape(1,'FunctionKeyControl','FB0'); self.pages[0]['shapes']=[s]
        self.ref.update(type='FunctionKeyControl',expected='FB0')
        action=s['Property']['PressStates'][0]
        for patch in [dict(PermRange=1),dict(Func=4.0),dict(WinNo=True),dict(Action=0),dict(WinNo=3),
                      dict(PswUsed=True),dict(Script='x'),{'$type':COIL,'Name':'SetCoil','Func':0}]:
            s['Property']['PressStates']=[dict(action,**patch)]
            self.refused()
        s['Property']['PressStates']=[action]
        self.item['set']={'target_page:PressStates:0':dict(expected=1,value=2)}
        self.assertEqual(self.run_plan()['changed'][0]['actions'][0]['target'],2)

    def test_cli_requires_exact_compose_options_and_unique_json_keys(self):
        self.save()
        plan=self.src.with_suffix('.json')
        cmd=[sys.executable,'-B',str(Path(__file__).parent),str(self.src),'--compose',str(plan),
             '--save-copy',str(self.out),'--expected-sha256',self.sha]
        for raw,args in [('{"controls":[],"controls":[]}',[]),(json.dumps(self.plan),['--fields'])]:
            plan.write_text(raw,encoding='utf8')
            self.assertNotEqual(subprocess.run(cmd+args,capture_output=True).returncode,0)
            self.assertFalse(self.out.exists())
        result=subprocess.run(cmd,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)['verified_crc'])
