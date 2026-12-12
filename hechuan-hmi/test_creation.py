"""Synthetic 1.3.68 table shapes only. No user project or vendor binaries."""
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from unittest.mock import patch

import creation
import writer


def project(mutator=None):
    db = sqlite3.connect(':memory:')
    db.executescript('''
        CREATE TABLE window_table(WNB INT PRIMARY KEY,WTY TEXT,WDA TEXT);
        CREATE TABLE element_table(EID INT PRIMARY KEY,EBN INT,ETY INT,BEW INT,EDA TEXT,PCN TEXT);
        CREATE TABLE location_table(URI INT PRIMARY KEY,UNT INT,UNA TEXT,ENN INT,STA INT,RFN INT,WFN INT,
        WOR INT,BIT INT,LEN INT,RWO INT,RAN INT,RSE INT,ROT TEXT,UES TEXT);
        CREATE TABLE opaque(data BLOB);
        INSERT INTO opaque VALUES(x'ff00');
    ''')
    page = [640,360,0,'#000000',0,'#ffffff','#ffffff',1,0,0,0,0,0,0,0,-1,-1,-1,0,1]
    db.execute('INSERT INTO window_table VALUES(10,?,?)', ('测试',json.dumps(page)))
    style = [0,0,'Example','#001122',18,1,0,0,0,0,0,1,0,42,20,1,1]
    body = dict(CTP=dict(TPU=0),OBS=dict(NOR=[0,0,10,10,80,40,0]),SBS=dict(SUE=[0]),
                TEX=dict(TCB=['示例'],DIS=[[style]],TCT=[1,0,0,0,0,0]))
    props = dict(EGI=0,ESI=0)
    if mutator:
        mutator(body,props)
    db.execute('INSERT INTO element_table VALUES(655361,10,1,4001,?,?)',(json.dumps(body),json.dumps(props)))
    for n in (1,2):
        db.execute('INSERT INTO location_table VALUES(?,0,"LB",0,-1,0,0,?,-1,1,0,0,0,?,?)',
                   (n,n,'[0,0,0,[],[],0,"",[],0,0,0,0]',json.dumps(['',str(n),'','Local HMI'])))
        lamp=dict(CTP=dict(BEK=[0,0,0.5],BIR=0,DES='',RED=n),OBS=dict(NOR=[0,0,n*40,100,32,32,0]),SBS=dict(SUE=[0]))
        db.execute('INSERT INTO element_table VALUES(?,10,5,?,?,?)',
                   (655361+n,4001+n,json.dumps(lamp),json.dumps(dict(ESI=n-1,EGI=0))))
    db.commit(); payload=db.serialize(); db.close()
    return writer.MAGIC+struct.pack('>HIBBII',1,17,17,1,28,len(payload))+b'Cell.db'+payload


class CreationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.source=Path(tmp.name)/'source.hmi'; self.out=Path(tmp.name)/'copy.hmi'
        self.source.write_bytes(project())
        self.item=dict(op='add',page=10,object_id='655361',target_page=10,x=90,y=10,
                       expected=dict(type=1,name='TX_0',bounds=[10,10,80,40]))
        self.blank=dict(op='blank_page',page=10,target_page=11,name='独立页',
                        expected=dict(name='测试',size=[640,360],count=3))

    def save(self,*items):
        raw=self.source.read_bytes()
        try:
            return writer.save_copy(self.source,self.out,list(items),writer._sha(raw))
        finally:
            self.assertEqual(self.source.read_bytes(),raw)

    def reject(self,*items):
        with self.assertRaises(ValueError):
            self.save(*items)
        self.assertFalse(self.out.exists())

    def test_template_and_grid(self):
        report=creation.templates(self.source,10,'655361')
        self.assertEqual(report['templates'][0]['expected'],self.item['expected'])
        changes=[dict(field='text:0:0',expected='示例',value='复核'),dict(field='color:0:0',expected='#001122',value='#ff1100')]
        out=self.save(dict(self.item,grid=dict(rows=2,columns=3,dx=80,dy=40),changes=changes))
        self.assertEqual([r['name'] for r in out['created']],[f'TX_{n}' for n in range(1,7)])
        self.assertEqual(writer.read_controls(self.out,10,object_id='655364')[1][0]['texts'],['复核'])
        self.assertFalse(out['vendor_open_verified'])

    def test_copy_page_and_name(self):
        out=self.save(self.blank,dict(self.item,target_page=11),dict(self.blank,op='copy_page',page=11,
                      expected=dict(name='独立页',size=[640,360],count=1),name='副本页',target_page=12))
        self.assertEqual([a['object_id'] for a in out['created']],['720897','786433'])
        self.assertEqual(out['created'][1]['source_page'],11)

    def test_read_binding_never_updates_shared_location(self):
        lamp=dict(self.item,object_id='655362',expected=dict(type=5,name='BL_0',bounds=[40,100,32,32]),
                  binding=dict(expected=dict(RED=1),value=2))
        self.reject(dict(lamp,binding=dict(expected=dict(RED=1),value=3)))
        out=self.save(lamp)
        self.assertEqual(out['references'][0]['direct_users']['RED'],[[10,'655363'],[10,'655364']])
        self.assertEqual(out['created'][0]['dependencies'],{'RED':2})

    def test_unknown_nested_dependency_refused(self):
        for mutate in (lambda d,p:d['TEX'].update(UID='shared'), lambda d,p:d['CTP'].update(extra=0),
                       lambda d,p:d['TEX']['DIS'][0][0].__setitem__(0,{'link':1}),
                       lambda d,p:p.update(unknown={'link':1}),lambda d,p:d.update(PBS=dict(IIN=1,IDE=['x.png'])),
                       lambda d,p:d['SBS'].update(SUE=[1,0,8]),lambda d,p:d['OBS']['NOR'].__setitem__(6,5)):
            self.source.write_bytes(project(mutate));self.reject(self.item)

    def test_new_page_auto_id_and_unverified_text_schema(self):
        page=dict(self.blank); del page['target_page']
        text=dict(op='add_text',target_page=11,x=1,y=1,width=80,height=40,text='示例',expected=dict(name='独立页',size=[640,360]))
        self.reject(page,text)
        self.assertEqual(self.save(page)['created_pages'][0]['page'],11)

    def test_binding_role_split_and_mismatched_witness(self):
        with sqlite3.connect(':memory:') as db:
            db.deserialize(writer._package(self.source.read_bytes())[2]['data'])
            plan=creation.Plan(db)
            for roles in ({'RED':1,'WRI':2},{'RED':1,'WRI':1}):
                data=dict(CTP=dict(roles,IEF=1),FOM=dict(VDF=7))
                plan.witnesses[15,2]=[dict(CTP=dict(RED=2,WRI=2,IEF=1),FOM=dict(VDF=11))]
                with self.assertRaisesRegex(ValueError,'分离|格式'):
                    plan.bind(dict(binding=dict(expected=roles,value=2)),15,data,dict(EDA={}))

    def test_catalog_tracks_verified_creation_separately(self):
        from control_guide import catalog
        entries=catalog()['entries']
        self.assertEqual(len(entries),82)
        self.assertEqual(sum(e['creation']['file_readback'] for e in entries),25)
        self.assertFalse(any(e['creation']['vendor_open_verified'] for e in entries))

    def test_wrong_selector_and_old_values(self):
        for diff in (dict(page=11),dict(object_id='0655361'),dict(target_page=49),dict(expected={}),
                     dict(expected=dict(self.item['expected'],type=True)),dict(x=True),dict(width=0),dict(y=321),
                     dict(changes=[dict(field='text:0:0',expected='非原值',value='替换')]),dict(allow_overlap=1),
                     dict(object_name='TX_0'),dict(op='delete')):
            self.reject(dict(self.item,**diff))

    def test_atomic_overlap_and_page_conflicts(self):
        self.reject(self.item,self.item)
        self.reject(self.blank,self.blank)
        self.reject(dict(self.blank,name='测试'))
        self.reject(dict(self.item,x=89))
        added=self.save(dict(self.item,x=89,allow_overlap=True))['created'][0]
        self.assertEqual(added['overlaps'],[[10,'655361']])

    def test_refuse_unplanned_insert_even_if_database_valid(self):
        original=creation.plan
        def tamper(db,items):
            additions,*report=original(db,items)
            class Diverging(list):
                def __iter__(self):
                    for row in super().__iter__():
                        yield row if not getattr(self,'used',False) else (*row[:-1],'{}')
                    self.used=True
            additions['element_table']=Diverging(additions['element_table'])
            return additions,*report
        with patch('creation.plan',tamper):
            self.reject(self.item)

    def test_no_creation_from_mixed_legacy_manifest(self):
        self.reject(self.item,dict(page=10,object_id='655361',field='x',expected=10,value=25))

    def test_existing_target_and_old_source_hash(self):
        with self.assertRaises(ValueError):
            writer.save_copy(self.source,self.out,[self.item],'0'*64)
        self.assertFalse(self.out.exists());self.out.write_bytes(b'untouched')
        with self.assertRaises(ValueError):
            self.save(self.item)
        self.assertEqual(self.out.read_bytes(),b'untouched')


if __name__=='__main__':
    unittest.main()
