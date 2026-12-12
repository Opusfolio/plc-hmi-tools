"""Independent, read-only Xinje XJP snapshot reader. No vendor code is loaded."""
import base64
from collections import Counter
import difflib
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from xjp_envelope import inspect_header, unwrap_xjp
from text_style import ALIGNMENTS

SECRET = re.compile(r'password|passwd|pwd|secret|token|口令|密码', re.I)
VOLATILE = {'CTime', 'LastTime', 'CompileTime', 'ModifyTime', 'RefCount'}
MAX_ARCHIVE = 256 * 1024 * 1024


def clean(value):
    if isinstance(value, dict):
        # $type is inert JSON metadata here. Retain it so changing a component
        # class with otherwise identical properties remains visible in diffs.
        # No JSON.NET, reflection, constructor lookup or vendor code is used.
        return {k: '[已省略]' if SECRET.search(k) else clean(v)
                for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str) and value[:1] in ('{', '['):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (dict, list)):
                return clean(parsed)
        except (ValueError, RecursionError):
            pass
    return value


def color(value, default='#000000'):
    if isinstance(value, int):
        # XJP colors use COLORREF byte order, including the text Css.Colors fields.
        return '#%02x%02x%02x' % (value & 255, (value >> 8) & 255, (value >> 16) & 255)
    if isinstance(value, str):
        if re.fullmatch(r'\d+\s*,\s*\d+\s*,\s*\d+', value):
            channels = [int(c) for c in value.split(',')]
            if all(c <= 255 for c in channels):
                return '#%02x%02x%02x' % tuple(channels)
        if re.fullmatch(r'#[0-9a-fA-F]{3,8}|[A-Za-z]{1,30}', value):
            return value
    return default


def pair(value, fallback=(0, 0)):
    try:
        fields = [float(n.strip()) for n in value.split(',')]
        return fields[:2] if len(fields) >= 2 else list(fallback)
    except (ValueError, AttributeError):
        return list(fallback)


def sanitize_svg(raw, config=None):
    """Allow drawing-only SVG with internal fragment paint references; drop executable/external content."""
    if len(raw) > 8 * 1024 * 1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    tags = {'svg', 'g', 'defs', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon',
            'path', 'linearGradient', 'radialGradient', 'stop', 'clipPath', 'mask', 'title', 'desc'}
    attrs = {'id', 'data-name', 'viewBox', 'width', 'height', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy',
             'r', 'rx', 'ry', 'd', 'points', 'fill', 'fill-rule', 'fill-opacity', 'stroke',
             'stroke-width', 'stroke-opacity', 'stroke-linecap', 'stroke-linejoin', 'stroke-dasharray',
             'opacity', 'transform', 'gradientTransform', 'gradientUnits', 'offset', 'stop-color',
             'stop-opacity', 'clip-path', 'mask', 'preserveAspectRatio', 'spreadMethod'}
    def local(name): return name.rsplit('}', 1)[-1]
    if local(root.tag) != 'svg':
        return None
    for parent in list(root.iter()):
        for child in list(parent):
            if local(child.tag) not in tags:
                parent.remove(child)
        for name, value in list(parent.attrib.items()):
            if name == 'style':
                declarations = []
                for declaration in value.split(';'):
                    if ':' not in declaration: continue
                    key, val = [part.strip() for part in declaration.split(':', 1)]
                    if key in attrs and ('url(' not in val.lower() or re.fullmatch(r'url\(#[^)]+\)', val)):
                        declarations.append(key + ':' + val)
                if declarations: parent.set('style', ';'.join(declarations))
                else: del parent.attrib[name]
                continue
            if local(name) not in attrs or ('url(' in value.lower() and not re.fullmatch(r'url\(#[^)]+\)', value)):
                del parent.attrib[name]
    config = config or {}
    # Native library SVGs mark editable layers color1/color2. Preserve all other artwork.
    for key, layer_id in [('FillLayer', 'color1'), ('GridLayer', 'color2')]:
        layer = config.get(key) or {}
        if layer.get('IsFillUsed') and layer.get('FillStyle', 0) == 0:
            for node in root.iter():
                if node.attrib.get('id') == layer_id or node.attrib.get('data-name') == layer_id:
                    node.set('fill', color(layer.get('BeginColor'), 'White'))
                    if 'style' in node.attrib:
                        node.set('style', ';'.join(d for d in node.attrib['style'].split(';') if not d.startswith('fill:')))
    root.set('preserveAspectRatio', 'none')
    return ET.tostring(root, encoding='utf-8')


def image_uri(raw, config=None):
    if len(raw) > 16 * 1024 * 1024:
        return None
    mime = None
    stripped = raw.lstrip()
    if stripped.startswith(b'<svg') or stripped.startswith(b'<?xml'):
        raw = sanitize_svg(raw, config)
        mime = 'image/svg+xml'
    elif raw.startswith(b'\x89PNG\r\n\x1a\n'):
        if len(raw) < 24: return None
        w, h = struct.unpack_from('>II', raw, 16)
        if not (0 < w <= 16384 and 0 < h <= 16384 and w*h <= 16000000): return None
        mime = 'image/png'
    elif raw.startswith(b'\xff\xd8\xff'): mime = 'image/jpeg'
    elif raw.startswith((b'GIF87a', b'GIF89a')): mime = 'image/gif'
    elif raw.startswith(b'BM'): mime = 'image/bmp'
    if not raw or not mime:
        return None
    return 'data:' + mime + ';base64,' + base64.b64encode(raw).decode('ascii')


def bindings(prop, devices=None):
    output = []
    def walk(value, path):
        if isinstance(value, dict):
            info = value.get('VarInfo')
            if isinstance(info, dict) and 'Addr' in info and 'RegType' in info:
                record = dict(role=path, **{k: clean(info.get(k)) for k in
                    ('DevId', 'DBId', 'StaNo', 'RegType', 'Addr', 'Addr2', 'DataType', 'DataFmt',
                     'Count', 'UsedLabelName', 'UsedLabelType', 'OffsetVarID', 'OffsetDataVar')})
                candidates = [d for d in (devices or []) if d.get('ID') == info.get('DevId')
                              and (info.get('DBId') is None or d.get('DbID') == info.get('DBId'))]
                if len(candidates) == 1: record['device'] = candidates[0]
                record['VarID'] = clean(value.get('VarID'))
                output.append(record)
            for key, child in value.items():
                if key != 'VarInfo': walk(child, path + '/' + key if path else key)
        elif isinstance(value, list):
            for i, child in enumerate(value): walk(child, path + '/' + str(i))
    walk(prop, '')
    return output


def values(value):
    if isinstance(value, list): return value
    if isinstance(value, dict): return value.get('$values', [])
    return []


def read_project(path):
    path = Path(path)
    if path.suffix.lower() != '.xjp':
        raise ValueError('此工具只读取信捷 .xjp 文件')
    if path.stat().st_size > MAX_ARCHIVE:
        raise ValueError('XJP 文件超过 256MB，停止读取')
    source = path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    envelope = inspect_header(source) if source.startswith(b'AESENC') else None
    package = unwrap_xjp(source)
    if not zipfile.is_zipfile(BytesIO(package)):
        raise ValueError('未识别的 XJP ZIP 文件头；不尝试读取其他格式')
    sections, raw_pages, originals, assets = {}, [], {}, {}
    warnings = []
    with zipfile.ZipFile(BytesIO(package)) as archive:
        entries = archive.infolist()
        if len(entries) > 100000 or sum(n.file_size for n in entries) > MAX_ARCHIVE:
            raise ValueError('XJP 解包内容超过 256MB 或分区数量过多')
        if len({n.filename for n in entries}) != len(entries):
            raise ValueError('XJP 包含重复分区名，停止读取')
        for member in entries:
            name = member.filename
            if member.is_dir(): continue
            raw = archive.read(member)
            # Read even ignored lock records so every non-directory CRC is checked.
            if name.lower().endswith('.lock'): continue
            try: value = json.loads(raw.decode('utf-8-sig'))
            except (UnicodeError, ValueError):
                sections['资源/' + name] = dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                continue
            if name.startswith('Resource/OriginalFiles/') and isinstance(value, dict):
                data = value.get('FileData')
                encoded = data.get('$value') if isinstance(data, dict) else data
                if isinstance(encoded, str):
                    try:
                        decoded = base64.b64decode(encoded, validate=True)
                        originals[value.get('Hash', Path(name).stem)] = decoded
                        sections['资源/' + name] = dict(bytes=len(decoded), sha256=hashlib.sha256(decoded).hexdigest())
                    except ValueError:
                        warnings.append('一项资源的 Base64 内容无效：' + name)
                continue
            if name.startswith('PageScreens/') and isinstance(value, dict):
                raw_pages.append(value)
            sections[name] = clean(value)
    context = sections.get('ContextGroup/Context') or {}
    device_context_key = 'ProjectDevice' if 'ProjectDevice' in context else 'projectDevice'
    source_devices = (context.get(device_context_key) or {}).get('Devs') or {}
    source_entries = source_devices.items() if isinstance(source_devices, dict) else enumerate(source_devices)
    devices = [dict({k: d.get(k) for k in ('ID', 'DbID', 'DevName', 'DevType', 'ProtocolId')},
                    source='ContextGroup/Context/' + device_context_key + '/Devs/' + str(key))
               for key, d in source_entries if isinstance(d, dict) and 'ID' in d]
    def resource(ref):
        if not isinstance(ref, dict): return None
        item = ref.get('Item')
        if not isinstance(item, dict): return None
        if str(item.get('$type', '')).split(',')[0].endswith('.CustomDrawingResourceItem'):
            w, h = item.get('Width'), item.get('Height')
            if not all(isinstance(n, (int, float)) and 0 < n <= 8192 for n in (w, h)): return None
            fill, border = item.get('FillConfiguration') or {}, item.get('Border') or {}
            weight = border.get('Size', 0) if border.get('IsBorder') else 0
            if not isinstance(weight, (int, float)) or not 0 <= weight <= 128: return None
            root = ET.Element('svg', {'xmlns':'http://www.w3.org/2000/svg', 'viewBox':f'0 0 {w} {h}', 'width':str(w), 'height':str(h)})
            ET.SubElement(root, 'rect', {'x':str(weight/2), 'y':str(weight/2), 'width':str(max(0,w-weight)), 'height':str(max(0,h-weight)),
                'fill':color(fill.get('FillColor')) if fill.get('IsFillEnabled') else 'none',
                'stroke':color(border.get('Colors')) if weight else 'none', 'stroke-width':str(weight)})
            raw = ET.tostring(root, encoding='utf8')
            key = hashlib.sha256(raw).hexdigest()
            if key not in assets: assets[key] = image_uri(raw)
            return key
        raw = originals.get(item.get('FileHash'))
        if not raw: return None
        config = item.get('ImageConfig') or {}
        key = hashlib.sha256(raw + json.dumps(config, sort_keys=True).encode()).hexdigest()
        if key not in assets:
            uri = image_uri(raw, config)
            if uri: assets[key] = uri
        return key if key in assets else None
    pages = []
    types = Counter()
    def shape_records(shapes, origin, group=''):
        result = []
        for index, shape in enumerate(shapes):
            if not isinstance(shape, dict): continue
            if isinstance(shape.get('shapes'), list):
                result.extend(shape_records(shape['shapes'], origin, group + str(index) + '/'))
                continue
            prop = shape.get('Property') or {}
            typ = str(shape.get('$type', '')).split(',', 1)[0].rsplit('.', 1)[-1]
            types[typ] += 1
            x, y = pair(prop.get('Position'), (prop.get('X', 0), prop.get('Y', 0)))
            w, h = pair(prop.get('Size'), (prop.get('Width', 0), prop.get('Height', 0)))
            if not all(abs(n) <= 100000 for n in (x, y, w, h)): continue
            refs = prop.get('StatusKeys') or prop.get('Keys') or prop.get('ResIdRefs')
            refs = values(refs) if refs else [prop.get('Key') or prop.get('ResIdRef') or {}]
            txt = prop.get('Txt') or prop.get('Res') or {}
            texts = values(txt.get('DefaultText')) or values(txt.get('ManualTxts'))
            csses = values(prop.get('Csses')) or [prop.get('Css') or prop.get('TextStyle') or
                        prop.get('DateFontStyle') or prop.get('ClockFontStyle') or {}]
            if typ == 'MultiPilotLampControl' and isinstance(prop.get('StateConds'), list) and prop['StateConds']:
                states = prop['StateConds'] + ([prop['ErrState']] if isinstance(prop.get('ErrState'), dict) else [])
                refs = [s.get('Key') or {} for s in states]
                csses = [s.get('Css') or {} for s in states]
            count = max(len(refs), len(texts), len(csses), 1)
            variants = []
            for i in range(count):
                css = csses[min(i, len(csses)-1)]
                if isinstance(css, list): css = css[0] if css else {}
                if not isinstance(css, dict): css = {}
                font = css.get('Fonts') or {}
                text = texts[min(i, len(texts)-1)] if texts and txt.get('IsTextVisble', True) else ''
                if not text and ('DigitalInput' in typ or 'DigitalDisplay' in typ or typ == 'DigitalControl'):
                    text = prop.get('FmtStr', '0')
                variants.append(dict(text=text, font=font.get('Name', 'Microsoft YaHei'),
                                     font_size=font.get('Size', 12), color=color(css.get('Colors', 0)),
                                     alpha=css.get('Alpha', 255), align=css.get('Align', 0),
                                     row_gap=css.get('RowGap', 0),
                                     image=resource(refs[min(i, len(refs)-1)]) if refs else None))
            kind = 'widget'
            if typ in ('GRectangleControl', 'GEllipseControl'): kind = 'ellipse' if 'Ellipse' in typ else 'rectangle'
            elif typ == 'GLineControl': kind = 'line'
            elif typ == 'StaticStringControl': kind = 'text'
            elif typ in ('FunctionDomainControl', 'TimerControl'): kind = 'logic'
            points = [dict(x=q.get('X', 0)-origin[0], y=q.get('Y', 0)-origin[1]) for q in values(prop.get('PtSE')) if isinstance(q, dict)]
            fill, line = prop.get('Fill') or {}, prop.get('Line') or {}
            result.append(dict(id=group + str(index), type=typ, name=prop.get('CtrlName', ''),
                               kind=kind, x=x-origin[0], y=y-origin[1], width=w, height=h,
                               order=shape.get('Order', index), variants=variants, hidden=shape.get('IsHide', False),
                               rotation=prop.get('RotateAngle', 0), mirror=prop.get('MirrorState', 0),
                               points=points, radius=prop.get('CirDiameter', 0)/2,
                               fill=color(fill.get('BackColor')) if fill.get('UseFillin') else None,
                               outline=color(line.get('Color')) if prop.get('UseLine', kind == 'line') else None,
                               line_width=line.get('Weight', 1), line_style=line.get('Type', 0),
                               conditional=bool((prop.get('Perm') or {}).get('IsShowVerity')),
                               bindings=bindings(prop, devices), properties=clean(prop)))
        return result
    for raw in raw_pages:
        cfg = (raw.get('pageConfig') or {}).get('cfg') or {}
        origin = pair(cfg.get('CtxLocation'))
        size = raw.get('Size') or {}
        width, height = size.get('W', cfg.get('CtxWidth', 800)), size.get('H', cfg.get('CtxHeight', 480))
        if not (isinstance(width, int) and isinstance(height, int) and
                0 < width <= 8192 and 0 < height <= 8192 and width * height <= 16000000):
            raise ValueError('XJP 画面尺寸无效或超出 1600 万像素限制')
        objects = shape_records(values(raw.get('shapes')), origin)
        pages.append(dict(number=raw.get('WinId'), name=raw.get('WinName', ''),
                          size=[width, height],
                          background=color(cfg.get('CtxBgColor', raw.get('WinColor', 16777215)), 'White'),
                          origin=origin, templates=clean(raw.get('Tempelement') or {}),
                          editor_grid=dict(enabled=bool(cfg.get('HasGrid')), x=cfg.get('IV', 8),
                                           y=cfg.get('IH', 8), color=color(cfg.get('PointColor', 0))),
                          top_pages=raw.get('UsedTopWinIds') or [], bottom_pages=raw.get('UsedBtmWinIds') or [],
                          objects=objects))
    pages.sort(key=lambda p: p['number'] if isinstance(p['number'], int) else 999999)
    return dict(format='信捷 XJP / ' + ('AESENC 普通保存封装+ZIP+JSON' if envelope else 'ZIP+JSON'),
                skipped=False, file=path.name, source_sha256=digest,
                storage={'kind': 'AESENC' if envelope else 'ZIP',
                         'version': envelope.version if envelope else None},
                pages=pages, assets=assets, sections=sections, devices=devices, warnings=warnings,
                text_alignments=ALIGNMENTS,
                summary={'画面': len(pages), '元件': sum(len(p['objects']) for p in pages),
                         '地址绑定': sum(len(o['bindings']) for p in pages for o in p['objects']),
                         '可预览资源': len(assets), '元件类型': dict(types)},
                coverage='独立本地查看：画面、嵌套元件、读写及条件绑定原始字段、数值参数、SVG/位图资源。状态可切换，零值格式用于排版；不连接PLC，不执行脚本，不计算运行条件。')


def compare(before, after):
    if before.get('skipped') or after.get('skipped'):
        return '存在未读取的工程版本，无法比较内容。'
    output = []
    for key in sorted(before['sections'].keys() | after['sections'].keys()):
        old, new = before['sections'].get(key), after['sections'].get(key)
        if old == new: continue
        old_lines = [] if key not in before['sections'] else json.dumps(old, ensure_ascii=False, sort_keys=True, indent=2).splitlines(True)
        new_lines = [] if key not in after['sections'] else json.dumps(new, ensure_ascii=False, sort_keys=True, indent=2).splitlines(True)
        output.extend(difflib.unified_diff(old_lines, new_lines, fromfile='原版本/' + key, tofile='新版本/' + key, n=2))
        output.append('\n')
    return ''.join(output) or '已识别内容无变化；未覆盖的数据不能据此认定相同。'


def write_export(path, text):
    path = Path(path)
    if path.suffix.lower() in ('.xjp', '.hmi', '.txp'):
        raise ValueError('查看结果只能导出为文本，不写入 HMI 工程后缀')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as output:
        output.write(text + '\n')
