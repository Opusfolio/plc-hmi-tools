"""Exercise typed renames without renaming instance identifiers or system types."""

from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_import import apply_native


def sample(body="FB_Device_1();\n//调用FB_Device接口"):
    stream = BytesIO()
    source = f"""
<SerialPOU><STPOUList>
  <POUInfo><Name>FB_Device</Name><Type>FunctionBlock</Type><Language>ST</Language>
    <EncryptInfo><IsEncrypt>false</IsEncrypt></EncryptInfo><SourceCode/>
    <STResultCode>FUNCTION_BLOCK FB_Device
    END_FUNCTION_BLOCK</STResultCode><ResultCode>FB_Device_BODY</ResultCode>
    <TypeAttributes><CommentInfos><CompleteName>FB_Device.member</CompleteName></CommentInfos></TypeAttributes>
  </POUInfo>
  <POUInfo><Name>Dispatch</Name><Type>FunctionBlock</Type><Language>ST</Language>
    <ParamVars><VarDataInfo><BaseInfo><VarName>array</VarName><VarType>FB_Device[4]</VarType></BaseInfo></VarDataInfo>
      <VarDataInfo><BaseInfo><VarName>axis</VarName><VarType>BMC_AxisType</VarType></BaseInfo></VarDataInfo></ParamVars>
    <SourceCode>{body}</SourceCode><ResultCode>old generated definition</ResultCode>
  </POUInfo>
</STPOUList></SerialPOU>"""
    variables = """
<Root><GlobalVarTableList><GVT><GlobalVars>
  <VarDataInfo><BaseInfo><VarName>FB_Device_1</VarName><VarType>FB_Device</VarType>
    <VarValue>{"DataName":"FB_Device_1","DataType":"FB_Device","Childs":[]}</VarValue>
    <VarAnonMapAddr>D1</VarAnonMapAddr></BaseInfo></VarDataInfo>
</GlobalVars><TextOfTextEditor>VAR_GLOBAL
  FB_Device_1 : FB_Device;
END_VAR</TextOfTextEditor></GVT></GlobalVarTableList></Root>"""
    with ZipFile(stream, "w") as archive:
        archive.writestr("prjinfo.xmd", "<Root><FileVersion>5</FileVersion></Root>")
        archive.writestr("plc1/poulist.xmd", source)
        archive.writestr("plc1/globalvartablelist.xmd", variables)
        archive.writestr("plc1/usertypelist.xmd", "<Types/>")
        archive.writestr("plc1/gloalfolderlist.xmd",
                         "<Folders><ChildPOUs><string>FB_Device</string></ChildPOUs></Folders>")
    return ZipFile(stream, "r")


def do_rename(archive, target="FB_设备"):
    intended = {}
    changes = apply_native(archive, intended, [{
        "kind": "rename_pous", "name": "POUs",
        "xml": f'<RenamePOUs><POU old="FB_Device" new="{target}"/></RenamePOUs>',
    }])
    return intended, changes


class RenamePOUTests(unittest.TestCase):
    def test_renaming_updates_types_caches_metadata_and_folders(self):
        with sample() as archive:
            intended, changes = do_rename(archive)
        self.assertIsNone(changes["plc1/FB_Device"])
        self.assertIn("plc1/FB_设备", changes)
        blocks = ET.fromstring(intended["plc1/poulist.xmd"]).findall("STPOUList/POUInfo")
        self.assertEqual(blocks[0].findtext("Name"), "FB_设备")
        self.assertIn("FUNCTION_BLOCK FB_设备", blocks[0].findtext("STResultCode"))
        self.assertEqual(blocks[0].findtext(".//CompleteName"), "FB_设备.member")
        self.assertTrue(all(not b.findtext("ResultCode") for b in blocks))
        self.assertEqual([b.text for b in blocks[1].iter("VarType")], ["FB_设备[4]", "BMC_AxisType"])
        self.assertEqual(blocks[1].findtext("SourceCode"), "FB_Device_1();\n//调用FB_设备接口")
        variables = ET.fromstring(intended["plc1/globalvartablelist.xmd"])
        instance = variables.find(".//BaseInfo")
        self.assertEqual(instance.findtext("VarName"), "FB_Device_1")
        self.assertEqual(instance.findtext("VarType"), "FB_设备")
        self.assertIsNone(instance.find("VarAnonMapAddr"))
        self.assertEqual(json.loads(instance.findtext("VarValue"))["DataType"], "FB_设备")
        self.assertIn("FB_Device_1 : FB_设备;", variables.findtext(".//TextOfTextEditor"))
        self.assertEqual(ET.fromstring(intended["plc1/gloalfolderlist.xmd"]).findtext(".//string"), "FB_设备")

    def test_rejects_name_collisions_and_ambiguous_source_tokens(self):
        with sample() as archive, self.assertRaisesRegex(ValueError, "冲突"):
            do_rename(archive, "FB_Device_1")
        with sample("FB_Device();") as archive, self.assertRaisesRegex(ValueError, "ST 正文"):
            do_rename(archive)
