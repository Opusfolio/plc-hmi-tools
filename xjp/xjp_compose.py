"""Append native controls from immutable, typed project templates. No .NET execution."""
from copy import deepcopy
import json
from pathlib import Path
import re
from zipfile import ZipInfo

import xjp_writer as w
from control_text import caption_records, library_index, items
from xjp_writer import WriterError

MODELS = json.loads(Path(__file__).with_name('native_templates.json').read_text('utf8'))
SHAPE_KEYS = set('''$type FillColor IsVisible ShapeType Order SupportResType CtrlIdx IsInDeepCopy
 IsFix IsHide IsNeedCompile IsPublic PublicId CallShapeName DrawAction isUpdateProperty Property'''.split())
ADDRESS = 'DevId DBId StaNo RegType Addr Addr2 Count DataType DataFmt LHBytes IsBool'.split()
SWITCH = 'Hmi.Units.Component.FunctionKey.SwitchScreenKeyFunc'
COIL = 'Hmi.Units.Component.FunctionKey.SetCoilKeyFunc'


def check(ok, reason):
    if not ok:
        raise WriterError(reason)


def keys(obj, required, optional=''):
    check(type(obj) is dict and set(required.split()) <= obj.keys() <= set((required+' '+optional).split()),
          '清单存在未支持的参数或缺少必填项: '+required)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def nodes(obj, path=()):
    if isinstance(obj, dict):
        yield path, obj
        for k, v in obj.items():
            yield from nodes(v, path+(k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from nodes(v, path+(i,))


def integer(n, low=0, high=65535):
    return type(n) is int and low <= n <= high


def text(value):
    w._validate(dict(kind='text', max_length=4096), value)
    return value


def local_text(values):
    return dict(Count=len(values), IsTextVisble=True, DefaultText=values, ManualTxts=values.copy(),
                TableNo=-1, RowNo=-1, TextName='', TableName='', LabelName='', LabelStatusNo=0,
                LabelStatusLangNo=0, Id=-1, MutiRes=None)


def color(value):
    w._validate(dict(kind='color'), value)
    return int.from_bytes(bytes.fromhex(value[1:]), 'little')


def expected(edit, old):
    keys(edit, 'expected value')
    check(encode(edit['expected']) == encode(old), 'expected 与原生模板的原值或类型不符')
    return edit['value']


def transform(prop, edits, typ, screens):
    check(type(edits) is dict, 'set 必须为字段字典')
    for field, change in edits.items():
        if field == 'texts':
            txt = prop['Txt']
            values = expected(change, txt['DefaultText'])
            check(type(values) is list and len(values) == len(txt['DefaultText']) == txt['Count']
                  and not txt.get('MutiRes'), '文字状态数不符或有多资源')
            prop['Txt'] = local_text([text(s) for s in values])
        elif field in ('fill_color','border_color','border_width') and typ == 'GRectangleControl':
            if field == 'fill_color':
                fill = prop['Fill']
                value = color(expected(change, fill['BackColor']))
                fill.update(UseFillin=True, BackColor=value, EndColor=value, Gradient=0, FillStyle=0)
            elif field == 'border_color':
                prop['Line']['Color'] = color(expected(change, prop['Line']['Color']))
                prop['UseLine'] = True
            else:
                weight = expected(change, prop['Line']['Weight'])
                check(integer(weight, 1, 8), '线宽须为 1～8')
                prop['Line']['Weight'] = weight
                prop['UseLine'] = True
        elif re.fullmatch('target_page:(PressStates|ReleaseStates):[0-9]+',field) and typ == 'FunctionKeyControl':
            _, event, i = field.split(':')
            action = prop[event][int(i)]
            check(action['$type'] == SWITCH and action['WinNo'] in screens, '仅支持已有直接切页动作')
            value = expected(change, action['WinNo'])
            check(integer(value) and value in screens, '无效的切页目标')
            action['WinNo'] = value
        elif re.fullmatch('(font_size|font_color|text_align|font_name):[0-9]+',field):
            key, idx = field.split(':'); i = int(idx)
            if typ == 'MultiPilotLampControl':
                css = (prop['StateConds']+[prop['ErrState']])[i]['Css']
            elif 'Csses' in prop:
                css = prop['Csses'][i]
            else:
                css = prop.get('Css', prop.get('TextStyle'))
                if isinstance(css,list):
                    css = css[i]
                else:
                    check(i == 0, '样式下标无效')
            node = css['Fonts'] if key.startswith('font_') and key != 'font_color' else css
            name = {'font_size':'Size','font_color':'Colors','text_align':'Align','font_name':'Name'}[key]
            value = expected(change, node[name])
            if key == 'font_size':
                check(w._number(value,1,256), '字号越界')
                if 'MaxSize' in node:
                    node['MaxSize'] = value
            elif key == 'text_align':
                check(integer(value) and value in w.ALIGNMENTS, '对齐枚举无效')
            elif key == 'font_color':
                value = color(value)
            else:
                check(value in ('微软雅黑','宋体','Arial','Arial Unicode MS'), '未核对的字体')
            node[name] = value
            css['MutiStyles'] = None
        else:
            raise WriterError('不支持的新增配置: '+str(field))


def resolve_label(selector, pid, original, cache):
    """Select the entire verified behavior, not just an address or a caption."""
    keys(selector,'type expected role label')
    role, typ, label = selector['role'], selector['type'], selector['label']
    check(pid in original and role in ('read','write','status') and type(label) is str and label,
          '标签只能选取源工程同页已配置的动作或变量')
    if pid not in cache:
        index = {}
        for i, s in enumerate(original[pid]['shapes']):
            p = s.get('Property',{})
            kind = s['$type'].split('.')[-1]
            candidates = [('read',p.get('ReadVar')), ('write',p.get('WriteVar')), ('status',p.get('StatusVar'))]
            for event in ('PressStates','ReleaseStates'):
                candidates += [('write',a.get('WriteVarIdRef')) for a in p.get(event,[]) if a.get('$type')==COIL]
            for purpose, r in candidates:
                key = ((r or {}).get('VarInfo') or {}).get('UsedLabelName')
                if key:
                    index.setdefault((kind,purpose,key,p['CtrlName']),set()).add(i)
        cache[pid] = index
    matches = cache[pid].get((typ,role,label,selector['expected']),set())
    check(len(matches)==1,'本页标签、角色、类型及预期对象名称没有唯一匹配')
    return dict(page=pid,object_id=str(next(iter(matches))),type=typ,expected=selector['expected'])


def template(ref, source):
    keys(ref,'page object_id expected type')
    pid, index, typ = ref['page'], ref['object_id'], ref['type']
    check(integer(pid) and pid in source and type(index) is str and re.fullmatch('0|[1-9][0-9]{0,4}',index),
          '模板必须是源工程用户页顶层对象')
    shape = source[pid]['shapes'][int(index)]
    model = MODELS.get(typ)
    p = shape['Property']
    check(model and shape['$type'] == model['shape'] and p['$type'] == model['property']
          and p['CtrlName'] == ref['expected'] and ref['expected'] and p['WinNo'] == pid,
          '模板类型、名称或画面归属不匹配')
    extra = {'dir','FluidLimit'} if typ == 'FluidControl' else set()
    check(not (shape.keys()-SHAPE_KEYS-extra) and not (p.keys()-set(model['keys'].split())), '模板含未知属性或依赖')
    check(not any(shape.get(k) for k in ('IsPublic','CallShapeName','DrawAction','IsInDeepCopy'))
          and shape.get('PublicId',-1) == -1 and not any(p.get(k) for k in
          ('RotateAngle','MirrorState','RotateCenter','AttachPointList','ApCalculatorList','Points','PtSE',
           'SoundPath','PressFuncs','ReleaseFuncs','IsRecord','IsAllowOperate')), '模板依赖公共控件、操作或复杂几何')
    return deepcopy(shape)


def validate_actions(p, typ, screens):
    actions = []
    if typ == 'FunctionKeyControl':
        check(p.get('KeyRes',{}).get('BindingKey',-1) == -1, '禁止复制快捷键')
        for event in ('PressStates','ReleaseStates'):
            for a in p[event]:
                common = '$type Name Func PermRange PromptNoPerm '
                check(type(a['PromptNoPerm']) is bool and integer(a['PermRange'],0,0)
                      and type(a['Func']) is int, '动作权限或提示类型未核实')
                if a['$type'] == SWITCH:
                    keys(a, common+'Action WinNo PswUsed')
                    check(a['Name'] == 'SwitchScreen' and a['Func'] == 4 and integer(a['Action']) and a['Action'] == 2
                          and a['PswUsed'] is False and integer(a['WinNo']) and a['WinNo'] in screens,
                          '不支持相对、加密或无效切页')
                    actions.append(dict(event=event, target=a['WinNo']))
                else:
                    keys(a, common+'Opt WriteVarIdRef')
                    info = a['WriteVarIdRef']['VarInfo']
                    check(a['$type'] == COIL and a['Name'] == 'SetCoil' and a['Func'] == 0
                          and integer(a['Opt'],0,2) and isinstance(info,dict) and integer(info['DataType'],1,2),
                          '仅支持直接切页或已核实的线圈动作')
                    actions.append(dict(event=event, coil=a['Opt']))
    return actions


def dependencies(shape, ref, page, name, ctrl_idx, context, library, payloads, approved, vids):
    p = shape['Property']; typ = ref['type']
    refs = []
    # A shared row/status also indexes (page, CtrlName) in Context. Never leave
    # a forward-only reference or extend the source library on behalf of a copy.
    for path, entry in nodes(p):
        if 'DefaultText' in entry:
            check(entry.get('TableNo',-1)==-1 and entry.get('RowNo',-1)==-1
                  and entry.get('Id',-1)==-1 and not entry.get('LabelName')
                  and not entry.get('MutiRes') and not entry.get('TextName') and not entry.get('TableName'),
                  '共享文字不得隐式复制；仅支持通过 set.texts 明确将新对象全部状态独立化')
    pv = context.get('PortVarsInfo',{})
    writes = set()
    if typ == 'KeypadControl':
        check(p['WriteVar']['VarInfo'] and integer(p['Action'],0,3), '按键写入依赖未核实')
    if typ in ('DigitalControl','ChineseControl'):
        enable = p['AllowInput'] if typ == 'DigitalControl' else p['IsAllowInput']
        check(type(enable) is bool and p['ReadVar']['VarInfo'] and (enable or p['WriteVar']['VarInfo'] is None),
              '输入状态或读写变量不一致')
    if typ == 'PilotLampCommonControl':
        check(p['StatusVar']['VarInfo'] and p['IsAllowOperate'] is False, '指示灯须为已绑定的只读状态')
    if (typ == 'DigitalControl' and p['AllowInput']) or (typ == 'ChineseControl' and p['IsAllowInput']):
        check(not p.get('IsRwDiff') and p['WriteVar']['VarInfo'] and p['ReadVar']['VarInfo'] == p['WriteVar']['VarInfo']
              and 'PageScreens/'+str(p['KeyMethod']['KeypadRes']['KeyPadIdx']) in payloads, '输入键盘缺失或读写地址不同')
    for path,node in nodes(p):
        if 'KeyVal' in node:
            item = node.get('Item')
            if item is None:
                check(not node['KeyVal'], '资源引用缺失')
            else:
                check(item.get('Key') == node['KeyVal'] and item.get('IsShare') is False
                      and integer(item.get('RefCount'),0,0) and not item.get('FileHash')
                      and item.get('$type') == 'Hmi.Project.Units.Resource.CustomDrawingResourceItem',
                      '仅支持内嵌非共享、无文件引用且引用计数为 0 的自绘资源')
                refs.append(dict(resource=node['KeyVal'], hash=item.get('FileHash')))
        if 'CtrlIdx' in node or node.get('CtrlName') and path:
            check('Addr' in node and 'DevId' in node and node['CtrlIdx'] == shape['CtrlIdx']
                  and node['CtrlName'] == p['CtrlName'], '未知嵌套控件引用')
            node.update(CtrlName=name,CtrlIdx=ctrl_idx)
        if 'VarInfo' not in node:
            continue
        v = node['VarInfo']; vid = node['VarID']
        check(not node.get('UsedCtrlName') and node.get('UsedWindowNumber',-1) == -1, '不支持跨对象变量引用')
        if v is None:
            check(vid['IsNull'] is True, '变量记录缺失')
            continue
        check(page == ref['page'] and vid['IsNull'] is False and integer(vid['VID']) and
              vid['VID'] in vids, '变量只能复用本页已登记 VID')
        check(v['CtrlName'] == p['CtrlName'] and v['CtrlIdx'] == shape['CtrlIdx'] and v['OffsetVarID']['IsNull'] is True
              and not v.get('OffsetDataVar') and not v.get('HasLabelReplaced') and v.get('OffSetLevel',-1) == -1
              and v.get('OffsetLevel',-1) == -1 and not v.get('UsedWinNo'), '变量归属、偏移或标签替换不受支持')
        check(all(type(v.get(k)) is int for k in ADDRESS[:-1]) and type(v['IsBool']) is bool
              and v['Count']>0 and v['Addr']>=0 and v['Addr2']==-1, '变量地址、长度或类型未核实')
        label = v.get('UsedLabelName')
        if label:
            mapped = pv['UserDefineDatavarLabels'][label]['DataVar']
            check(all(encode(v[k]) == encode(mapped[k]) for k in ADDRESS), '项目标签和原生地址不一致')
        else:
            check(v.get('UsedLabelType') == 0 and not v.get('LabelType'), '未知标签类型')
        writing = path[-1] in ('WriteVar','WriteVarIdRef')
        if writing:
            check(label and typ in ('FunctionKeyControl','DigitalControl','KeypadControl','ChineseControl'), '不支持该写入变量')
            writes.add(label)
        else:
            check(path[-1] in ('ReadVar','StatusVar','EnableVID','ShowVID','ReadVarRef','DataCtlSign')
                  or len(path)>1 and path[-2]=='ReadVarRefs', '未核实的变量角色')
        refs.append(dict(path=list(path), label=label, vid=vid['VID'], write=writing, **{k:v[k] for k in ADDRESS}))
    check(type(approved) is list and all(type(x) is str for x in approved) and set(approved) == writes,
          'allow_writes 须与模板实际写入的完整标签集合一致')
    return refs


def origin(page):
    xy = w._pair(page['pageConfig']['cfg']['CtxLocation'])
    check(xy and all(x.is_integer() for x in xy), '未知画布原点')
    return tuple(map(int,xy))


def bounds(shape, page):
    p = shape['Property']; ox,oy = origin(page)
    return [p['X']-ox,p['Y']-oy,p['Width'],p['Height']]


class PageIndex:
    """Index original objects once. Public layers participate in collision checks only."""
    def __init__(self, page, pages, context):
        pid = page['WinId']
        check(not page.get('UsedTopWinIds') and not page.get('UsedBtmWinIds'), '不向多页共用层直接追加控件')
        pool = context.get('PortVarsInfo',{}).get('WinVarsDic',{}).get(str(pid),{})
        vids = list(items(pool.get('DataVarIds')))
        for frame in items(pool.get('FrameInfos')):
            vids.extend(items(frame.get('DataVarIds')))
        self.vids = {v['VID'] for v in vids if v.get('IsNull') is False and integer(v['VID'])}
        self.boxes = []
        self.names = set()
        ids,orders = set(),set()
        for s in page['shapes']:
            check(integer(s['CtrlIdx'],0,2**31-1) and integer(s['Order']), '无效的原始控件编号或层序')
            self.names.add(s['Property']['CtrlName'].casefold())
            ids.add(s['CtrlIdx']); orders.add(s['Order'])
        check(len(self.names)==len(ids)==len(orders)==len(page['shapes']), '目标页原有标识重复')
        self.seq = max((v & 65535 for v in ids), default=-1)+1
        self.order = max(orders,default=-1)+1
        self.add_boxes(page,'')
        for field,reverse in [('TopWinId','UsedTopWinIds'),('BottomWinId','UsedBtmWinIds')]:
            layer = page['Tempelement'][field]
            if not layer:
                continue
            check(integer(layer) and layer in pages and layer!=pid and pid in pages[layer][reverse]
                  and not any(pages[layer]['Tempelement'].values()) and pages[layer]['Size']==page['Size'],
                  '公共层依赖缺失、嵌套或反向引用不符')
            self.add_boxes(pages[layer],f'{layer}:')

    def add_boxes(self, page, prefix):
        for i,s in enumerate(page['shapes']):
            p = s.get('Property',{})
            uncertain = s.get('shapes') or p.get('RotateAngle') or p.get('MirrorState') or 'X' not in p
            self.boxes.append((prefix+str(i), None if uncertain else bounds(s,page)))

    def allocate(self, pid, typ, item):
        prefix = MODELS[typ]['prefix']
        while (prefix+str(self.seq)).casefold() in self.names:
            self.seq += 1
        name = item.get('name',prefix+str(self.seq))
        check(integer(self.seq) and integer(self.order) and type(name) is str
              and re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,30}',name) and name.casefold() not in self.names,
              '重名、名称非法或编号耗尽')
        self.names.add(name.casefold())
        idx, order = (pid<<16)|self.seq, self.order
        self.seq += 1
        self.order += 1
        return name, idx, order


def place(shape, box, page, typ, allow, index):
    p = shape['Property']; x,y,width,height = box; ox,oy = origin(page)
    check(min(x,y)>=0 and width>0 and height>0 and x+width<=page['Size']['W'] and y+height<=page['Size']['H'], '控件越界')
    check(w._pair(p['Position']) == [p['X'],p['Y']] and w._pair(p['Size']) == [p['Width'],p['Height']], '模板重复坐标不一致')
    if [width,height] != [p['Width'],p['Height']]:
        check(typ in ('GRectangleControl','StaticStringControl','FunctionKeyControl','DigitalControl','PilotLampCommonControl'), '该类型仅允许保留模板尺寸')
        check(not p.get('IsOnlySquare') and p.get('CirDiameter',0) <= min(width,height), '固定比例或圆角越界')
        for length,lo,hi in zip((width,height),w._pair(p['MinSize']),w._pair(p['MaxSize'])):
            check(length >= lo and (not hi or length <= hi), '模板尺寸限制')
    check(type(allow) is bool, 'allow_overlap 必须为布尔值')
    hits = []
    for ident,other in index.boxes:
        if other is None:
            check(allow,'复杂对象范围未知，须显式允许叠放'); hits.append(ident); continue
        a,b,c,d = other
        if x<a+c and y<b+d and x+width>a and y+height>b:
            hits.append(ident)
    index.boxes.append((str(len(page['shapes'])),box))
    check(not hits or allow, '控件重叠，须显式 allow_overlap=true: '+','.join(hits))
    for path,value in w._geometry(p,(),(ox,oy),dict(zip(('x','y','width','height'),box))).items():
        p[path[0]] = value
    return hits


def grid(item):
    box = item['bounds']
    check(type(box) is list and len(box)==4 and all(integer(x) for x in box), 'bounds 须为四个非负整数')
    g = item.get('grid',dict(rows=1,columns=1,dx=0,dy=0))
    keys(g,'rows columns dx dy')
    check(all(integer(x) for x in g.values()) and 1<=g['rows']*g['columns']<=1000, '网格尺寸无效')
    for row in range(g['rows']):
        for col in range(g['columns']):
            yield [box[0]+col*g['dx'],box[1]+row*g['dy'],*box[2:]]


def append_bytes(raw, additions):
    doc = w.JsonDocument(raw)
    end = doc.spans[('shapes',)][1]-1
    insert = (',' if doc.value['shapes'] else '')+','.join(map(encode, additions))
    return (b'\xef\xbb\xbf' if doc.bom else b'')+(doc.text[:end]+insert+doc.text[end:]).encode('utf8')


def reverse_index(context, docs):
    """Reserve even stale names: an append must never capture an orphaned reverse link."""
    from collections import defaultdict
    taken = defaultdict(set)
    def reserve(mapping):
        check(isinstance(mapping,dict), '无法辨识的反向登记表')
        for key, names in mapping.items():
            if key=='$type':
                continue
            check(key.isdecimal() and isinstance(names, (dict,list)), '无法辨识的引用页或名称集合')
            taken[int(key)].update(n.casefold() for n in items(names) if isinstance(n,str))
    for d in docs.values():
        reserve(d.get('UsedCtrls',{}))
    tables = context.get('DataTables',{})
    for section in ('StrLabelDT','StrStatusDT'):
        for _, entry in nodes(tables.get(section,{})):
            for field in ('UsedCtrls','LostUsedCtrls'):
                if field in entry:
                    reserve(entry[field])
    return taken


def register_navigation(actions, source_actions, ref, pid, name, pages, original, context):
    for action, before in zip(actions, source_actions):
        if 'target' not in action:
            continue
        target = action['target']
        if not ref.get('created'):
            links = original[before['target']].get('UsedCtrls',{})
            check(str(ref['page']) not in links, '模板切页涉及已登记的来源页，禁止复制其反向依赖')
        if target in original:
            check(not ref.get('created') and str(pid) not in original[target].get('UsedCtrls',{}),
                  '不得向既有页引入未证实的切页反向依赖；请选择未登记来源模板或新建目标页')
            action['reverse_warning'] = '沿用未登记来源，既有目标页 UsedCtrls 未改；未验证厂家重建反向索引'
        else:
            check(context.get('Ver')==3 and context['Info']['FmtVer']==20401, '不支持该版本切页反向登记')
            links = pages[target].setdefault('UsedCtrls',{}).setdefault(str(pid),[])
            if name not in links:
                links.append(name)
            action['reverse_registered'] = True
    return actions


def compose(source, out, manifest, sha):
    path, raw = w._read_source(source)
    check(type(sha) is str and sha.lower() == w._sha(raw), '源 SHA256 不符')
    target = w._destination(out)
    check(target.resolve()!=path and not target.exists() and not target.is_symlink(), '只允许全新副本')
    keys(manifest,'','pages controls')
    plans = manifest.get('pages',[]); controls = manifest.get('controls',[])
    check(type(plans) is list and type(controls) is list and len(plans)<=100 and (plans or controls), '需要画面或控件清单')
    entries,payloads,comment = w._archive(raw)
    canonical,screens,docs = w._page_index(payloads,None)
    original = {n:docs[f'PageScreens/{n}'] for n in screens}
    pages = dict(original); changed = []; dirty = set(); new = []
    context = json.loads(payloads['ContextGroup/Context'], object_pairs_hook=w._unique_keys)
    library = library_index(payloads)
    batch = []
    reverse_names = reverse_index(context, docs)
    occupied = canonical | {doc['WinId'] for doc in docs.values()} | set(reverse_names)
    occupied.update(int(k) for k in context.get('PortVarsInfo',{}).get('WinVarsDic',{}) if k.isdecimal())
    occupied.update(int(k.split('/')[-1]) for k in payloads if re.fullmatch(r'PageScreens/[0-9]+',k))
    reserved = {p['page'] for p in plans if type(p) is dict and integer(p.get('page'))}
    for plan in plans:
        keys(plan,'name from_page expected mode','page')
        pid = plan.get('page') if 'page' in plan else next((n for n in range(1,20000) if n not in occupied and n not in reserved),None)
        src,title = plan['from_page'],text(plan['name'])
        check(integer(pid,1,19999) and pid not in occupied and pid not in screens
              and integer(src) and src in original and plan['mode'] in ('blank','copy'), '新页编号冲突或来源无效')
        base = original[src]
        check(plan['expected'] == base['WinName'] and title.strip() and len(title)<=40 and not any(c in title for c in '\r\n\t[]')
              and all(re.sub(r'^\[\d+\]','',s).casefold()!=title.casefold() for s in screens.values()), '画面名重复或模板页名称不符')
        check(not any(base['Tempelement'].values()) and not base.get('UsedTopWinIds') and not base.get('UsedBtmWinIds')
              and not base.get('UsedCtrls'), '不支持带公共层或反向引用的模板页')
        doc = deepcopy(base);doc.update(WinId=pid,WinName=f'[{pid:05d}]'+title,NameText=local_text([title]),shapes=[])
        occupied.add(pid)
        screens[pid] = doc['WinName'];pages[pid]=doc;dirty.add(pid);new.append(pid)
        if plan['mode']=='copy':
            for i,s in enumerate(base['shapes']):
                ref = dict(page=src,object_id=str(i),expected=s['Property']['CtrlName'],type=s['$type'].split('.')[-1])
                batch.append(dict(page=pid,template=ref,bounds=bounds(s,base),allow_overlap=True))
    batch.extend(controls)
    indices, labels = {}, {}
    new_names = {screens[n][7:]:n for n in new}
    for item in batch:
        keys(item,'bounds','page new_page template create by_label allow_overlap grid set name allow_writes style_from layout_only')
        check(('page' in item) != ('new_page' in item),'目标须为 page 页号或 new_page 新画面名')
        pid = item['page'] if 'page' in item else new_names.get(item['new_page'])
        check(integer(pid) and pid in pages, '目标不是有效用户画面')
        check(len({'template','by_label','create'} & item.keys())==1,'template、create、by_label 必须三选一')
        if pid not in dirty:
            pages[pid] = deepcopy(original[pid]);dirty.add(pid)
        page = pages[pid]
        if 'create' in item:
            from xjp_primitives import primitive
            base = primitive(item['create'],pid,context)
            ref = dict(type=item['create']['type'],page=pid,created=True)
        else:
            ref = item['template'] if 'template' in item else resolve_label(item['by_label'],pid,original,labels)
            base = template(ref,original)
        typ = ref['type']
        fingerprint = MODELS[typ].get('layout_sha256')
        check(item.get('layout_only',False) is bool(fingerprint), '空配置模型须显式 layout_only=true，不能用作功能组态')
        if fingerprint:
            fixed = {k:v for k,v in base['Property'].items() if k not in
                     ('CtrlName','WinNo','Position','X','Y','OutRectX','OutRectY')}
            digest = w._sha(json.dumps(fixed,sort_keys=True,separators=(',',':')).encode())
            check(digest == fingerprint and not item.get('set'), '仅允许已核实的原生空配置布局，不能更改功能依赖')
        if 'style_from' in item:
            style = template(item['style_from'],original)['Property']
            check(typ == item['style_from']['type'] == 'FunctionKeyControl', '样式仅限同类型功能键')
            for key in ('Csses','Keys'):
                check(len(style[key]) == len(base['Property'][key]), '状态数不一致')
                base['Property'][key] = style[key]
        source_actions = validate_actions(base['Property'],typ,screens)
        detached = []
        for caption in caption_records(base['Property'],library):
            if 'library_ref' in caption:
                check(caption.get('state_languages'), '模板文字库引用缺失或重复')
                check(caption['path']==['Txt'] and 'texts' in item.get('set',{}),
                      '共享文字须显式 set.texts 全状态独立化；不追加文字库反向登记')
                detached.append(dict(detached_library=caption['library_ref'],
                                     warning='仅新对象采用清单文字，不继承共享语言库'))
        transform(base['Property'],item.get('set',{}),typ,screens)
        for box in grid(item):
            check(len(changed)<1000,'单次新增超过1000项')
            s = deepcopy(base);p = s['Property'];shapes = page['shapes']
            if pid not in indices:
                indices[pid] = PageIndex(page,pages,context)
                indices[pid].names.update(reverse_names.get(pid,()))
            index = indices[pid]
            name,idx,order = index.allocate(pid,typ,item)
            refs = dependencies(s,ref,pid,name,idx,context,library,payloads,item.get('allow_writes',[]),index.vids)
            hits = place(s,box,page,typ,item.get('allow_overlap',False),index)
            s.update(Order=order,CtrlIdx=idx,IsNeedCompile=True);p.update(CtrlName=name,WinNo=pid)
            actions = register_navigation(validate_actions(p,typ,screens), source_actions, ref, pid, name,
                                          pages, original, context)
            changed.append(dict(page=pid,object_id=str(len(shapes)),name=name,type=typ,ctrl_idx=idx,order=order,
                                template=ref,bounds=box,overlaps=hits,actions=actions,
                                references=refs+detached,layout_only=bool(fingerprint)))
            shapes.append(s)
    for pid in sorted(dirty):
        member = f'PageScreens/{pid}';page = pages[pid]
        if pid in new:
            info = ZipInfo(member);info.compress_type=8;entries.append(info)
            payloads[member] = encode(page).encode('utf8')
        else:
            additions = page['shapes'][len(original[pid]['shapes']):]
            payloads[member] = append_bytes(payloads[member], additions)
        check(json.loads(payloads[member],object_pairs_hook=w._unique_keys)==page,'原生页回读不一致')
    result = w._save_payload_copy(path,raw,entries,payloads,comment,target,sha,changed)
    result.update(new_pages=new,changed_pages=sorted(dirty),vendor_open='未执行',vendor_compile='未执行',device_run='未执行')
    return result
