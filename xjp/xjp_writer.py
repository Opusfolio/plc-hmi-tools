"""Whitelist-only XJP editing into a new, exclusively created copy.

The complete original archive is the input. Only selected JSON scalar spans
are replaced; unknown JSON bytes and every other member payload are preserved.
No cleaned viewer report is ever used to reconstruct a project.
"""
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import zipfile
import zlib
from collections import defaultdict
from functools import lru_cache
from xjp_envelope import MAGIC, MAX_SOURCE, inspect_header, unwrap_xjp, wrap_xjp
from text_style import ALIGNMENTS

MAX_UNPACKED = 256 * 1024 * 1024
FMT = re.compile(r'0{1,16}(?:\.0{1,8})?\Z')
FILE_SUFFIX = re.compile(r'[a-zA-Z0-9]{1,32}\Z')
TEXT_TYPES = {'StaticStringControl', 'FunctionKeyControl', 'PilotLampBtnControl',
              'PilotLampControl', 'MultiPilotLampControl', 'KeyBtnControl'}
# Source dimensions follow another window/its content or the fixed editor icon
# (TouchWin Pro manual 4-1-13, 4-1-14, 4-3-7, 4-3-8 and 4-9-1).
FIXED_SIZE_TYPES = {'PopWinCtlControl', 'ScreenCallControl', 'BuzzerControl',
                    'BackLightControl', 'TimerControl'}
POINT_GRAPHICS = {
    'GArcControl': 'Hmi.Units.Component.GraphicArc.GArc',
    'GPolylineControl': 'Hmi.Units.Component.GraphicPolyline.GPolyline',
}


class WriterError(ValueError):
    pass


def _sha(data): return hashlib.sha256(data).hexdigest()


def _pair(value):
    if not isinstance(value, str): return None
    fields = value.split(',')
    if len(fields) != 2: return None
    try: result = [float(n.strip()) for n in fields]
    except ValueError: return None
    return result if all(math.isfinite(n) and abs(n) <= 100000 for n in result) else None


def _number(value, minimum, maximum):
    return type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum


def _display_number(value): return int(value) if float(value).is_integer() else value


def _destination(out):
    target = Path(out).absolute()
    for component in target.parts:
        if component in (target.anchor, '.', '..'): continue
        if component.endswith((' ', '.')) or any(ord(c) < 32 for c in component):
            raise WriterError('副本路径不能含控制字符或以空格、点结尾的名称')
        if ':' in component or any(c in component for c in '<>"|?*'):
            raise WriterError('副本路径不能包含 ADS 冒号或 Windows 非法字符')
        base = component.split('.', 1)[0].strip().upper()
        if base in {'CON', 'PRN', 'AUX', 'NUL', 'CLOCK$', 'CONIN$', 'CONOUT$'} or re.fullmatch(r'(?:COM|LPT)[1-9]', base):
            raise WriterError('副本路径不能使用 Windows 保留设备名称')
    if target.suffix.lower() != '.xjp': raise WriterError('副本必须使用 .xjp 后缀')
    return target


def _pointer(path):
    return '/' + '/'.join(str(p).replace('~', '~0').replace('/', '~1') for p in path)


class JsonDocument:
    """Record exact scalar/token spans without normalizing untouched source JSON."""
    def __init__(self, raw):
        self.bom = raw.startswith(b'\xef\xbb\xbf')
        try: self.text = raw.decode('utf-8-sig')
        except UnicodeError: raise WriterError('待编辑画面不是 UTF-8 JSON') from None
        self.spans = {}
        self.decoder = json.JSONDecoder()
        self.pos = 0
        self.value = self._value((), 0)
        self._space()
        if self.pos != len(self.text): raise WriterError('画面 JSON 尾部有未知内容')

    def _space(self):
        while self.pos < len(self.text) and self.text[self.pos] in ' \r\n\t': self.pos += 1

    def _value(self, path, depth):
        if depth > 120: raise WriterError('画面 JSON 嵌套过深')
        self._space(); start = self.pos
        if start >= len(self.text): raise WriterError('画面 JSON 已截断')
        ch = self.text[start]
        if ch == '{':
            self.pos += 1; value = {}; self._space()
            if self.pos < len(self.text) and self.text[self.pos] == '}': self.pos += 1
            else:
                while True:
                    self._space()
                    try: key, self.pos = self.decoder.raw_decode(self.text, self.pos)
                    except ValueError: raise WriterError('画面 JSON 对象键无效') from None
                    if not isinstance(key, str) or key in value: raise WriterError('画面 JSON 对象键无效或重复')
                    self._space()
                    if self.pos >= len(self.text) or self.text[self.pos] != ':': raise WriterError('画面 JSON 缺少冒号')
                    self.pos += 1; value[key] = self._value(path + (key,), depth+1); self._space()
                    if self.pos >= len(self.text): raise WriterError('画面 JSON 已截断')
                    marker = self.text[self.pos]; self.pos += 1
                    if marker == '}': break
                    if marker != ',': raise WriterError('画面 JSON 对象分隔无效')
        elif ch == '[':
            self.pos += 1; value = []; self._space()
            if self.pos < len(self.text) and self.text[self.pos] == ']': self.pos += 1
            else:
                while True:
                    value.append(self._value(path + (len(value),), depth+1)); self._space()
                    if self.pos >= len(self.text): raise WriterError('画面 JSON 已截断')
                    marker = self.text[self.pos]; self.pos += 1
                    if marker == ']': break
                    if marker != ',': raise WriterError('画面 JSON 数组分隔无效')
        else:
            try: value, self.pos = self.decoder.raw_decode(self.text, self.pos)
            except ValueError: raise WriterError('画面 JSON 值无效') from None
            if isinstance(value, (dict, list)) or isinstance(value, float) and not math.isfinite(value):
                raise WriterError('画面 JSON 值无效')
        self.spans[path] = (start, self.pos)
        return value

    def replace(self, edits):
        replacements = []
        for path, value in edits.items():
            if path not in self.spans: raise WriterError('白名单字段不在原画面 JSON 中')
            start, end = self.spans[path]
            replacements.append((start, end, json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))))
        chunks = []
        previous = 0
        for start, end, value in sorted(replacements):
            if start < previous: raise WriterError('编辑字段存在重叠')
            chunks.extend((self.text[previous:start], value))
            previous = end
        chunks.append(self.text[previous:])
        return (b'\xef\xbb\xbf' if self.bom else b'') + ''.join(chunks).encode('utf-8')


def _archive(source):
    raw_zip = unwrap_xjp(source)
    try:
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
            entries = archive.infolist()
            if len(entries) > 100000 or sum(n.file_size for n in entries) > MAX_UNPACKED:
                raise WriterError('工程 ZIP 内容超过编辑大小限制')
            if len({n.filename for n in entries}) != len(entries): raise WriterError('工程 ZIP 存在重复成员名')
            payloads = {n.filename: archive.read(n) for n in entries}
            comment = archive.comment
        return entries, payloads, comment
    except WriterError: raise
    except (zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError, OSError, zlib.error):
        raise WriterError('工程 ZIP 成员读取或 CRC 校验失败；不能编辑此快照') from None


def _read_source(source):
    path = Path(source).resolve()
    if path.suffix.lower() != '.xjp': raise WriterError('编辑后端只接受 .xjp 工程')
    if not path.is_file() or path.stat().st_size > MAX_SOURCE: raise WriterError('源工程不存在或超过 256MB')
    return path, path.read_bytes()


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise WriterError('画面 JSON 对象键重复')
    return result


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise WriterError('画面 JSON 数字无效')
    return number


def _check_depth(page):
    pending = [(page, 0)]
    while pending:
        node, depth = pending.pop()
        if type(node) not in (dict, list):
            continue
        if depth >= 120 and node:
            raise WriterError('画面 JSON 嵌套过深')
        children = node.values() if isinstance(node, dict) else node
        pending.extend((child, depth + 1) for child in children if type(child) in (dict, list))


def _page_index(payloads, page_filter):
    """Validate identities across all members, without building a span for every token."""
    numbers, canonical, screens, selected = set(), set(), {}, {}
    for member, raw in payloads.items():
        if not member.startswith('PageScreens/') or member.endswith('/'):
            continue
        try:
            page = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique_keys,
                              parse_float=_finite_float, parse_constant=_finite_float)
        except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
            raise WriterError(f'{member} 不是有效的 UTF-8 画面 JSON') from error
        _check_depth(page)
        if not isinstance(page, dict) or type(page.get('WinId')) is not int:
            continue
        number = page['WinId']
        if number in numbers:
            raise WriterError('画面编号重复，不能唯一定位编辑目标')
        numbers.add(number)
        if member == f'PageScreens/{number}':
            canonical.add(number)
            if 0 < number < 20000 and not page.get('UsedAsKeypad'):
                screens[number] = page.get('WinName', '')
        if (page_filter is None or number == page_filter or
                isinstance(page_filter, set) and number in page_filter):
            selected[member] = page
    return canonical, screens, selected


def _direct_read(prop, number):
    """A display-only direct word binding. Reuse only exactly compatible on-page addresses."""
    if (prop.get('$type') != 'Hmi.Units.Component.Digital.DigitalUnit, Hmi.Units.Component'
            or type(prop.get('WinNo')) is not int or prop['WinNo'] != number
            or not isinstance(prop.get('CtrlName'), str) or not prop['CtrlName']
            or prop.get('AllowInput') is not False
            or prop.get('IsRwDiff') is not False):
        return None
    read, write = prop.get('ReadVar'), prop.get('WriteVar')
    if not isinstance(read, dict) or not isinstance(write, dict) or write.get('VarInfo') is not None:
        return None
    info, var_id, write_id = read.get('VarInfo'), read.get('VarID'), write.get('VarID')
    if (not isinstance(info, dict) or not isinstance(var_id, dict) or var_id.get('IsNull') is not False
            or type(var_id.get('VID')) is not int or var_id['VID'] < 0
            or not isinstance(write_id, dict) or write_id.get('IsNull') is not True):
        return None
    offset = info.get('OffsetVarID')
    if (not isinstance(offset, dict) or offset.get('IsNull') is not True
            or info.get('OffsetDataVar') is not None or info.get('OffSetLevel') != -1
            or info.get('OffsetLevel', -1) != -1 or info.get('Addr2') != -1
            or info.get('UsedLabelName') or info.get('UsedLabelType') != 0
            or info.get('HasLabelReplaced') or info.get('LabelType') != 0
            or info.get('RawAddr') != 0 or info.get('IsBool') is not False
            or info.get('CtrlName') != prop.get('CtrlName') or read.get('UsedCtrlName')
            or read.get('UsedWindowNumber') != -1):
        return None
    keys = ('DevId', 'DBId', 'StaNo', 'RegType', 'Addr', 'Count', 'DataType', 'DataFmt')
    if not all(type(info.get(k)) is int and info[k] >= 0 for k in keys) or info['Count'] == 0:
        return None
    # Keep VID, index, device, data layout, offsets and unknown metadata identical.
    compatibility = {k: v for k, v in info.items() if k not in ('CtrlName', 'Addr')}
    return json.dumps(dict(read, VarInfo=compatibility), sort_keys=True), info['Addr']


def _collect(payloads, controls=None, page_filter=None):
    from xjp_reader import color as color_ref
    specs = {}
    if controls is not None:
        from control_text import caption_records, library_index
        from xjp_reader import bindings
        library = library_index(payloads)
    page_numbers, screens, pages = _page_index(payloads, page_filter)
    screen_choices = [dict(value=n, label=name) for n, name in sorted(screens.items())]
    for member, page in pages.items():
        number = page['WinId']
        addresses = defaultdict(set)
        direct_fields = []
        origin = _pair(((page.get('pageConfig') or {}).get('cfg') or {}).get('CtxLocation')) or [0, 0]
        def visit(shapes, path=('shapes',), group=''):
            if not isinstance(shapes, list): return
            for index, shape in enumerate(shapes):
                if not isinstance(shape, dict): continue
                obj_id = group + str(index); shape_path = path + (index,)
                if isinstance(shape.get('shapes'), list):
                    visit(shape['shapes'], shape_path + ('shapes',), obj_id + '/')
                    continue
                prop = shape.get('Property')
                if not isinstance(prop, dict): continue
                prefix = shape_path + ('Property',)
                native_type = str(shape.get('$type', '')).split(',', 1)[0]
                typ = native_type.rsplit('.', 1)[-1]
                def add(field, value, label, kind, targets, **extra):
                    key = (number, obj_id, field)
                    record = dict(page=number, page_name=page.get('WinName', ''), object_id=obj_id,
                                  name=prop.get('CtrlName', ''), type=typ, field=field, value=value,
                                  label=label, kind=kind, member=member,
                                  json_paths=[_pointer(p) for p in targets], **extra)
                    specs[key] = dict(record=record, targets=targets, prop=prop, prefix=prefix, origin=origin)
                if number in screens and native_type == 'Hmi.Units.Component.Digital.DigitalControl':
                    binding = _direct_read(prop, number)
                    if binding is not None:
                        signature, address = binding
                        addresses[signature].add(address)
                        add('read_address', address, '同画面同类型数值显示读取地址', 'enum',
                            [prefix+('ReadVar','VarInfo','Addr')], requires_expected=True)
                        direct_fields.append((signature, (number, obj_id, 'read_address')))
                if typ == 'FunctionKeyControl' and 0 < number < 20000:
                    native_key = (native_type == 'Hmi.Units.Component.FunctionKey.FunctionKeyControl'
                                  and prop.get('$type') == 'Hmi.Units.Component.FunctionKey.FunctionKeyUnit, Hmi.Units.Component'
                                  and type(prop.get('WinNo')) is int and prop['WinNo'] == number
                                  and number in screens)
                    for event in ('PressStates', 'ReleaseStates'):
                        for i, action in enumerate(prop.get(event) or []):
                            if not isinstance(action, dict):
                                continue
                            if (native_key and action.get('$type') == 'Hmi.Units.Component.FunctionKey.SetCoilKeyFunc'
                                    and action.get('Name') == 'SetCoil' and type(action.get('Func')) is int
                                    and action['Func'] == 0 and type(action.get('PromptNoPerm')) is bool):
                                add(f'permission_prompt:{event}:{i}', action['PromptNoPerm'],
                                    '设置线圈动作的无权限提示', 'boolean',
                                    [prefix+(event,i,'PromptNoPerm')], requires_expected=True)
                            if action.get('$type') != 'Hmi.Units.Component.FunctionKey.SwitchScreenKeyFunc':
                                continue
                            target = action.get('WinNo')
                            if (action.get('Name') == 'SwitchScreen' and type(action.get('Func')) is int and action['Func'] == 4
                                    and type(action.get('Action')) is int and action['Action'] in (0, 2)
                                    and type(target) is int and target in screens):
                                add(f'numbered_screen:{event}:{i}', action['Action'], f'按画面编号切至 {target}', 'enum',
                                    [prefix+(event,i,'Action')], choices=[{'value':2,'label':'画面编号'}], target_page=target)
                                if native_key and action['Action'] == 2 and action.get('PswUsed') is False:
                                    add(f'target_page:{event}:{i}', target, '按画面编号切换的目标页', 'enum',
                                        [prefix+(event,i,'WinNo')], choices=screen_choices, requires_expected=True)
                position, size = _pair(prop.get('Position')), _pair(prop.get('Size'))
                if controls is not None:
                    captions = caption_records(prop, library)
                    labels = []
                    for caption in captions:
                        labels.extend(caption['stored'])
                        for languages in caption.get('state_languages', []):
                            labels.extend(languages)
                    actions = []
                    for event in ('PressStates', 'ReleaseStates'):
                        for action_index, action in enumerate(prop.get(event) or []):
                            if isinstance(action, dict):
                                entry = dict(event=event, index=action_index,
                                             **{k: action[k] for k in ('Name', 'WinNo', 'Action', 'Func',
                                                                       'Opt', 'PromptNoPerm') if k in action})
                                target = action.get('WinNo')
                                if (typ == 'FunctionKeyControl'
                                        and str(action.get('$type', '')).split(',')[0] == 'Hmi.Units.Component.FunctionKey.SwitchScreenKeyFunc'
                                        and action.get('Name') == 'SwitchScreen' and type(action.get('Func')) is int and action['Func'] == 4
                                        and type(action.get('Action')) is int and action['Action'] == 2
                                        and type(target) is int and target > 0 and f'PageScreens/{target}' in payloads):
                                    entry['numbered_target_page'] = target
                                actions.append(entry)
                    controls.append(dict(page=number, page_name=page.get('WinName', ''), object_id=obj_id,
                                         type=typ, name=prop.get('CtrlName', ''), order=shape.get('Order', index),
                                         texts=list(dict.fromkeys(s for s in labels if isinstance(s, str) and s)),
                                         captions=captions, hidden=shape.get('IsHide', False),
                                         bindings=bindings(prop), actions=actions,
                                         bounds=[[position[0]-origin[0], position[1]-origin[1], *size]]
                                         if position and size else []))
                # Rotated/mirrored geometry and graphics with attachment points
                # require vendor-specific transforms; don't offer unsafe edits.
                if typ in POINT_GRAPHICS and str(prop.get('$type', '')).split(',')[0] == POINT_GRAPHICS[typ]:
                    line = prop.get('Line')
                    if isinstance(line, dict) and type(line.get('Color')) is int and 0 <= line['Color'] <= 0xffffff:
                        add('stroke_color', color_ref(line['Color']), '线条颜色', 'color', [prefix+('Line','Color')])
                if typ == 'FileBrowsingControl' and str(prop.get('$type', '')).split(',')[0] == 'Hmi.Units.Component.FileBrowsing.FileBrowsingtUnit':
                    suffixes = prop.get('SuffixNames')
                    if isinstance(suffixes, list) and all(isinstance(s, str) and FILE_SUFFIX.fullmatch(s) for s in suffixes):
                        for i, suffix in enumerate(suffixes):
                            add(f'file_suffix:{i}', suffix, f'显示文件类型 · 后缀 {i+1}', 'file_suffix',
                                [prefix+('SuffixNames',i)], pattern=FILE_SUFFIX.pattern)
                if typ not in POINT_GRAPHICS and position and size and not prop.get('RotateAngle') and not prop.get('MirrorState') and not prop.get('AttachPointList') and not prop.get('PtSE') and not prop.get('Points'):
                    for axis, field in enumerate(('x', 'y')):
                        add(field, _display_number(position[axis]-origin[axis]), '画布' + ('横坐标' if axis == 0 else '纵坐标'), 'number',
                            [prefix+('Position',)], minimum=-32768, maximum=32768)
                    if typ not in FIXED_SIZE_TYPES:
                        for axis, field in enumerate(('width', 'height')):
                            add(field, _display_number(size[axis]), '宽度' if axis == 0 else '高度', 'number',
                                [prefix+('Size',)], minimum=1, maximum=8192)
                text = prop.get('Txt')
                if (typ in TEXT_TYPES and isinstance(text, dict) and text.get('TableNo', -1) == -1
                        and not text.get('LabelName') and text.get('Id', -1) == -1 and not text.get('MutiRes')):
                    texts = text.get('DefaultText')
                    if isinstance(texts, list):
                        manual = text.get('ManualTxts')
                        text_constraints = {'max_length': 4096}
                        if len(texts) > 1:
                            text_constraints['requires_expected'] = True
                        for i, value in enumerate(texts):
                            if not isinstance(value, str): continue
                            targets = [prefix+('Txt','DefaultText',i)]
                            if isinstance(manual, list) and i < len(manual) and isinstance(manual[i], str):
                                targets.append(prefix+('Txt','ManualTxts',i))
                            add(f'text:{i}', value, f'状态 {i} 文字', 'text', targets, **text_constraints)
                styles = []
                if isinstance(prop.get('Csses'), list):
                    styles = [(prefix+('Csses',i), value) for i,value in enumerate(prop['Csses'])]
                else:
                    for name in ('Css','TextStyle','DateFontStyle','ClockFontStyle'):
                        if isinstance(prop.get(name), dict): styles = [(prefix+(name,), prop[name])]; break
                for i, (style_path, style) in enumerate(styles):
                    if not isinstance(style, dict) or style.get('MutiStyles'): continue
                    if type(style.get('Align')) is int and style['Align'] in ALIGNMENTS:
                        add(f'text_align:{i}', style['Align'], f'状态 {i} 文字对齐', 'enum',
                            [style_path+('Align',)], choices=[{'value': value, **description}
                            for value, description in ALIGNMENTS.items()])
                    font = style.get('Fonts') or {}
                    if _number(font.get('Size'), 1, 256):
                        add(f'font_size:{i}', font['Size'], f'状态 {i} 字号', 'number', [style_path+('Fonts','Size')], minimum=1, maximum=256)
                    value = style.get('Colors')
                    if type(value) is int and 0 <= value <= 0xffffff:
                        add(f'font_color:{i}', color_ref(value), f'状态 {i} 字色', 'color', [style_path+('Colors',)])
                if typ in ('DigitalInputControl','DigitalDisplayControl','DigitalControl') and isinstance(prop.get('FmtStr'), str) and FMT.fullmatch(prop['FmtStr']):
                    add('number_format', prop['FmtStr'], '数值格式', 'format', [prefix+('FmtStr',)], pattern='0{1,16}(\\.0{1,8})?')
        visit(page.get('shapes'))
        address_choices = {signature: [dict(value=n, label=str(n)) for n in sorted(values)]
                           for signature, values in addresses.items() if len(values) > 1}
        for signature, key in direct_fields:
            if signature in address_choices:
                specs[key]['record']['choices'] = address_choices[signature]
            else:
                del specs[key]
    fields = [spec['record'] for spec in specs.values()]
    if controls is not None:
        for control in controls:
            for action in control['actions']:
                if 'numbered_target_page' in action and action['numbered_target_page'] not in page_numbers:
                    del action['numbered_target_page']
    return fields, specs


def load_snapshot(source):
    path, raw = _read_source(source)
    _, payloads, _ = _archive(raw)
    fields, _ = _collect(payloads)
    wrapped = raw.startswith(MAGIC)
    return dict(source_path=str(path), source_sha256=_sha(raw),
                storage_format='AESENC' if wrapped else 'ZIP',
                envelope_version=inspect_header(raw).version if wrapped else None,
                fields=fields)


def _read_controls(raw, page):
    _, payloads, _ = _archive(raw)
    controls = []
    fields, _ = _collect(payloads, controls, page)
    return _sha(raw), controls, fields


@lru_cache(maxsize=1)
def _last_page(raw, page):
    # The whole file is the cache key, so even a same-size resave invalidates this snapshot.
    return _read_controls(raw, page)


def read_controls(source, page=None):
    _, raw = _read_source(source)
    if page is None or len(raw) > 8 * 1024 * 1024:
        return _read_controls(raw, page)
    # Callers may annotate candidates. Keep cached fields private to the reader.
    return copy.deepcopy(_last_page(raw, page))


def _validate(record, value):
    kind = record['kind']
    if kind == 'number':
        if not _number(value, record['minimum'], record['maximum']): raise WriterError('数值字段超出允许范围或不是有限数字')
    elif kind == 'text':
        if not isinstance(value, str) or len(value) > record['max_length'] or any((ord(c)<32 and c not in '\r\n\t') or 0xd800<=ord(c)<=0xdfff for c in value):
            raise WriterError('文字值过长或包含不支持的控制字符')
    elif kind == 'color':
        if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value): raise WriterError('颜色必须为 #RRGGBB')
    elif kind == 'format':
        if not isinstance(value, str) or not FMT.fullmatch(value): raise WriterError('数值格式仅支持 1～16 位整数及最多 8 位小数的 0 格式')
    elif kind == 'file_suffix':
        if not isinstance(value, str) or not FILE_SUFFIX.fullmatch(value):
            raise WriterError('文件后缀支持 1～32 位英文字母或数字，不含点号')
    elif kind == 'boolean':
        if type(value) is not bool:
            raise WriterError('提示开关必须为布尔值')
    elif kind == 'enum':
        if type(value) is not int or value not in [option['value'] for option in record['choices']]:
            raise WriterError('必须使用字段清单中列出的枚举值')
    else: raise WriterError('未知编辑字段类型')


def _geometry(prop, prefix, origin, edits):
    position, size = _pair(prop['Position']), _pair(prop['Size'])
    old_position, old_size = list(position), list(size)
    for axis, field in enumerate(('x','y')):
        if field in edits: position[axis] = edits[field] + origin[axis]
    for axis, field in enumerate(('width','height')):
        if field in edits: size[axis] = edits[field]
    if size[0]*size[1] > 16000000: raise WriterError('元件面积超过 1600 万像素限制')
    def pair_text(value): return ', '.join(format(n, '.15g') for n in value)
    result = {}
    if position != old_position:
        result[prefix+('Position',)] = pair_text(position)
        for axis, name in enumerate(('X','Y')):
            if name in prop and _number(prop[name],-100000,100000): result[prefix+(name,)] = _display_number(position[axis])
        for axis, name in enumerate(('OutRectX','OutRectY')):
            if name in prop and _number(prop[name],-100000,100000): result[prefix+(name,)] = _display_number(prop[name]+position[axis]-old_position[axis])
    if size != old_size:
        result[prefix+('Size',)] = pair_text(size)
        for axis, name in enumerate(('Width','Height')):
            if name in prop and _number(prop[name],0,100000): result[prefix+(name,)] = _display_number(size[axis])
        for axis, name in enumerate(('OutRectW','OutRectH')):
            if name in prop and _number(prop[name],0,100000): result[prefix+(name,)] = _display_number(prop[name]+size[axis]-old_size[axis])
    return result


def save_copy(source, out, edits, expected_sha256, *, require_expected=False):
    """Save an exclusive copy. The CLI requires typed original values for every field.

    Existing Python integrations may omit expected for legacy single-value edits.
    Event, address and multi-state text guards apply to every caller.
    """
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
        raise WriterError('保存副本需要读取时的源文件 SHA256')
    source_path, source_bytes = _read_source(source)
    if _sha(source_bytes) != expected_sha256.lower(): raise WriterError('源工程自读取后已变化，请重新读取，未生成副本')
    target = _destination(out)
    if os.path.normcase(str(target.resolve())) == os.path.normcase(str(source_path)):
        raise WriterError('只能新建副本，不能写入源工程')
    if target.exists() or target.is_symlink(): raise WriterError('目标已存在；不能覆盖文件或硬链接')
    if not isinstance(edits, list) or not 1 <= len(edits) <= 10000: raise WriterError('编辑清单必须为 1～10000 项列表')
    entries, payloads, comment = _archive(source_bytes)
    # Keep whole-archive identity validation but materialize fields only on edited pages.
    selected = {e['page'] for e in edits if isinstance(e, dict) and type(e.get('page')) is int}
    _, specs = _collect(payloads, page_filter=selected)
    replacements, geometry, changed = {}, {}, []
    suffix_lists = {}
    seen = set()
    for edit in edits:
        required = {'page','object_id','field','value'}
        if not isinstance(edit, dict) or set(edit) not in (required, required | {'expected'}):
            raise WriterError('编辑项需要 page/object_id/field/expected/value')
        if type(edit['page']) is not int or not isinstance(edit['object_id'], str) or not isinstance(edit['field'], str):
            raise WriterError('编辑项引用类型无效')
        key = (edit['page'],edit['object_id'],edit['field'])
        if key in seen: raise WriterError('编辑清单重复指定同一字段')
        seen.add(key)
        if key not in specs: raise WriterError('目标不是本快照中允许编辑的字段')
        spec = specs[key]; record = spec['record']; value = edit['value']; _validate(record,value)
        if (require_expected or record.get('requires_expected')) and 'expected' not in edit:
            raise WriterError('编辑项缺少 expected 原值')
        if 'expected' in edit and type(edit['expected']) is not type(record['value']):
            raise WriterError('expected 原值的类型与字段快照不匹配')
        if 'expected' in edit and edit['expected'] != record['value']:
            raise WriterError('字段旧值不匹配')
        member = record['member']; patches = replacements.setdefault(member,{})
        if record['kind'] == 'file_suffix':
            suffixes = suffix_lists.setdefault((member, spec['prefix']), list(spec['prop']['SuffixNames']))
            suffixes[spec['targets'][0][-1]] = value
        if edit['field'] in ('x','y','width','height'):
            item = geometry.setdefault((member,edit['page'],edit['object_id']),dict(spec=spec,edits={}))
            item['edits'][edit['field']] = value
        else:
            stored = value
            if record['kind'] == 'color':
                rgb = bytes.fromhex(value[1:]); stored = rgb[0] | rgb[1]<<8 | rgb[2]<<16
            for path in spec['targets']: patches[path] = stored
            if record['kind'] == 'format':
                parts=value.split('.'); accuracy=spec['prop'].get('Accuracy')
                if isinstance(accuracy,dict):
                    for name, number in [('Act',len(parts[0])),('Bct',len(parts[1]) if len(parts)>1 else 0)]:
                        if name in accuracy and type(accuracy[name]) is int: patches[spec['prefix']+('Accuracy',name)] = number
        changed.append(dict(page=edit['page'],object_id=edit['object_id'],field=edit['field'],before=record['value'],after=value))
    for suffixes in suffix_lists.values():
        if len({suffix.casefold() for suffix in suffixes}) != len(suffixes):
            raise WriterError('同一文件浏览控件的显示后缀重复')
    for (member,_,_), item in geometry.items():
        spec=item['spec']; replacements[member].update(_geometry(spec['prop'],spec['prefix'],spec['origin'],item['edits']))
    for member, patches in replacements.items():
        payloads[member] = JsonDocument(payloads[member]).replace(patches)
    return _save_payload_copy(source_path, source_bytes, entries, payloads, comment, target, expected_sha256, changed)


def compose_copy(source, out, manifest, expected_sha256):
    """Append validated controls/pages; unlike edits this never changes existing objects."""
    from xjp_compose import compose
    try:
        return compose(source, out, manifest, expected_sha256)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise WriterError('模板、画面依赖或清单结构不完整: '+str(exc)) from exc


def _save_payload_copy(source_path, source_bytes, entries, payloads, comment, target, expected_sha256, changed):
    """Shared exclusive-copy/roundtrip implementation for bounded native writers."""
    output_zip = io.BytesIO()
    try:
        with zipfile.ZipFile(output_zip,'w') as archive:
            archive.comment=comment
            for info in entries: archive.writestr(copy.copy(info),payloads[info.filename])
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError): raise WriterError('无法保持工程 ZIP 编码生成副本') from None
    output = output_zip.getvalue()
    if source_bytes.startswith(MAGIC): output=wrap_xjp(output,inspect_header(source_bytes).version)
    # Verify complete output before even creating the target file.
    _, verified, _ = _archive(output)
    if verified != payloads: raise WriterError('生成副本回读不一致')
    if _sha(source_path.read_bytes()) != expected_sha256.lower(): raise WriterError('源工程在生成期间已变化，未保存副本')
    target.parent.mkdir(parents=True,exist_ok=True)
    created = None
    write_finished = False
    try:
        with target.open('xb') as stream:
            created = os.fstat(stream.fileno())
            stream.write(output); stream.flush(); os.fsync(stream.fileno())
            write_finished = True
        if _sha(source_path.read_bytes()) != expected_sha256.lower(): raise WriterError('源工程在保存期间已变化，已撤回本次新副本')
        if _sha(target.read_bytes()) != _sha(output): raise WriterError('磁盘副本回读校验失败')
    except Exception:
        if created is not None:
            try:
                current = target.stat()
                if (current.st_dev,current.st_ino)==(created.st_dev,created.st_ino):
                    current_bytes = target.read_bytes()
                    # Roll back only our unchanged output (or its partial write).
                    # Keep a file another actor has modified since creation.
                    if current_bytes == output or not write_finished and output.startswith(current_bytes): target.unlink()
            except OSError: pass
        raise
    return dict(source_path=str(source_path),source_sha256=expected_sha256.lower(),output_path=str(target.resolve()),
                output_sha256=_sha(output),storage_format='AESENC' if source_bytes.startswith(MAGIC) else 'ZIP',
                changed=changed,verified_crc=True,source_unchanged=True)
