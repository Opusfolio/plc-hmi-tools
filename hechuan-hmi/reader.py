"""Read-only Hechuan HMI SQLite/project-image inspection (standard library only)."""
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import struct
from datetime import datetime

MAX_BYTES = 256 * 1024 * 1024
SECRET = re.compile(r'password|passwd|pwd|secret|token|口令|密码', re.I)
TABLES = {'window_table', 'element_table', 'equipment_table', 'string_table',
          'word_table', 'location_table', 'event_table', 'history_table',
          'script_table', 'plccontrol_table', 'schedule_table', 'trigger_table',
          'inputImport_table', 'actionWin_table', 'codesys_table', 'voice_table',
          'customWin_table', 'dataserver', 'proimg_table'}


def decode(value):
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (dict, list)):
                return decode(parsed)
        except (ValueError, RecursionError):
            pass
    if isinstance(value, dict):
        return {k: '[已省略]' if SECRET.search(k) else decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    if isinstance(value, bytes):
        return {'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
    return value


def databases(data):
    """Yield bounded embedded databases, never attach or open the source for writing."""
    start = 0
    while True:
        offset = data.find(b'SQLite format 3\0', start)
        if offset < 0:
            return
        start = offset + 16
        if offset + 100 > len(data):
            continue
        size = int.from_bytes(data[offset+16:offset+18], 'big')
        size = 65536 if size == 1 else size
        pages = int.from_bytes(data[offset+28:offset+32], 'big')
        length = size * pages
        if size < 512 or size > 65536 or size & (size-1) or length < 100 or length > MAX_BYTES or offset+length > len(data):
            continue
        yield offset, data[offset:offset+length]


def image_bundle(data):
    """IMG02 directory: byte entry length/type, big-endian offsets/lengths, UTF-8 names.

    Observed Unicode-name bundles have inaccurate declared offsets. Resource bytes
    are contiguous in directory order; validate all declared lengths against the
    available bytes instead of trusting offsets or searching image signatures.
    """
    result = {}
    cursor = 0
    while True:
        start = data.find(b'IMG02', cursor)
        if start < 0:
            return result
        cursor = start+5
        if start+11 > len(data):
            continue
        count, table_size = struct.unpack_from('>HI', data, start+5)
        end = start+11+table_size
        if not 0 < count <= 10000 or end > len(data):
            continue
        at, entries = start+11, []
        for _ in range(count):
            if at+10 > end:
                break
            length, kind = data[at:at+2]
            if length < 10 or at+length > end:
                break
            declared, size = struct.unpack_from('>II', data, at+2)
            try:
                name = data[at+10:at+length].decode('utf-8')
            except UnicodeError:
                break
            entries.append((name, size, declared, kind))
            at += length
        total=sum(v[1] for v in entries)
        if len(entries) != count or at != end or total > MAX_BYTES or end+total > len(data):
            continue
        pos = end
        for name, size, declared, kind in entries:
            if pos+size > len(data):
                break
            content = data[pos:pos+size]
            pos += size
            mime = ('image/png' if content.startswith(b'\x89PNG\r\n\x1a\n') else
                    'image/jpeg' if content.startswith(b'\xff\xd8\xff') else
                    'image/gif' if content.startswith((b'GIF87a', b'GIF89a')) else None)
            if mime:
                result[name] = {'mime': mime, 'bytes': size,
                                'sha256': hashlib.sha256(content).hexdigest(),
                                'data': base64.b64encode(content).decode('ascii')}
        cursor = max(cursor, pos)


def binding(reference, locations, role):
    if not isinstance(reference, int) or reference not in locations:
        return None
    loc = locations[reference]
    user = loc.get('UES')
    user = user if isinstance(user, list) else []
    return dict(role=role, reference=reference, register=loc.get('UNA'),
                address=user[1] if len(user)>1 else str(loc.get('WOR', '')),
                driver=user[3] if len(user)>3 else None, station=loc.get('STA'),
                word=loc.get('WOR'), bit=loc.get('BIT'), length=loc.get('LEN'), raw=loc)


def numeric_format(data):
    values=data.get('FOM',{}).get('VNO')
    if not isinstance(values,list) or len(values)<3:return None
    integer,decimal=values[1:3]
    if not isinstance(integer,int) or not isinstance(decimal,int) or not 0<=integer<=64 or not 0<=decimal<=32:
        return None
    suffix=data.get('FOM',{}).get('VSD',[])
    unit=str(suffix[1]) if len(suffix)>1 and suffix[0] else ''
    pattern='#'*max(1,integer)+('.'+'#'*decimal if decimal else '')
    return dict(integer_digits=integer,decimal_digits=decimal,unit=unit,
                edit_placeholder=pattern+(' '+unit if unit else ''),
                limits=data['FOM'].get('VMM'),data_type_raw=data['FOM'].get('VDF'),
                note='按保存格式构造的编辑占位，不是设备数值')


def clock_format(kind,data):
    if kind!=36:return None
    config=data.get('CTP',{})
    if config.get('IDM')==1 and config.get('DMY')==0 and config.get('ITE')==0:
        return dict(kind='time',pattern='HH:mm:ss',source='CTP.IDM/DMY/ITE',
                    note='本机预览时刻，不是 HMI 或 PLC 的设备时钟')
    if config.get('IDM')==0 and config.get('ITM')==1 and config.get('TMY')==5 and config.get('ITE')==0:
        return dict(kind='date',pattern='yyyy/MM/dd',weekday=config.get('WES') if config.get('IWE') else None,
                    source='CTP.IDM/ITM/TMY/IWE/WES',note='本机预览日期，不是 HMI 或 PLC 的设备日期')
    return None


def string_format(kind,data):
    if kind != 16:
        return None
    config=data.get('CTP',{})
    if not isinstance(config, dict):
        return None
    count=config.get('WNU')
    if kind==16 and config.get('IDF')==1 and config.get('IVT')==1 and isinstance(count,int) and 0<count<=512:
        return dict(encoding='Unicode',character_limit=count,
                    edit_placeholder=('UNICODE_'*((count+7)//8))[:count],
                    source='CTP.IDF/IVT/WNU',note='Unicode 编辑占位，不是设备寄存器的字符串内容')
    return None


def scene(tables):
    locations = {r['URI']: r for r in tables.get('location_table', [])}
    pages, by_number = [], {}
    for row in tables.get('window_table', []):
        values = row.get('WDA')
        if not isinstance(values, list) or len(values)<7:
            continue
        w, h = values[:2]
        if not isinstance(w, int) or not isinstance(h, int) or not 0<w<=8192 or not 0<h<=8192:
            continue
        page = dict(number=row['WNB'], name=row['WTY'], size=[w,h],
                    background=values[5], raw=row, objects=[])
        pages.append(page)
        by_number[row['WNB']] = page
    for row in tables.get('element_table', []):
        eda, pcn = row.get('EDA'), row.get('PCN')
        if not isinstance(eda, dict) or not isinstance(pcn, dict):
            continue
        geo = eda.get('OBS', {}).get('NOR', [])
        page = by_number.get(row['EBN'])
        if page is None or len(geo)<6:
            continue
        x,y,w,h = geo[2:6]
        if not all(isinstance(v, (int,float)) for v in (x,y,w,h)):
            continue
        ctp=eda.get('CTP', {})
        if not isinstance(ctp, dict):
            ctp = {}
        bindings=[v for v in (binding(ctp.get('RED'),locations,'读取'), binding(ctp.get('WRI'),locations,'写入')) if v]
        stored_state=pcn.get('PBS',{}).get('STV')
        clock=clock_format(row['ETY'],eda)
        text_format=string_format(row['ETY'],eda)
        notes=['报警显示区域：需要运行时报警记录，离线预览不伪造消息；空白不代表无报警'] if row['ETY']==44 and 'ATP' in eda else []
        if clock:notes.append(clock['note'])
        elif row['ETY']==36:notes.append('时钟格式尚未核对，保留 CTP 原始配置，不生成设备时间')
        if text_format:notes.append(text_format['note'])
        elif row['ETY']==16:notes.append('字符串编码或长度配置尚未核对，保留原始参数')
        page['objects'].append(dict(id=row['EID'], type=row['ETY'], order=row['BEW'],
                                    x=x,y=y,width=w,height=h,bindings=bindings,
                                    stored_appearance=dict(index=stored_state if isinstance(stored_state,int) and stored_state>=0 else 0,
                                                           source='PCN.PBS.STV' if isinstance(stored_state,int) and stored_state>=0 else '字段缺失，回退首个保存状态'),
                                    numeric_format=numeric_format(eda),
                                    clock_format=clock,string_format=text_format,
                                    preview_notes=notes,
                                    data=eda, properties=pcn))
    for page in pages:
        page['objects'].sort(key=lambda v: (v['order'] if isinstance(v['order'], int) else 0, v['id']))
        values=page['raw']['WDA']
        # WDA[8] points at the shared lower window in the local calibration, confirmed by
        # vendor screenshots of pages 11/12 and lower window 30.
        page['related_windows']=[v for v in values[8:10] if isinstance(v,int) and v and v in by_number and v!=page['number']]
    return pages


def read_project(path):
    path=Path(path)
    if path.suffix.lower() != '.hmi':
        raise ValueError('禾川工具只接受 .hmi 文件')
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('工程超过 256MB，停止读取')
    data=path.read_bytes()
    now=datetime.now().astimezone()
    base=dict(format='禾川 HMI / 内嵌 SQLite', file=path.name, sha256=hashlib.sha256(data).hexdigest(),
              preview_context=dict(local_time=now.isoformat(),utc_offset_minutes=int(now.utcoffset().total_seconds()/60),
                                   note='仅用于本机预览，不读取 HMI/PLC 的时钟或动态寄存器值'))
    if data.startswith(b'AESENC'):
        return dict(base, skipped=True, summary={}, pages=[],sections={},resources={},warnings=['按约定跳过加密交付版'])
    sections, merged, warnings, count = {}, {}, [], 0
    for offset, payload in databases(data):
        connection=sqlite3.connect(':memory:')
        try:
            connection.deserialize(payload)
            connection.execute('PRAGMA query_only=ON')
            connection.execute('PRAGMA trusted_schema=OFF')
            names={r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not (names & TABLES):
                continue
            count+=1
            for table in sorted(names & TABLES):
                cursor=connection.execute('SELECT * FROM "'+table+'"')
                columns=[d[0] for d in cursor.description]
                rows=[]
                for values in cursor:
                    if len(rows)>=100000:
                        raise ValueError('数据表记录超过 100000，停止读取')
                    obj=decode(dict(zip(columns, values)))
                    rows.append(obj)
                    sections[f'数据库{count}/{table}/{values[0]}']=obj
                merged.setdefault(table,[]).extend(rows)
        except sqlite3.DatabaseError:
            warnings.append(f'偏移 {offset} 的数据库读取失败')
        finally:
            connection.close()
    if not count:
        raise ValueError('未找到受支持的禾川 HMI 数据库；不尝试解密或执行厂家代码')
    pages=scene(merged)
    resources=image_bundle(data)
    from system_assets import load_system_assets
    system_resources,asset_note=load_system_assets(pages)
    warnings.extend([asset_note,'独立预览还原已识别几何、文字和图片；运行条件和复杂元件尚未完整还原。',
                     '状态和语言供本地选择，不代表 PLC 实时值；数值输入区不伪造实时数值。',
                     '地址通过 CTP.RED/WRI 关联 location_table；未解析的其他地址字段保留原始属性。'])
    return dict(base, skipped=False, summary={'数据库':count,'画面':len(pages),
                 '元件':sum(len(p['objects']) for p in pages),'地址':len(merged.get('location_table',[])),
                 '内嵌图片':len(resources),'已加载系统图片状态':len(system_resources),'元件类型':dict(Counter(o['type'] for p in pages for o in p['objects']))},
                pages=pages, resources=resources, system_resources=system_resources, sections=sections, warnings=warnings)
