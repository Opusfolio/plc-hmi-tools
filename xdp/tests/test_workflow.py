"""Offline workflow tests using synthetic XDP records."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from catalog import Catalog
from workflow import apply_manifest
from xdp_core import load_project


class ProjectRoundtrip(unittest.TestCase):
    def test_target_hash_and_catalog_ignore_non_pou_siblings(self):
        from io import BytesIO
        data = BytesIO()
        with ZipFile(data, 'w') as archive:
            archive.writestr('prjinfo.xmd', '<SeriableXDPProject/>')
            record = ('<POUInfo><Name>B</Name><Language>ST</Language><EncryptInfo><IsEncrypt>false'
                      '</IsEncrypt></EncryptInfo><SourceCode>old</SourceCode></POUInfo>')
            archive.writestr('plc1/poulist.xmd', '<SerialPOU><STPOUList><Version>1</Version>' +
                             record + '</STPOUList></SerialPOU>')
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.xdp'
            source.write_bytes(data.getvalue())
            project = load_project(source)
            nodes = [n for n in Catalog(project).index() if n['block']]
            self.assertEqual([(n['block'], n['path']) for n in nodes],
                             [('plc1/B', './STPOUList[1]/POUInfo[1]')])
            edit = dict(block='plc1/B', source='new', expected_block_sha256='0'*64)
            manifest = source.with_suffix('.json')
            target = source.with_name('target.xdp')
            manifest.write_text(json.dumps(dict(st=[edit])))
            with self.assertRaisesRegex(ValueError, '原正文'):
                apply_manifest(project, manifest, target)
            self.assertFalse(target.exists())
            edit['expected_block_sha256'] = project.get_block('B').source_sha256
            manifest.write_text(json.dumps(dict(st=[edit])))
            apply_manifest(project, manifest, target)
            self.assertEqual(load_project(target).get_block('B').source, 'new')


    def test_native_replace_self_closing_and_remove(self):
        from native_import import replace_nodes
        data=b'<root xmlns:x="test"><a /><b>old</b><c>keep</c></root>'
        root=ET.fromstring(data)
        replacement=ET.Element('a')
        replacement.text='new <&>'
        result=replace_nodes(data,root,{root.find('a'):replacement,root.find('b'):None})
        actual=ET.fromstring(result)
        self.assertEqual(actual.findtext('a'),'new <&>')
        self.assertIsNone(actual.find('b'))
        self.assertIn(b'<c>keep</c>',result)


if __name__ == "__main__":
    unittest.main()
