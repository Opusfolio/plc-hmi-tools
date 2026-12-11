"""Shared-table type replacement must not overwrite unrelated declarations."""
from io import BytesIO
from pathlib import Path
import sys, unittest
from xml.etree import ElementTree as E
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_import import apply_native

def typedef(name, fields):
    r=E.Element('UserStructTypeInfo'); info=E.SubElement(r,'TypeInfo')
    E.SubElement(info,'TypeName').text=name
    E.SubElement(info,'TypeKind').text='Struct'
    members=E.SubElement(info,'Members')
    for name,typ in fields:
        m=E.SubElement(members,'MemberInfoStruct')
        E.SubElement(m,'MemberName').text=name;E.SubElement(m,'MemberType').text=typ
    return r

OLD='// before\nTYPE ST_A : STRUCT V : REAL; END_STRUCT END_TYPE\n// keep\nTYPE ST_B : STRUCT P : ARRAY[0..2] OF REAL; END_STRUCT END_TYPE\n'
NEW=OLD.replace('V : REAL','Time : REAL')

def archive():
    stream=BytesIO()
    root=E.Element('SerialUserTypeList');table=E.SubElement(E.SubElement(root,'UserTypeTableList'),'UserStructTypeTable')
    E.SubElement(table,'TextOfTextEditor').text=OLD;E.SubElement(table,'NeedRecompile').text='false'
    types=E.SubElement(table,'UserStructTypeList')
    types.extend([typedef('ST_A',[('V','REAL')]),typedef('ST_B',[('P','REAL[3]')])])
    with ZipFile(stream,'w') as z:
        z.writestr('prjinfo.xmd','<Info><FileVersion>5</FileVersion></Info>')
        z.writestr('plc1/usertypelist.xmd',E.tostring(root))
    stream.seek(0);return ZipFile(stream)

class TypeReplacementTests(unittest.TestCase):
    def item(self, declaration=NEW):
        return dict(kind='type',name='ST_A',xml=E.tostring(typedef('ST_A',[('Time','REAL')]),encoding='unicode'),declaration=declaration)
    def test_multiple_types_sequential_and_array_consistency(self):
        with archive() as z:
            changes={}
            final=NEW.replace('0..2','0..3')
            apply_native(z,changes,[self.item(),dict(kind='type',name='ST_B',xml=E.tostring(typedef('ST_B',[('P','REAL[4]')]),encoding='unicode'),declaration=final)])
            root=E.fromstring(changes['plc1/usertypelist.xmd'])
            self.assertEqual(root.findtext('.//TextOfTextEditor'),final)
            self.assertEqual(root.findtext('.//NeedRecompile'),'true')
            self.assertEqual([m.text for m in root.iter('MemberName')],['Time','P'])
    def test_rejects_unrelated_text_or_member_changes(self):
        for bad in [NEW.replace('// keep','// changed'),NEW.replace('0..2','0..3'),NEW.replace('Time : REAL','Wrong : REAL'),NEW+'\n']:
            with self.subTest(bad=bad),archive() as z,self.assertRaises(ValueError):apply_native(z,{},[self.item(bad)])
    def test_rejects_duplicate_or_missing_target_declaration(self):
        for bad in [NEW.replace('ST_A','ST_C'),NEW+'TYPE ST_A : STRUCT Time : REAL; END_STRUCT END_TYPE']:
            with archive() as z,self.assertRaises(ValueError):apply_native(z,{},[self.item(bad)])

if __name__=='__main__':unittest.main()
