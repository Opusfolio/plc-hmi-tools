"""扩容表格数组时同步文本声明，防止切换声明模式后丢失新增轴。"""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as E
from pathlib import Path
import unittest,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_import import apply_native

class ResizeTests(unittest.TestCase):
    def run_case(self,text,new='ST_Axis[5]'):
        stream=BytesIO()
        with ZipFile(stream,'w') as z:
            z.writestr('prjinfo.xmd','<Info><FileVersion>5</FileVersion></Info>')
            root=E.fromstring('<SerialGlobal><GlobalVarTableList><GVT><GVTName>GVL_Axis</GVTName><GlobalVars><VarDataInfo><BaseInfo><VarName>G_Axis</VarName><VarType>ST_Axis[4]</VarType></BaseInfo></VarDataInfo></GlobalVars><TextOfTextEditor/></GVT></GlobalVarTableList></SerialGlobal>')
            root.find('.//TextOfTextEditor').text=text;z.writestr('plc1/globalvartablelist.xmd',E.tostring(root))
        stream.seek(0);out={}
        with ZipFile(stream) as z:apply_native(z,out,[dict(kind='global',name='G_Axis',xml=f'<VarDataInfo><BaseInfo><VarName>G_Axis</VarName><VarType>{new}</VarType></BaseInfo></VarDataInfo>')])
        return E.fromstring(out['plc1/globalvartablelist.xmd'])
    def test_resizes_only_named_declaration(self):
        s='VAR_GLOBAL\n G_Axis : ARRAY[0..3] OF ST_Axis; // preserve\n Other : ARRAY[0..3] OF ST_Axis;\nEND_VAR'
        r=self.run_case(s)
        self.assertEqual(r.findtext('.//VarType'),'ST_Axis[5]')
        self.assertEqual(r.findtext('.//TextOfTextEditor'),s.replace('G_Axis : ARRAY[0..3]','G_Axis : ARRAY[0..4]'))
    def test_rejects_mismatched_decl(self):
        with self.assertRaisesRegex(ValueError,'不一致'):self.run_case('G_Axis : ARRAY[0..7] OF ST_Axis;')
    def test_rejects_ambiguous_decl(self):
        with self.assertRaisesRegex(ValueError,'唯一'):self.run_case('G_Axis : ARRAY[0..3] OF ST_Axis;\nG_Axis : ARRAY[0..3] OF ST_Axis;')
    def test_empty_inactive_text_stays_empty(self):
        self.assertIsNone(self.run_case('').findtext('.//TextOfTextEditor') or None)

if __name__=='__main__':unittest.main()
