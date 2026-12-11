"""主入口、变量表重命名和POU分类的原生记录保护测试。"""
from io import BytesIO
from pathlib import Path
import sys,unittest,copy
from xml.etree import ElementTree as E
from zipfile import ZipFile,ZIP_DEFLATED

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_import import apply_native

def archive():
    stream=BytesIO()
    gv='''<SerialGlobal><GlobalVarTableList>
    <GVT><GVTName>_SYS_AXIS</GVTName><GVTClassify>GTV_SYS</GVTClassify><GlobalVars /></GVT>
    <GVT><GVTName>全局变量表</GVTName><GVTClassify>GTV_DEFAULT</GVTClassify><GlobalVars /><TextOfTextEditor /></GVT>
    <GVT><GVTName>GVL_IO</GVTName><GVTClassify>GTV_DEFAULT</GVTClassify><GlobalVars>
    <VarDataInfo><BaseInfo><VarName>A00_Mian_1</VarName><IsSysVar>false</IsSysVar><VarType>A00_Mian</VarType><VarAnonMapAddr>[D100,D150]</VarAnonMapAddr><VarComment /></BaseInfo><Childs /></VarDataInfo>
    <VarDataInfo><BaseInfo><VarName>DI_Keep</VarName><IsSysVar>false</IsSysVar><VarType>BIT</VarType><VarMap>X0</VarMap></BaseInfo></VarDataInfo>
    </GlobalVars><TextOfTextEditor>VAR_GLOBAL
    DI_Keep AT &amp;X0 : BIT;
    A00_Mian_1 : A00_Mian;
END_VAR
    </TextOfTextEditor></GVT></GlobalVarTableList></SerialGlobal>'''
    with ZipFile(stream,'w',ZIP_DEFLATED) as z:
        z.writestr('prjinfo.xmd','<Info><FileVersion>5</FileVersion></Info>')
        z.writestr('plc1/globalvartablelist.xmd',gv)
        z.writestr('plc1/poulist.xmd','<SerialPOU><STPOUList><POUInfo><Name>PRG_Main</Name><Type>FunctionBlock</Type><SourceCode /></POUInfo><POUInfo><Name>FB_Axis</Name><Type>FunctionBlock</Type><SourceCode /></POUInfo></STPOUList></SerialPOU>')
        z.writestr('plc1/gloalfolderlist.xmd','<SerialFolders><Version>0</Version><GloalFolderList /></SerialFolders>')
        nodes='0:0,0,2,LD\tSM0,11,0,45,A00_Mian_1\t(\t),'
        z.writestr('plc1/ladnodes_instlist.xmd','<Ladder><LadNodes><CompressLadNodes>'+nodes+'</CompressLadNodes></LadNodes></Ladder>')
        z.writestr('plc1/ladmodules.xmd','<Modules><LadModuleInfos><LadModuleInfo><LadNodes><CompressLadNodes>'+nodes+'</CompressLadNodes></LadNodes></LadModuleInfo></LadModuleInfos></Modules>')
    stream.seek(0)
    return ZipFile(stream)

def folder_xml(members=('PRG_Main','FB_Axis')):
    r=E.fromstring('<SerialFolders><Version>0</Version><GloalFolderList /></SerialFolders>')
    f=E.SubElement(r.find('GloalFolderList'),'IECFolderLibrarySerializable')
    for tag,value in [('Name','01_Main'),('Type','143'),('CurDepth','1'),('ID','ca6c6d1c-f570-4f3d-a9ae-f6ac1e6a5b5f')]:E.SubElement(f,tag).text=value
    for tag in ['ChildFolders','ChildUserTypeTables','ChildGlobalVarTables','ChildPOUs','ChidPOULibrarys','POULibParentFolderIDs']:E.SubElement(f,tag)
    for name in members:E.SubElement(f.find('ChildPOUs'),'string').text=name
    return r

class OrganizationTests(unittest.TestCase):
    def test_rename_table_preserves_declarations(self):
        with archive() as z:
            intended={};apply_native(z,intended,[dict(kind='rename_global_table',name='全局变量表',xml='<GVTName>GVL_Main</GVTName>')])
            root=E.fromstring(intended['plc1/globalvartablelist.xmd'])
            self.assertIn('GVL_Main',[v.text for v in root.iter('GVTName')])
            self.assertIn(b'<VarMap>X0</VarMap>',intended['plc1/globalvartablelist.xmd'])
            self.assertIn(b'DI_Keep AT &amp;X0 : BIT;',intended['plc1/globalvartablelist.xmd'])
            self.assertEqual({n for n,v in intended.items() if z.read(n)!=v},{'plc1/globalvartablelist.xmd'})
    def test_rename_rejects_system_table_and_conflict(self):
        for old,new in [('_SYS_AXIS','GVL_System'),('全局变量表','GVL_IO')]:
            with archive() as z,self.assertRaises(ValueError):apply_native(z,{},[dict(kind='rename_global_table',name=old,xml='<GVTName>'+new+'</GVTName>')])
    def test_pou_folder_members_are_existing_and_unique(self):
        with archive() as z:
            intended={};apply_native(z,intended,[dict(kind='pou_folders',name='POU',xml=E.tostring(folder_xml(),encoding='unicode'))])
            self.assertEqual({n for n,v in intended.items() if z.read(n)!=v},{'plc1/gloalfolderlist.xmd'})
            self.assertEqual([v.text for v in E.fromstring(intended['plc1/gloalfolderlist.xmd']).findall('.//ChildPOUs/string')],['PRG_Main','FB_Axis'])
    def test_pou_folder_rejects_unknown_and_duplicate(self):
        for members in [('DoesNotExist',),('PRG_Main','PRG_Main')]:
            with archive() as z,self.assertRaises(ValueError):apply_native(z,{},[dict(kind='pou_folders',name='POU',xml=E.tostring(folder_xml(members),encoding='unicode'))])
    def test_pou_folder_rejects_nested_or_foreign_classification(self):
        root=folder_xml();E.SubElement(root.find('.//ChildGlobalVarTables'),'string').text='GVL_IO'
        with archive() as z,self.assertRaises(ValueError):apply_native(z,{},[dict(kind='pou_folders',name='POU',xml=E.tostring(root,encoding='unicode'))])
    def test_main_entry_updates_both_mirrors_and_moves_only_instance(self):
        with archive() as z:
            intended={}
            apply_native(z,intended,[dict(kind='rename_global_table',name='全局变量表',xml='<GVTName>GVL_Main</GVTName>'),dict(kind='main_entry',name='PRG_Main_1',xml='<MainEntry><PreviousInstance>A00_Mian_1</PreviousInstance><InstanceName>PRG_Main_1</InstanceName><TypeName>PRG_Main</TypeName><TableName>GVL_Main</TableName></MainEntry>')])
            root=E.fromstring(intended['plc1/globalvartablelist.xmd'])
            table=next(t for t in root.findall('GlobalVarTableList/GVT') if t.findtext('GVTName')=='GVL_Main')
            self.assertEqual(table.findtext('GlobalVars/VarDataInfo/BaseInfo/VarName'),'PRG_Main_1')
            self.assertNotIn(b'A00_Mian_1',intended['plc1/globalvartablelist.xmd'])
            self.assertIn(b'<VarMap>X0</VarMap>',intended['plc1/globalvartablelist.xmd'])
            for n in ['plc1/ladnodes_instlist.xmd','plc1/ladmodules.xmd']:
                self.assertIn(b'PRG_Main_1\t(\t)',intended[n]);self.assertNotIn(b'A00_Mian_1',intended[n])
    def test_main_entry_rejects_unknown_pou_type(self):
        with archive() as z,self.assertRaises(ValueError):apply_native(z,{},[dict(kind='main_entry',name='PRG_Main_1',xml='<MainEntry><PreviousInstance>A00_Mian_1</PreviousInstance><InstanceName>PRG_Main_1</InstanceName><TypeName>Unknown</TypeName><TableName>GVL_IO</TableName></MainEntry>')])

if __name__=='__main__':unittest.main(verbosity=2)
