"""HC Touch VPro control names, addresses and read-only candidate selection."""
import json
from functools import lru_cache
from pathlib import Path
import sqlite3
from contextlib import closing

BASELINE = 'HC Touch VPro 1.3.68'

# These configuration records have their own table IDs, independent of window element IDs.
SETTING_TABLES = {
    'HMI型号': ('Cell.db', 'hmi_table', 'HTY'),
    '打印机型号': ('Cell.db', 'hmi_table', 'HPT'),
    'PLC控制': ('Cell.db', 'plccontrol_table', 'EID'),
    '动作触发(背景)': ('Cell.db', 'actionWin_table', 'EID'),
    '资料传输(背景)': ('Cell.db', 'wholepara_table', 'RBA'),
    '操作记录设置': ('Cell.db', 'wholepara_table', 'OPA'),
    '排程': ('Cell.db', 'schedule_table', 'EID'),
    '触发条件': ('Cell.db', 'trigger_table', 'EID'),
    '资料取样': ('Cell.db', 'history_table', 'EID'),
    '事件登录': ('Cell.db', 'event_table', 'EID'),
    '导入/导出': ('Cell.db', 'inputImport_table', 'EID'),
    '配方数据库': ('recipe.db', 'recipeInfo_table', 'ItemIndex'),
}


def locate_setting(source, name, record_id=None):
    result = _setting_records(source, name)
    if record_id is None:
        return result
    records = [r for r in result['records'] if str(r['record_id']) == str(record_id)]
    if len(records) > 1:
        raise ValueError('同一设置表有多个相同记录号，无法唯一定位。')
    return dict(result, records=records, match_count=len(records))


def _setting_records(source, name):
    from reader import decode
    from writer import _package, _read_source, _read_value, _sha
    key = name.strip()
    if key and key not in SETTING_TABLES:
        matches = guide(key)['entries']
        if len(matches) != 1:
            raise ValueError('设置名称匹配多项，请指定完整名称。')
        key = matches[0]['name']
    if key not in SETTING_TABLES:
        raise ValueError(f'{name} 尚无已验证的工程设置表。')
    member, table, identifier = SETTING_TABLES[key]
    _, raw = _read_source(source)
    _, entries, _ = _package(raw)
    payload = next((e['data'] for e in entries if e['name'] == member), None)
    result = dict(software=BASELINE, source_sha256=_sha(raw), setting=key, member=member,
                  table=table, table_present=False, match_count=0, records=[])
    if payload is None:
        return result
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(payload)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        if not any(r[1] == table and r[2] == 'table' for r in db.execute('PRAGMA main.table_list')):
            return result
        result['table_present'] = True
        if table == 'hmi_table':
            rows = db.execute('SELECT rowid, HTY, HMI FROM hmi_table').fetchall()
            if len(rows) != 1:
                raise ValueError('HMI 属性记录数不符合已核实布局')
            rowid, model, raw_settings = rows[0]
            if identifier == 'HTY':
                if not isinstance(model, str) or not model.strip():
                    raise ValueError('HMI 型号字段不符合已核实布局')
                properties = {'HTY': model}
                result['column'] = 'HTY'
            else:
                settings = _read_value(raw_settings)
                if not isinstance(settings, dict) or not isinstance(settings.get('HPT'), str):
                    raise ValueError('缺少已核实的打印机型号字段')
                properties = {'HPT': settings['HPT']}
                config = settings.get('HPR')
                if isinstance(config, dict):
                    properties['HPR'] = {k: config[k] for k in ('HCN', 'HBR')
                                         if type(config.get(k)) in (int, str)}
                result['column'] = 'HMI'
            result['identifier'] = 'rowid'
            result['records'] = [{'record_id': rowid, 'properties': properties}]
            result['match_count'] = 1
            return result
        if table == 'wholepara_table':
            # Only consult the individually calibrated setting column. Other project parameters are unrelated.
            rows = db.execute(f'SELECT rowid, "{identifier}" FROM "{table}"').fetchall()
            if len(rows) != 1:
                raise ValueError('工程全局参数行数不符合已核实布局')
            result['storage_rowid'] = rows[0][0]
            items = decode(rows[0][1])
            if not isinstance(items, list):
                raise ValueError('工程设置字段不是已核实的数组布局')
            result['column'] = identifier
            if identifier == 'OPA':
                if len(items) < 2 or type(items[0]) is not int or items[0] not in (0,1):
                    raise ValueError('操作记录启用字段不符合已核实布局')
                result['enabled'] = bool(items[0])
                if result['enabled']:
                    result['records'] = [{'record_id':'OPA','properties':{'enabled':True,
                                          'maximum_records':items[1], 'saved_values':items}}]
            else:
                result['records'] = [{'record_id':i,'properties':{'saved_values':v}}
                                     for i,v in enumerate(items,1)]
            result['match_count'] = len(result['records'])
            return result
        cursor = db.execute(f'SELECT * FROM "{table}" ORDER BY "{identifier}"')
        names = [column[0] for column in cursor.description]
        if identifier not in names:
            raise ValueError(f'{member}/{table} 记录编号列不符合 1.3.68 已核实布局')
        for row in cursor:
            values = dict(zip(names, row))
            result['records'].append({'record_id': values[identifier], 'properties': decode(values)})
    result['match_count'] = len(result['records'])
    return result


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).with_name('控件用法.json')
    return json.loads(path.read_text(encoding='utf-8'))


def guide(query):
    data = catalog()
    cards = data['entries']
    supplement = data['manual_supplement']
    properties = data.get('project_properties', [])
    term = query.strip().casefold()
    if not term:
        return {'software': BASELINE, 'count': len(cards),
                'project_properties': [card['name'] for card in properties], 'manual_supplement': [
            {k: c[k] for k in ('name', 'entry', 'kind')} for c in supplement], 'entries': [
            {k: card[k] for k in ('name', 'entry', 'kind')} for card in cards]}
    hits = [card for card in [*cards, *supplement, *properties] if term in {
        v.casefold() for v in [card['name'], *card['aliases']]}]
    if not hits:
        raise ValueError(f'控件目录无此名称：{query}。用 --guide 列出软件中的名称。')
    return {'software': BASELINE, 'count': len(hits), 'entries': hits}


@lru_cache(maxsize=1)
def individual_types():
    return {card['ety']: card for card in catalog()['entries']
            if card['ety'] is not None and card['ety'] != 54 and 'shared_type_name' not in card}


@lru_cache(maxsize=1)
def geometry_types():
    return {card['geometry_mode']: card for card in catalog()['entries'] if 'geometry_mode' in card}


def identity_fields(typ, properties, data):
    ctp = data.get('CTP')
    ctp = ctp if isinstance(ctp, dict) else {}
    mode = ctp.get('MOD')
    card = geometry_types().get(mode, {}) if typ == 54 and type(mode) is int else individual_types().get(typ, {})
    index = properties.get('ESI')
    prefix = card.get('id_prefix')
    if typ in (15, 16):
        prefix = {0: 'ND', 1: 'NE'}.get(ctp.get('IEF')) if typ == 15 else {0: 'AD', 1: 'AE'}.get(ctp.get('IEF'))
    name = f'{prefix}_{index}' if prefix and type(index) is int and index >= 0 else None
    return {'type_name': card.get('name', '几何图形' if typ == 54 else None),
            'object_name': name, 'name': name or '', 'index': index,
            'name_source': ('对象树实样及 PCN.ESI' if typ in (1, 2, 8, 11, 18, 30, 34, 36, 49, 54, 55, 56) or
                            (typ in (15, 16) and ctp.get('IEF') == 0) else
                            '厂家元件 ID 对应表及 PCN.ESI') if name else None}


def inspect_control(typ, properties, data, locations):
    from reader import binding
    result = identity_fields(typ, properties, data)
    ctp = data.get('CTP')
    ctp = ctp if isinstance(ctp, dict) else {}
    result['bindings'] = []
    for key, role in [('RED', '读取'), ('WRI', '写入')]:
        resolved = binding(ctp.get(key), locations, role)
        if resolved:
            result['bindings'].append({k: v for k, v in resolved.items() if k != 'raw'})
    saved = properties.get('PBS')
    result['stored_state'] = saved.get('STV') if isinstance(saved, dict) else None
    if typ in (15, 16):
        result['input_enabled'] = ctp.get('IEF')
    result['switch_to'] = ctp.get('FBN') if typ == 11 and ctp.get('FFF') == 0 and type(ctp.get('FBN')) is int else None
    return result


def locate(source, query='', *, page=None, point=None, switch=None, object_id=None):
    from writer import read_controls
    label = query.strip().casefold()
    control_type = 11 if switch is not None else None
    if label:
        data = catalog()
        found = next((card for card in [*data['entries'], *data['manual_supplement']]
                      if label in {n.casefold() for n in (card['name'], *card['aliases'])}), None)
        if found:
            if found['ety'] is None:
                raise ValueError(f"{found['name']} 未建立唯一对象类型对应。请用 --guide 查看字段依据，以 --page、--at 或 --object-id 筛选。")
            control_type = found['ety']
            label = found.get('shared_type_name', found['name']).casefold()
    digest, candidates, fields = read_controls(source, page, object_id=object_id,
                                               control_type=control_type)
    result = []
    by_target = {}
    for field in fields:
        by_target.setdefault((field['page'], field['object_id']), []).append(field)
    for control in candidates:
        if label and label not in {(control[k] or '').casefold() for k in ('object_name', 'type_name')} and not (
                label == '几何图形' and control.get('type') == 54):
            continue
        if query.strip() in ('数值输入', '字符输入', '数值显示', '字符显示'):
            if control['input_enabled'] != int(query.strip().endswith('输入')):
                continue
        if object_id is not None and control['object_id'] != object_id:
            continue
        if switch is not None and control['switch_to'] != switch:
            continue
        if point is not None:
            px, py = point
            if not any(x <= px < x+w and y <= py < y+h for x, y, w, h in control['bounds']):
                continue
        result.append(dict(control, writable_fields=by_target.get((control['page'], control['object_id']), [])))
    return {'software': BASELINE, 'source_sha256': digest, 'match_count': len(result), 'candidates': result}
