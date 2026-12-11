import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from xjp_reader import read_project, sanitize_svg, bindings, compare, write_export, image_uri

ROOT = Path(__file__).resolve().parents[2]


class XjpTests(unittest.TestCase):
    def fixture(self, pages, resources=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'fixture.xjp'
        with zipfile.ZipFile(path, 'w') as z:
            for number, page in enumerate(pages):
                z.writestr('PageScreens/' + str(number), json.dumps(page))
            for name, raw in (resources or {}).items():
                z.writestr(name, raw)
        return path

    def test_origin_and_nested_group_and_different_rw_binding(self):
        prop = dict(Position='170, 180', Size='100, 30', CtrlName='DI1', FmtStr='000.00',
                    ReadVar={'VarInfo': {'DevId': 1, 'StaNo': 2, 'RegType': 13, 'Addr': 16}},
                    WriteVar={'VarInfo': {'DevId': 1, 'StaNo': 3, 'RegType': 19, 'Addr': 42}})
        page = dict(WinId=1, WinName='测试', Size={'W': 800, 'H': 480},
                    pageConfig={'cfg': {'CtxLocation': '150, 150'}}, shapes=[{'shapes': [
                        {'$type': 'Hmi.DigitalInputControl', 'Property': prop}]}])
        path = self.fixture([page]); before = path.read_bytes()
        r = read_project(path); o = r['pages'][0]['objects'][0]
        self.assertEqual((o['x'], o['y'], o['width'], o['height']), (20, 30, 100, 30))
        self.assertEqual(o['variants'][0]['text'], '000.00')
        self.assertEqual([(b['role'], b['Addr'], b['StaNo']) for b in o['bindings']],
                         [('ReadVar', 16, 2), ('WriteVar', 42, 3)])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(r['source_sha256'], hashlib.sha256(before).hexdigest())

    def test_no_address_guessed_from_text_or_numeric_register_code(self):
        self.assertEqual(bindings({'Txt': {'DefaultText': ['D100']}}), [])
        result = bindings({'ReadVar': {'VarInfo': {'RegType': 13, 'Addr': 16}}})
        self.assertEqual(result[0]['RegType'], 13)
        self.assertNotIn('address_symbol', result[0])

    def test_svg_drops_active_external_and_colors_only_editable_layer(self):
        raw = b'<svg xmlns="http://www.w3.org/2000/svg" onload="bad()"><script>bad()</script><image href="https://example.com/x"/><rect id="color1" fill="red" style="fill:green;opacity:.5"/><circle id="color1-2" data-name="color1" fill="blue"/><rect id="other" fill="blue"/><path fill="url(https://example.com/x)" d="M0 0"/></svg>'
        result = sanitize_svg(raw, {'FillLayer': {'IsFillUsed': True, 'BeginColor': '252, 244, 133'}})
        self.assertNotIn(b'script', result); self.assertNotIn(b'https:', result); self.assertNotIn(b'onload', result)
        root = ET.fromstring(result)
        by_id = {n.attrib.get('id'): n for n in root}
        self.assertEqual(by_id['color1'].attrib['fill'], '#fcf485')
        self.assertEqual(by_id['color1-2'].attrib['fill'], '#fcf485')
        self.assertEqual(by_id['other'].attrib['fill'], 'blue')
        self.assertIn('opacity:.5', by_id['color1'].attrib['style'])

    def test_resources_and_passwords_not_exposed(self):
        page = dict(WinId=1, Size={'W': 10, 'H': 10}, shapes=[], Password='private-value')
        path = self.fixture([page], {'Resource/OriginalFiles/res.xof': json.dumps({
            'Hash': 'res', 'FileData': {'$value': base64.b64encode(b'not image').decode()}})})
        r = read_project(path)
        self.assertNotIn('private-value', json.dumps(r))
        self.assertEqual(r['sections']['PageScreens/0']['Password'], '[已省略]')
        self.assertEqual(r['assets'], {})

    def test_truncated_wrapper_and_other_extension_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'sample.xjp'; p.write_bytes(b'AESENCopaque')
            with self.assertRaisesRegex(ValueError, '截断'): read_project(p)
            q = Path(folder) / 'sample.txp'; q.write_bytes(b'AESENCopaque')
            with self.assertRaises(ValueError): read_project(q)

    def test_corrupt_wrapper_cannot_start_an_empty_viewer(self):
        from web_preview import create_server
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'protected.xjp'
            path.write_bytes(b'AESENCopaque')
            with self.assertRaisesRegex(ValueError, 'AESENC'):
                create_server(path)

    def test_normal_save_wrapper_has_same_content_and_starts_viewer(self):
        from test_envelope import make_wrapped
        from web_preview import create_server
        page = dict(WinId=1, WinName='正常保存', Size={'W': 800, 'H': 480}, shapes=[{
            '$type': 'Hmi.DigitalControl', 'Property': {'FmtStr': '000.00'}}])
        plain = self.fixture([page])
        expected = read_project(plain)
        wrapped = self.fixture([])
        payload = make_wrapped(plain.read_bytes())
        wrapped.write_bytes(payload)
        actual = read_project(wrapped)
        self.assertFalse(actual['skipped'])
        self.assertEqual(actual['pages'], expected['pages'])
        self.assertEqual(actual['sections'], expected['sections'])
        self.assertEqual(actual['storage'], {'kind': 'AESENC', 'version': 1})
        self.assertEqual(actual['source_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(actual['pages'][0]['objects'][0]['variants'][0]['text'], '000.00')
        server = create_server(wrapped)
        server.server_close()
        self.assertEqual(wrapped.read_bytes(), payload)

    def test_wrapped_zip_crc_failure_is_rejected(self):
        from test_envelope import make_wrapped
        import struct
        plain = self.fixture([dict(WinId=1, WinName='CRC 检查')])
        damaged = bytearray(plain.read_bytes())
        name_len, extra_len = struct.unpack_from('<HH', damaged, 26)
        damaged[30 + name_len + extra_len] ^= 1
        plain.write_bytes(make_wrapped(bytes(damaged)))
        with self.assertRaises(zipfile.BadZipFile): read_project(plain)

    def test_canvas_is_read_only_and_has_no_editor(self):
        import http.client
        import threading
        from web_preview import create_server
        path = self.fixture([dict(WinId=1, Size={'W': 800, 'H': 480}, shapes=[])])
        server = create_server(path)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            try:
                connection.request('GET', '/')
                response = connection.getresponse()
                body = response.read().decode('utf-8')
                self.assertEqual(response.status, 200)
                self.assertNotIn('edit-pane', body)
                self.assertNotIn('/save-copy', body)
                connection.request('POST', '/save-copy', body='{}', headers={'Content-Type':'application/json'})
                response = connection.getresponse(); response.read()
                self.assertEqual(response.status, 405)
            finally: connection.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_duplicate_zip_members_rejected(self):
        path = self.fixture([])
        with zipfile.ZipFile(path, 'a') as z:
            z.writestr('PageScreens/1', '{}')
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                z.writestr('PageScreens/1', '{}')
        with self.assertRaisesRegex(ValueError, '重复'): read_project(path)

    def test_exports_refuse_source_and_existing_files(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / 'source.xjp'; original.write_bytes(b'original')
            with self.assertRaises(ValueError): write_export(original, 'changed')
            self.assertEqual(original.read_bytes(), b'original')
            output = Path(folder) / 'report.json'; write_export(output, '{}')
            with self.assertRaises(FileExistsError): write_export(output, 'replacement')
            self.assertEqual(output.read_text(encoding='utf8'), '{}\n')

    def test_compare_uses_snapshot_content_only(self):
        self.assertIn('无变化', compare({'sections': {'x': {'a': 1}}, 'source_sha256': 'old'},
                                     {'sections': {'x': {'a': 1}}, 'source_sha256': 'new'}))
        difference = compare({'sections': {'x': {'a': 1}}}, {'sections': {'x': {'a': 2}}})
        self.assertIn('原版本/x', difference); self.assertIn('+  "a": 2', difference)

    def test_component_class_change_alone_is_reported(self):
        prop = {'Position': '150, 150', 'Size': '80, 30', 'CtrlName': 'B0'}
        page = {'WinId': 1, 'Size': {'W': 800, 'H': 480}, 'shapes': [
            {'$type': 'Hmi.Units.Component.PilotLampBtn.PilotLampBtnControl', 'Property': prop}]}
        before = read_project(self.fixture([page]))
        page['shapes'][0]['$type'] = 'Hmi.Units.Component.PilotLamp.PilotLampControl'
        after = read_project(self.fixture([page]))
        self.assertEqual(before['sections']['PageScreens/0']['shapes'][0]['Property'],
                         after['sections']['PageScreens/0']['shapes'][0]['Property'])
        delta = compare(before, after)
        self.assertIn('PilotLampBtnControl', delta)
        self.assertIn('PilotLampControl', delta)
        self.assertIn('"$type"', delta)

    def test_binding_keeps_exact_device_context(self):
        prop = {'ReadVar': {'VarInfo': {'DevId': 1, 'DBId': 2, 'RegType': 13, 'Addr': 10}}}
        devices = [{'ID': 1, 'DbID': 2, 'ProtocolId': 'Xinje_XD'}, {'ID': 2, 'DbID': 3, 'ProtocolId': 'Other'}]
        self.assertEqual(bindings(prop, devices)[0]['device']['ProtocolId'], 'Xinje_XD')
        self.assertNotIn('device', bindings(prop, [dict(ID=1, DbID=3)])[0])

    def test_oversized_scene_and_png_rejected(self):
        import struct
        p = self.fixture([dict(WinId=1, Size=dict(W=100000, H=480), shapes=[])])
        with self.assertRaisesRegex(ValueError, '尺寸'): read_project(p)
        self.assertIsNone(image_uri(b'\x89PNG\r\n\x1a\n' + b'\0'*8 + struct.pack('>II', 100000, 480)))



if __name__ == '__main__': unittest.main()
