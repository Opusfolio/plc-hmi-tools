"""Agent-facing, whitelist-only edits into a new Hechuan HMI copy.

The original package and SQLite database are retained. Viewer reports are never
used as serialization input. No vendor DLL, network or GUI write API is used.
"""
from collections import Counter
from itertools import chain
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
from control_guide import BASELINE, geometry_types

MAGIC=b'r\x84h02'
MAX_SOURCE=256*1024*1024
WIDGET_TYPES={1,2,5,6,7,8,9,10,11,12,15,16,36}
TEXT_TYPES={1,5,6,7,8,9,10,11,12}
# Fixed display rectangles sampled from project files, separate from shape paths and moving elements.
POSITION_TYPES={3,4,13,14,17,18,19,20,21,22,27,28,29,30,34,38,40,41,43,44,45,46,48,49,53,56,58}
PLACED_TYPES = WIDGET_TYPES | POSITION_TYPES


class WriterError(ValueError):pass


def _sha(data):return hashlib.sha256(data).hexdigest()


class JsonDocument:
    """Find exact scalar spans while retaining every unedited JSON character."""
    def __init__(self,text):
        if not isinstance(text,str) or len(text)>8*1024*1024:raise WriterError('元件 EDA JSON 无效或过大')
        self.text=text;self.pos=0;self.spans={};self.decoder=json.JSONDecoder()
        try:self.value=self._value((),0);self._space()
        except (ValueError,IndexError,RecursionError) as error:raise WriterError('元件 JSON 无效：'+str(error)) from None
        if self.pos!=len(text):raise WriterError('元件 JSON 有未知尾部')

    def _space(self):
        while self.pos<len(self.text) and self.text[self.pos] in ' \r\n\t':self.pos+=1

    def _value(self,path,depth):
        if depth>80 or len(self.spans)>100000:raise WriterError('元件 JSON 结构过深或过大')
        self._space();start=self.pos;ch=self.text[start]
        if ch in '{[':
            array=ch=='[';value=[] if array else {};end=']' if array else '}'
            self.pos+=1;self._space()
            if self.text[self.pos]==end:self.pos+=1
            else:
                while True:
                    self._space()
                    if array:key=len(value)
                    else:
                        key,self.pos=self.decoder.raw_decode(self.text,self.pos)
                        if not isinstance(key,str) or key in value:raise WriterError('JSON 对象键重复或无效')
                        self._space()
                        if self.text[self.pos]!=':':raise WriterError('JSON 缺少冒号')
                        self.pos+=1
                    child=self._value(path+(key,),depth+1)
                    if array:value.append(child)
                    else:value[key]=child
                    self._space();marker=self.text[self.pos];self.pos+=1
                    if marker==end:break
                    if marker!=',':raise WriterError('JSON 分隔符无效')
        else:
            value,self.pos=self.decoder.raw_decode(self.text,self.pos)
            if isinstance(value,(dict,list)) or isinstance(value,float) and not math.isfinite(value):raise WriterError('JSON 值无效')
        self.spans[path]=(start,self.pos)
        return value

    def replace(self,patches):
        text=self.text;previous=len(text)
        replacements=[]
        for path,value in patches.items():
            if path not in self.spans:raise WriterError('字段不在原 JSON 中')
            start,end=self.spans[path]
            replacements.append((start,end,json.dumps(value,ensure_ascii=False,allow_nan=False)))
        for start,end,value in sorted(replacements,reverse=True):
            if end>previous:raise WriterError('编辑字段重叠')
            text=text[:start]+value+text[end:];previous=start
        # Parse again before any database write.
        JsonDocument(text)
        return text


def _package(raw):
    if raw.startswith(b'AESENC'):raise WriterError('加密封装不支持写入')
    if not raw.startswith(MAGIC) or len(raw)<11:raise WriterError('未核对的禾川 HMI 包头，不支持写入')
    count,size=struct.unpack_from('>HI',raw,5);end=11+size
    if not 0<count<=10000 or end>len(raw):raise WriterError('HMI 包目录越界')
    at=11;expected=end;entries=[];seen=set()
    for _ in range(count):
        if at+10>end:raise WriterError('HMI 目录截断')
        length,kind=raw[at:at+2]
        if length<10 or at+length>end:raise WriterError('HMI 目录项长度无效')
        offset,length_data=struct.unpack_from('>II',raw,at+2)
        try:name=raw[at+10:at+length].decode('utf-8')
        except UnicodeError:raise WriterError('目录名称编码未支持') from None
        if name in seen or offset!=expected or offset+length_data>len(raw):raise WriterError('目录重名、非连续或数据越界，不猜测包布局')
        seen.add(name);entries.append(dict(name=name,kind=kind,record=at,offset=offset,data=raw[offset:offset+length_data]))
        expected=offset+length_data;at+=length
    if at!=end or expected!=len(raw):raise WriterError('目录或包尾存在未识别布局，不支持写入')
    cells=[entry for entry in entries if entry['name']=='Cell.db']
    if len(cells)!=1:raise WriterError('未唯一找到 Cell.db')
    return raw[:end],entries,cells[0]


def _read_source(source):
    path=Path(source).resolve(strict=True)
    if path.suffix.lower()!='.hmi' or not path.is_file():raise WriterError('只支持 .hmi 文件')
    if path.stat().st_size>MAX_SOURCE:raise WriterError('工程超过 256MB')
    return path,path.read_bytes()


def _database(payload):
    if len(payload)<100 or not payload.startswith(b'SQLite format 3\0') or payload[18:20]!=b'\x01\x01':
        raise WriterError('Cell.db 不是已支持的独立 SQLite 数据库')
    size=int.from_bytes(payload[16:18],'big');size=65536 if size==1 else size
    if size<512 or size>65536 or size&(size-1) or size*int.from_bytes(payload[28:32],'big')!=len(payload):
        raise WriterError('Cell.db 长度不符合 SQLite 页数')
    connection=sqlite3.connect(':memory:')
    try:
        try:connection.enable_load_extension(False)
        except sqlite3.NotSupportedError:pass
        connection.deserialize(payload);connection.execute('PRAGMA trusted_schema=OFF');connection.execute('PRAGMA foreign_keys=OFF')
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' LIMIT 1").fetchone():raise WriterError('包含数据库触发器，首版不支持写入')
        table=connection.execute("SELECT sql FROM sqlite_master WHERE name='element_table' AND type='table'").fetchone()
        info=list(connection.execute('PRAGMA table_info(element_table)'))
        columns={row[1]:row for row in info}
        if not table or 'VIRTUAL' in table[0].upper() or not {'EID','EBN','ETY','EDA','PCN','BEW'}<=columns.keys() or columns['EID'][5]!=1 or sum(bool(r[5]) for r in info)!=1:
            raise WriterError('element_table schema 尚未核对')
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND upper(sql) LIKE '%CREATE VIRTUAL TABLE%' LIMIT 1").fetchone():raise WriterError('包含虚拟表，首版不加载或执行扩展模块')
        if connection.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise WriterError('Cell.db 完整性检查失败')
        return connection
    except Exception:
        connection.close();raise


def _unique_keys(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise WriterError('JSON 对象键重复')
    return mapping


def _finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise WriterError('JSON 值无效')
    return value


_VALUE_DECODER = json.JSONDecoder(object_pairs_hook=_unique_keys, parse_float=_finite_number,
                                  parse_constant=_finite_number)


def _read_value(raw):
    # No character offsets are needed for lookups. Fall back to the span parser
    # whenever the cheap upper bounds cannot prove its depth and size limits.
    if not isinstance(raw, str) or len(raw) > 100000 or raw.count('[') + raw.count('{') > 80:
        return JsonDocument(raw).value
    try:
        return _VALUE_DECODER.decode(raw)
    except (ValueError, RecursionError) as error:
        raise WriterError('元件 JSON 无效：' + str(error)) from None


def _collect(connection, controls=None, page_filter=None, *, object_id=None, control_type=None,
             capture_spans=True, edit_ids=None):
    fields=[];specs={};documents={};excluded=[]
    names={row[0]:row[1] for row in connection.execute('SELECT WNB,WTY FROM window_table')}
    sql = 'SELECT EID,EBN,ETY,EDA,PCN,BEW FROM element_table'
    locations = {}
    location_rows = {}
    if controls is not None:
        from reader import decode
        from control_guide import inspect_control
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='location_table'").fetchone():
            cursor = connection.execute('SELECT * FROM location_table')
            columns = [c[0] for c in cursor.description]
            if 'URI' in columns:
                uri = columns.index('URI')
                location_rows = {row[uri]: row for row in cursor}
    filters = {'EBN': page_filter, 'EID': object_id, 'ETY': control_type}
    values = {key: value for key, value in filters.items() if value is not None}
    if values:
        sql += ' WHERE ' + ' AND '.join(key + ' = ?' for key in values)
    params = tuple(values.values())
    if edit_ids and len(edit_ids) <= 900:
        sql += (' AND ' if values else ' WHERE ') + 'EID IN (' + ','.join('?' for _ in edit_ids) + ')'
        params += tuple(edit_ids)
    for identity,page,typ,raw,pcn,order in connection.execute(sql + ' ORDER BY EID', params):
        if type(identity) is not int or type(page) is not int:continue
        try:
            if capture_spans:
                document = JsonDocument(raw)
                value = document.value
            else:
                value = _read_value(raw)
        except WriterError:excluded.append(dict(page=page,object_id=str(identity),reason='EDA JSON 未通过严格解析'));continue
        if not isinstance(value,dict):continue
        if capture_spans:
            documents[identity]=document
        def add(field,path,kind,**constraints):
            current=value
            for part in path:current=current[part]
            record=dict(page=page,page_name=names.get(page,''),object_id=str(identity),type=typ,
                        field=field,value=current,kind=kind,json_path=list(path),member='Cell.db',**constraints)
            key=(page,str(identity),field)
            fields.append(record);specs[key]=(identity,path,record)
        obs=value.get('OBS');geo=obs.get('NOR') if isinstance(obs,dict) else None
        if controls is not None:
            properties = decode(pcn)
            ctp = value.get('CTP')
            if isinstance(ctp, dict):
                for ref in (ctp.get('RED'), ctp.get('WRI')):
                    if isinstance(ref, int) and ref in location_rows and ref not in locations:
                        locations[ref] = {k: decode(v) for k, v in zip(columns, location_rows[ref])}
            details = inspect_control(typ, properties if isinstance(properties, dict) else {}, value, locations)
            text = value.get('TEX') or {}
            states = text.get('TCB') if isinstance(text, dict) else None
            labels = []
            for state in states if isinstance(states, list) else ():
                labels.extend(s for s in (state if isinstance(state, list) else [state]) if isinstance(s, str))
            controls.append(dict(page=page, page_name=names.get(page, ''), object_id=str(identity), order=order, **details,
                                 type=typ, texts=labels, bounds=[geo[2:6]] if isinstance(geo, list)
                                 and len(geo)>=6 and all(type(v) in (int,float) for v in geo[2:6]) else []))
        if typ in PLACED_TYPES and isinstance(geo,list) and len(geo)==7 and geo[:2]==[0,0] and geo[6]==0 and all(type(v)is int for v in geo[2:6]):
            geometric_fields = ('x','y','width','height') if typ in WIDGET_TYPES else ('x','y')
            for index,field in enumerate(geometric_fields,2):
                add(field,('OBS','NOR',index),'integer',minimum=1 if index>=4 else -32768,maximum=8192 if index>=4 else 32768)
        ctp = value.get('CTP')
        if isinstance(ctp, dict):
            mode = ctp.get('MOD')
            stroke = ctp.get('WXI')
            if (typ == 54 and type(mode) is int and mode in geometry_types() and isinstance(stroke, list)
                    and len(stroke) == 4 and type(stroke[1]) is int and 1 <= stroke[1] <= 8
                    and type(stroke[2]) is int and stroke[2] == 1):
                add('outline_width', ('CTP','WXI',1), 'integer', minimum=1, maximum=8)
            if (typ == 34 and type(mode) is int and mode == 0 and type(ctp.get('NRE')) is int and ctp['NRE'] == 0 and ctp.get('STL') == []
                    and isinstance(ctp.get('STR'), str) and re.fullmatch('[A-Za-z0-9_-]{1,128}', ctp['STR'])):
                add('qr_string', ('CTP','STR'), 'text', max_length=len(ctp['STR']), pattern='[A-Za-z0-9_-]+')
        text=value.get('TEX')
        if typ in TEXT_TYPES and isinstance(text,dict) and isinstance(text.get('TCB'),list):
            if text.get('TFL') or text.get('UID'):
                excluded.append(dict(page=page,object_id=str(identity),reason='文字关联共享词库 TFL/UID；未开放联动写入'))
                continue
            for state,item in enumerate(text['TCB']):
                if isinstance(item,str):add(f'text:{state}:0',('TEX','TCB',state),'text',max_length=4096)
                elif isinstance(item,list):
                    for language,content in enumerate(item):
                        if isinstance(content,str):add(f'text:{state}:{language}',('TEX','TCB',state,language),'text',max_length=4096)
    return documents,fields,specs,excluded


def load_snapshot(source):
    path,raw=_read_source(source);_,_,cell=_package(raw);connection=_database(cell['data'])
    try:_,fields,_,excluded=_collect(connection, capture_spans=False)
    finally:connection.close()
    return dict(software_baseline=BASELINE,source_path=str(path),source_sha256=_sha(raw),storage_format='HMI02/SQLite',fields=fields,
                excluded=excluded,warnings=['可写项以本次工程字段为准，包括独立文字、普通元件位置、部分尺寸、几何图元实线宽度和固定二维码字符串。共享词库、矢量顶点、动作、地址和图片内容未开放。',
                                            '文字尺寸和 DIS 布局不自动重排；副本回读不代表厂家打开、编译或设备运行验证。'])


def read_controls(source, page=None, *, object_id=None, control_type=None):
    _, raw = _read_source(source)
    _, _, cell = _package(raw)
    connection = _database(cell['data'])
    controls = []
    try:
        _, fields, _, excluded = _collect(connection, controls, page, object_id=object_id,
                                           control_type=control_type, capture_spans=False)
    finally:
        connection.close()
    reasons = {(r['page'], r['object_id']): r['reason'] for r in excluded}
    for control in controls:
        reason = reasons.get((control['page'], control['object_id']))
        if reason:
            control['restriction'] = reason
    return _sha(raw), controls, fields


def _logical_snapshot(connection,replacements=None, additions=None):
    schema=list(connection.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))
    result={}
    for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cursor=connection.execute('SELECT * FROM "'+name.replace('"','""')+'"')
        columns=[c[0] for c in cursor.description];records=Counter()
        for row in chain(cursor, (additions or {}).get(name, ())):
            values=list(row)
            if replacements and name=='element_table':
                identity=values[columns.index('EID')]
                if identity in replacements:values[columns.index('EDA')]=replacements[identity]
            # Keep original SQLite scalars, including blobs. Only floats require a
            # tag to distinguish 1.0 from 1 and negative zero from positive zero.
            records[tuple((float,v.hex()) if type(v) is float else v for v in values)] += 1
        result[name]=(columns,records)
    return schema,result


def _destination(out):
    target=Path(out).absolute()
    for component in target.parts:
        if component in (target.anchor,'.','..'):continue
        if component.endswith((' ','.')) or any(ord(c)<32 for c in component) or ':' in component or any(c in component for c in '<>"|?*'):
            raise WriterError('副本路径含 Windows 非法名称或 ADS 路径')
        base=component.split('.',1)[0].strip().upper()
        if base in {'CON','PRN','AUX','NUL','CLOCK$','CONIN$','CONOUT$'} or re.fullmatch(r'(?:COM|LPT)[1-9]',base):raise WriterError('副本路径是保留设备名称')
    if target.suffix.lower()!='.hmi':raise WriterError('新副本必须使用 .hmi 后缀')
    return target


def _validate(record,value):
    if record['kind']=='integer':
        if type(value)is not int or not record['minimum']<=value<=record['maximum']:raise WriterError('几何字段必须是范围内整数')
    elif record['kind']=='text':
        if not isinstance(value,str) or len(value)>record['max_length'] or any((ord(c)<32 and c not in '\r\n\t') or 0xd800<=ord(c)<=0xdfff for c in value):raise WriterError('文字过长或包含无效控制字符')
        if 'pattern' in record and not re.fullmatch(record['pattern'], value):
            raise WriterError('文本不符合该字段允许的字符范围')
    else:raise WriterError('未知字段类型')


def save_copy(source,out,edits,expected_sha256):
    if not isinstance(expected_sha256,str) or not re.fullmatch('[0-9a-fA-F]{64}',expected_sha256):raise WriterError('必须提供读取时的源文件 SHA256')
    path,raw=_read_source(source);expected_sha256=expected_sha256.lower()
    if _sha(raw)!=expected_sha256:raise WriterError('源工程自读取后已变化，未生成副本')
    target=_destination(out)
    if os.path.normcase(str(target.resolve()))==os.path.normcase(str(path)):raise WriterError('只能新建副本，禁止写入源文件')
    if target.exists() or target.is_symlink():raise WriterError('目标已存在，不覆盖文件或链接')
    if not isinstance(edits,list) or not 1<=len(edits)<=10000:raise WriterError('编辑清单必须为 1～10000 项列表')
    header,entries,cell=_package(raw);connection=_database(cell['data'])
    try:
        additions = {}; new_controls = []; pages = []; references = []
        if any(isinstance(item, dict) and 'op' in item for item in edits):
            from creation import plan
            if any(isinstance(e,dict) and e.get('op')=='add_text' for e in edits):
                if not any(e['name']=='proInfo.txt' and e['data']==b'HTD_1004K98' for e in entries):
                    raise WriterError('独立文字只支持已核实的 HTD_1004K98 结构')
            additions, new_controls, pages, references = plan(connection, edits)
            edits = []
            documents = specs = {}
        else:
            ids = {e['object_id'] for e in edits if isinstance(e,dict) and isinstance(e.get('object_id'),str)}
            documents,_,specs,_=_collect(connection, edit_ids=ids)
        patches={};changed=[];seen=set()
        for edit in edits:
            required = {'page','object_id','field','expected','value'}
            if not isinstance(edit, dict) or set(edit) != required:
                raise WriterError('编辑项需要 page/object_id/field/expected/value，请从本次字段快照填写 expected 原值')
            if type(edit['page'])is not int or not isinstance(edit['object_id'],str) or not isinstance(edit['field'],str):raise WriterError('编辑引用类型错误')
            key=(edit['page'],edit['object_id'],edit['field'])
            if key in seen:raise WriterError('清单重复修改同一字段')
            seen.add(key)
            if key not in specs:raise WriterError('字段不在当前快照白名单中')
            identity,json_path,record=specs[key];_validate(record,edit['value'])
            if type(edit['expected']) is not type(record['value']) or edit['expected'] != record['value']:
                raise WriterError('字段旧值不匹配')
            patches.setdefault(identity,{})[json_path]=edit['value']
            changed.append(dict(page=edit['page'],object_id=edit['object_id'],field=edit['field'],before=record['value'],after=edit['value']))
        replacements={identity:documents[identity].replace(values) for identity,values in patches.items()}
        expected=_logical_snapshot(connection,replacements, additions)
        connection.execute('BEGIN')
        if additions:
            connection.executemany('INSERT INTO window_table(WNB,WTY,WDA) VALUES(?,?,?)', additions['window_table'])
            connection.executemany('INSERT INTO element_table(EID,EBN,ETY,BEW,EDA,PCN) VALUES(?,?,?,?,?,?)', additions['element_table'])
        for identity,value in replacements.items():
            if connection.execute('UPDATE element_table SET EDA=? WHERE EID=?',(value,identity)).rowcount!=1:raise WriterError('目标元件未唯一更新')
        connection.commit()
        if _logical_snapshot(connection)!=expected:raise WriterError('写入改变了白名单外的数据库内容')
        payload=connection.serialize()
    finally:connection.close()
    check=_database(payload)
    try:
        if _logical_snapshot(check)!=expected:raise WriterError('序列化数据库回读不一致')
    finally:check.close()
    output_header=bytearray(header);parts=[];offset=len(header)
    for entry in entries:
        data=payload if entry['name']=='Cell.db' else entry['data']
        struct.pack_into('>II',output_header,entry['record']+2,offset,len(data));parts.append(data);offset+=len(data)
    output=bytes(output_header)+b''.join(parts)
    if len(output)>MAX_SOURCE:raise WriterError('新副本超过 256MB')
    _,verified,_=_package(output)
    for before,after in zip(entries,verified):
        if before['name']!=after['name'] or before['kind']!=after['kind'] or before['name']!='Cell.db' and before['data']!=after['data']:raise WriterError('包内未知成员未保持一致')
    if _sha(path.read_bytes())!=expected_sha256:raise WriterError('源工程在生成期间已变化，未保存副本')
    target.parent.mkdir(parents=True,exist_ok=True);created=None;finished=False
    try:
        with target.open('xb') as stream:
            created=os.fstat(stream.fileno());stream.write(output);stream.flush();os.fsync(stream.fileno());finished=True
        if _sha(path.read_bytes())!=expected_sha256:raise WriterError('源工程在保存期间变化，撤回本次副本')
        if target.read_bytes()!=output:raise WriterError('磁盘副本回读不一致')
    except Exception:
        if created is not None:
            try:
                stat=target.stat()
                if (stat.st_dev,stat.st_ino)==(created.st_dev,created.st_ino):
                    data=target.read_bytes()
                    if data==output or not finished and output.startswith(data):target.unlink()
            except OSError:pass
        raise
    return dict(software_baseline=BASELINE,source_path=str(path),source_sha256=expected_sha256,output_path=str(target.resolve()),output_sha256=_sha(output),
                changed=changed,created=new_controls,created_pages=pages,references=references,source_unchanged=True,verified_database=True,verified_other_members=True,
                vendor_open_verified=False,compile_verified=False,device_run_verified=False)
