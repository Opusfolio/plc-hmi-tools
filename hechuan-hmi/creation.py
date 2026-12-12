"""HC Touch VPro 1.3.68: plan insertions against original rows, never a viewer export."""
from collections import defaultdict
import json
import re
from control_guide import identity_fields
from writer import WriterError, JsonDocument, _read_value, _validate, _sha

# Known local layouts only. In particular, no script, UID, image cache or group copying.
CTP = {
    1: 'TPU', 2: '', 5: 'BEK BIR DES RED', 6: 'DES MBS MCP MMM MOT MSN RED',
    7: 'BBC BSP BTI DES PDO PTM WRI', 8: 'BBC DES ITT MAV MML MPM MTF WRI',
    9: 'BBC BIR BOM BRD DES PDO PTM RED WRI', 11: 'BBC DES FBN FFF ITT',
    15: 'BRD DES IEF ITT IVM RED WRI',
    16: 'BRD BUM DES IBC IDF IEF IMS IPD ITT IVT RED SGE WNU',
    34: 'COL DES LEN MOD NRE STL STR TOL UNI', 36: 'ETL IDM ITE ITM IWE LSK SIN TMY WES',
    3: '', 18: 'CYE DYE IAU STY', 30: 'ADY CSE CSG CSN DAS DES FLN ITF ITT SFE URL',
    49: 'CPA DES', 54: 'INI MOD POL WXI', 56: 'DES LPO RPO',
}
# Only library IDs checked both in templates and in the 1.3.68 SystemPhotoRec.rcc.
SYSTEM_ICONS = {f':/PictureLibrary/System {group}/{file}' for group, files in {
    'Background-Standard':'A.svg',
    'Button-Flat':'GradientSquare.svg GradientSquare_2.svg Rectangle.svg RoundRect.svg RoundRect_2.svg RoundSquare.svg Square.svg Square_2.svg',
    'Button-Standard':'GradientRectangle.svg GradientRectangle_2.svg',
    'Input Box - Ribbon':'1.svg', 'Lamp-Standard':'A0.svg A0_2.svg',
    'Temp-Image':'BC.png BC_2.png BC_3.png',
}.items() for file in files.split()}
COLUMNS = {'window_table': 'WNB WTY WDA', 'element_table': 'EID EBN ETY BEW EDA PCN'}
LOCATION = 'URI UNT UNA ENN STA RFN WFN WOR BIT LEN RWO RAN RSE ROT UES'.split()


def require(ok, message):
    if not ok:
        raise WriterError(message)


def integer(value, low=0, high=65535):
    require(type(value) is int and low <= value <= high, f'需要 {low}～{high} 的整数')
    return value


def exact(value, expected):
    return json.dumps(value, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True, allow_nan=False)


def keys(data, required, optional=''):
    require(isinstance(data, dict) and set(required.split()) <= data.keys() <= set((required+' '+optional).split()),
            f'缺少字段或存在未知依赖；必需 {required}，可选 {optional}')


def bounds(data):
    nor = data['OBS']['NOR']
    require(len(nor) == 7 and all(type(n) is int for n in nor) and nor[:2] == [0,0] and nor[6] == 0,
            '只支持无旋转整数矩形')
    return nor[2:6]


def scalar_tree(value):
    if isinstance(value,list):
        return all(scalar_tree(child) for child in value)
    return type(value) in (int,float,str)


def validate_template(typ, data, pcn):
    require(typ in CTP, '此 ETY 未核实新增依赖')
    keys(pcn, 'ESI EGI', 'DES PBS')
    integer(pcn['ESI']); integer(pcn['EGI'])
    extras = {2:'CSN', 3:'CSN', 15:'FOM SIN IPP', 16:'SIN', 30:'DIS', 49:'ATP'}
    keys(data, 'OBS' if typ==18 else 'OBS SBS', 'CTP PBS TEX '+extras.get(typ,''))
    for parent,sections in ((data,{'CTP','OBS','TEX','FOM','IPP','PBS','SBS','ATP','DIS'}),(pcn,{'PBS'})):
        for key,value in parent.items():
            if key in sections:
                require(isinstance(value,dict) and all(scalar_tree(v) for v in value.values()), '未知嵌套对象依赖')
            else:
                require(scalar_tree(value), '未知附加对象依赖')
    keys(data['OBS'], 'NOR')
    rect=bounds(data)
    require(min(rect[2:])>0, '模板尺寸无效')
    for style in [data['SIN']] if 'SIN' in data else []:
        require(len(style)==17 and all(type(v) is (str if i in (2,3) else int) for i,v in enumerate(style)), '未核实的 SIN 布局')
    sbs = data.get('SBS',{})
    keys(sbs, '', 'SUE SUX SCO SIO SOV SVL')
    require(sbs.get('SUE',[0]) == [0] and sbs.get('SUX',[0,0,2]) == ([0,0,1] if typ==30 else [0,0,2])
            and sbs.get('SVL',[]) in ([], ['工程文件','Beep',0]) and sbs.get('SIO',0) == 0,
            '存在条件显示、操作记录或未核实的声音依赖')
    if 'SCO' in sbs:
        require(len(sbs['SCO'])==8 and all(type(v) is (str if i==4 else int) for i,v in enumerate(sbs['SCO'])), '未知安全结构')
    tex=data.get('TEX',{})
    keys(tex, '', 'TLI TSE TCT TCB DIS')
    if 'TCB' in tex or 'DIS' in tex:
        require(len(tex['TCB'])==len(tex['DIS'])==tex['TCT'][0] and len(tex['TCT'])==6 and all(type(x) is int for x in tex['TCT']), '状态数不符')
        for text,styles in zip(tex['TCB'],tex['DIS']):
            labels=[text] if isinstance(text,str) else text
            require(len(labels)==len(styles) and all(isinstance(t,str) for t in labels), '语言数据不符')
            for style in styles:
                require(len(style)==17 and all(type(v) is (str if i in (2,3) else int) for i,v in enumerate(style)), '未知文字样式依赖')
    if 'PBS' in data:
        keys(data['PBS'], 'IDE IIN')
        require(data['PBS']['IDE'] == [''] * integer(data['PBS']['IIN'],0,256), '不复制图片缓存或工程资源')
    if 'PBS' in pcn:
        style = pcn['PBS']
        keys(style, 'IPC IPD IPE IPX PDS SBC STC STV', 'PCM PGI PGN PNA PSI PSM')
        for icon in style['IPC']:
            if typ==3 and style['IPE']==0 and icon==['',0,0,0,'#80DDFF','','']:
                continue
            require(len(icon)==7 and icon[5]=='' and re.fullmatch(r':/PictureLibrary/System [^/\\]+/[^/\\]+\.(?:svg|png)',icon[6])
                    and icon[6] in SYSTEM_ICONS and icon[0] in ('',icon[6].split('/')[-1]), '不支持未知图源')
        require(all(len(frame)==9 and frame[0]==frame[7]=='' for frame in style['IPD']), '边框依赖未知')
    ctp = data.get('CTP',{})
    keys(ctp, CTP[typ])
    if typ in (2,3):
        require(data['CSN']==int(typ==2) and pcn['PBS']['IPE']==int(typ==2), '未核实的图片或向量图源')
    if typ==18:
        require(exact(ctp,dict(CYE=[0,1,0,0],DYE=['#000000',5,1,100,-20,-10],IAU=0,STY=0)), '仅支持实测静态刻度布局')
    if typ==30:
        require(exact(ctp,dict(ADY=0,CSE=0,CSG=0,CSN='hardcopy',DAS=0,DES='',FLN=0,ITF=[],ITT=0,SFE=0,URL=0))
                and exact(data['DIS'],dict(AEL=0,DEL=0,HEL=0,TSL=0,YCC=0)), '图片检视仅支持原生固定 hardcopy 布局')
    if typ==49:
        atp=data['ATP']; keys(atp,'EHO ORD RCH')
        require(atp['RCH']==0 and len(atp['EHO'])==12 and atp['EHO'][10]==[[0,0]]*11
                and all(isinstance(s,str) for s in atp['EHO'][:10]+atp['EHO'][11:])
                and atp['ORD']==[1,[[n,0] for n in range(11)],[10,*range(10)],0,7] and len(ctp['CPA'])==17,
                '操作记录列配置或共享文字依赖未核实')
    if typ==56:
        require(ctp['LPO']==ctp['RPO']==0, '仅支持已实测的默认文件管理模式')
    for k,v in ctp.items():
        if k in ('BEK','INI','WXI','WES','SIN','STL','CYE','DYE','ITF','CPA'):
            require(isinstance(v,list) and not any(isinstance(x,list) for x in v), '未知嵌套 CTP 数组')
        elif k != 'POL':
            require(type(v) is (str if k in ('DES','STR','COL','CSN') else int), '未知 CTP 引用或字段类型')
    if 'BEK' in ctp:
        require(len(ctp['BEK'])==3 and all(type(x) in (int,float) for x in ctp['BEK']), '未知指示灯模式')
    require(ctp.get('ITT',0)==ctp.get('BRD',0)==ctp.get('PTM',0)==ctp.get('IVM',0)==0
            and ctp.get('PDO',-1)==-1, '不支持间接或扩展模式')
    if typ == 1:
        require(ctp['TPU']==0 and 'TCB' in data['TEX'], '只支持独立文字')
    elif typ == 11:
        require(exact(ctp['FFF'],0), '只支持直接切页键')
    elif typ == 8:
        require(ctp['MML']==1 and ctp['MTF']==0, '未核实的多状态设置模式')
    elif typ == 15:
        keys(data['FOM'],'EIF EIN IAL SPE STS VDF VMM VNO VRT VXZ ZSH','VSD')
        require(ctp['IEF'] in (0,1) and not any(data['FOM'][key] for key in ('EIF','EIN','IAL','SPE','STS','VRT','VXZ','ZSH')), '未核实的数值扩展模式')
        if ctp['IEF']:
            keys(data['IPP'],'IIP ITG')
            require(data['IPP']['IIP']==0 and len(data['IPP']['ITG'])==9, '未核实的输入设置')
        else:
            require('IPP' not in data, '数值显示含输入配置')
    elif typ == 16:
        require(ctp['IEF']==0, '只支持字符显示')
    elif typ == 34:
        require(ctp['MOD']==ctp['NRE']==0 and ctp['STL']==[] and re.fullmatch('[A-Za-z0-9_-]{1,128}',ctp['STR']), '只支持固定二维码')
    elif typ == 54:
        mode=integer(ctp['MOD'],0,7)
        pol=ctp['POL']; rect=bounds(data)
        require(len(ctp['WXI'])==4 and ctp['WXI'][2]==1 and len(ctp['INI'])==4 and len(pol)>=2
                and all(len(pair)==2 and all(type(n) in (int,float) for n in pair) for pair in pol), '未核实的几何结构')
        if mode in (4,5,6):
            require(pol[:2]==[rect[:2],rect[2:]] and len(pol)==(3 if mode==5 else 2), 'POL 与外框不符')
        else:
            require(all(0<=x<=rect[2] and 0<=y<=rect[3] for x,y in pol), '非局部 POL 坐标')


def field_path(typ, data, pcn, field):
    """Scalar paths exposed only on a validated template. Alignment via stored offsets."""
    parts=field.split(':'); key=parts[0]
    if field=='switch_to' and typ==11:
        return 'EDA', ('CTP','FBN'), 'page'
    if field=='qr_string' and typ==34:
        return 'EDA', ('CTP','STR'), 'qr'
    if field in ('outline_width','outline_color') and typ==54:
        return 'EDA', ('CTP','WXI',int(field=='outline_width')), 'width' if key=='outline_width' else 'color'
    if len(parts)==2 and key in ('frame_width','frame_color','fill_color'):
        state=integer(int(parts[1]),0,255)
        require(pcn['PBS']['IPX']==1, '未启用边框样式')
        return 'PCN',('PBS','IPD',state,{'frame_width':1,'frame_color':2,'fill_color':5}[key]),'width' if key=='frame_width' else 'color'
    if len(parts)==3:
        s,l=[integer(int(n),0,255) for n in parts[1:]]
        if key=='text':
            t=data['TEX']['TCB'][s]
            require(isinstance(t,list) or l==0, '语言索引越界')
            return 'EDA',('TEX','TCB',s)+((l,) if isinstance(t,list) else ()), 'text'
        if key in ('offset_x','offset_y','font','color','size'):
            if typ in (15,16):
                require(s==l==0, 'SIN 仅支持单一外观')
                base=('SIN',)
            else:
                base=('TEX','DIS',s,l)
            return 'EDA',base+(('offset_x','offset_y','font','color','size').index(key),),key
    raise WriterError('未开放字段：'+field)


def patch_fields(item,typ,data,pcn,patches,pages,fonts):
    changes=item.get('changes',[])
    require(isinstance(changes,list) and len(changes)<=256, 'changes 必须为数组')
    for change in changes:
        keys(change,'field expected value')
        field=change['field']; value=change['value']
        section,path,kind=field_path(typ,data,pcn,field)
        old=data if section=='EDA' else pcn
        for k in path:
            old=old[k]
        require(exact(old,change['expected']) and type(old) is type(value) and path not in patches[section], '字段旧值、类型不匹配或目标重复')
        if kind=='color':
            require(all(re.fullmatch('#[0-9a-fA-F]{6}',v) for v in (old,value)), '颜色必须为 #RRGGBB')
        elif kind in ('text','qr'):
            spec=dict(kind='text',max_length=4096)
            if kind=='qr':
                spec.update(max_length=len(old),pattern='[A-Za-z0-9_-]+')
            _validate(spec,value)
        elif kind=='font':
            require(value in fonts, '字体须为本工程已有字体')
        elif kind=='page':
            require(integer(value,10,49) in pages, '目标基本画面不存在')
        elif kind=='width':
            integer(value,1,8)
        elif kind=='size':
            integer(value,8,72)
        else:
            integer(value,0,8191)
        patches[section][path]=value


class Plan:
    def __init__(self,db):
        for name,expected in COLUMNS.items():
            require([r[1] for r in db.execute(f'pragma table_xinfo({name})')]==expected.split(), '新增不支持额外列或不同列序')
        self.pages={}; self.layers=set()
        for number,name,raw in db.execute('select * from window_table'):
            require(type(number) is int and number not in self.pages and isinstance(name,str), '画面编号或名称无效')
            self.pages[number]=(name,raw)
            layout=_read_value(raw)
            require(isinstance(layout,list) and len(layout)>=11 and all(type(n) is int for n in layout[8:11]), '未知底层配置')
            self.layers.update(n for n in layout[8:11] if n)
        self.rows=defaultdict(list); self.index={}; self.fonts=set()
        self.references=defaultdict(list); self.witnesses=defaultdict(list)
        self.locations={}; self.used=set(); self.created=[]; self.created_pages=[]
        self.logging=False
        if 'OPA' in [r[1] for r in db.execute('pragma table_info(wholepara_table)')]:
            logs=db.execute('SELECT OPA FROM wholepara_table').fetchall()
            if len(logs)==1 and logs[0][0]:
                opa=_read_value(logs[0][0]); self.logging=isinstance(opa,list) and opa[:1]==[1]
        self.additions={name:[] for name in COLUMNS}
        if [r[1] for r in db.execute('pragma table_info(location_table)')]==LOCATION:
            for r in db.execute('select * from location_table'):
                require(type(r[0]) is int and r[0] not in self.locations, '地址 URI 非唯一整数')
                self.locations[r[0]]=r
        for row in db.execute('select * from element_table order by BEW,EID'):
            self.register(row,True)

    def register(self,row,original):
        eid,page,typ,order,raw,props=row
        require(all(type(n) is int for n in (eid,page,typ,order)) and eid>>16==page and page in self.pages, '工程 EID/EBN/窗口关系不一致')
        data=_read_value(raw); pcn=_read_value(props)
        name=identity_fields(typ,pcn,data)['name']
        record=(row,data,pcn,name)
        self.rows[page].append(record)
        if original:
            self.index[page,str(eid)]=record
        ctp=data.get('CTP')
        if isinstance(ctp,dict):
            for role in ('RED','WRI','FBN'):
                if type(ctp.get(role)) is int and (role!='FBN' or typ==11 and ctp.get('FFF')==0):
                    ref=ctp[role]
                    self.references[role,ref].append([page,str(eid)])
                    if original and role in ('RED','WRI'):
                        self.witnesses[typ,ref].append(data)
        if original:
            for state in data.get('TEX',{}).get('DIS',[]):
                for style in state:
                    if isinstance(style,list) and len(style)>2 and isinstance(style[2],str):
                        self.fonts.add(style[2])
        return record

    def bind(self,item,typ,data,patches):
        ctp=data.get('CTP',{})
        require(typ!=49 or self.logging, '操作记录设置未启用')
        roles=[k for k in ('RED','WRI') if k in ctp]
        binding=item.get('binding')
        if 'binding' in item:
            keys(binding,'expected value')
            require(roles and typ in (5,8,9,15) and exact(binding['expected'],{k:ctp[k] for k in roles}), '原绑定不符或类型未开放')
        for role in roles:
            ref=integer(ctp[role],1,2**32-1)
            require(ref in self.locations, '模板地址不存在')
            row=self.locations[ref]
            require(row[1] in (0,1,2) and row[4]==-1 and row[10]==row[12]==0 and row[9]>0, '模板地址非直接布局')
            rot=_read_value(row[13]); ues=_read_value(row[14])
            require(len(rot)==12 and rot[1:6]==[0,0,[],[],0] and rot[6] in ('','0') and rot[7:]==[[],0,0,0,0]
                    and len(ues)==4 and all(isinstance(x,str) for x in ues), '未核实的地址偏移或附加引用')
            if binding:
                new=integer(binding['value'],1,2**32-1)
                require(len({ctp[k] for k in roles})==1, '拒绝合并原本分离的读写地址')
                wanted=dict(ctp,**{k:new for k in roles})
                require(new in self.locations and any(exact(other.get('CTP'),wanted) and
                        all(exact(other.get(k),data.get(k)) for k in ('FOM','IPP'))
                        for other in self.witnesses[typ,new]), '目标 URI 缺少相同角色、动作、格式和范围的原生实证')
                a,b=self.locations[ref],self.locations[new]
                require(a[2] in ('LB','LW','4x') and a[8]==b[8]==-1 and a[1:7]==b[1:7] and a[9:14]==b[9:14]
                        and a[10]==a[12]==0 and a[4]==-1 and a[1] in (0,1), '地址站号、格式、长度、偏移或类型不兼容')
                for address in (a,b):
                    text=_read_value(address[14])
                    require(text==['',str(address[7]),'',ues[3]] and type(address[7]) is int and address[7]>=0,
                            '地址显示值与设备或寄存器不符')
                patches['EDA']['CTP',role]=new

    def page(self,item):
        keys(item,'op page expected name','target_page allow_overlap')
        source=integer(item['page'],10,49)
        free=next((n for n in range(10,50) if n not in self.pages and n not in self.layers and not self.references.get(('FBN',n))),None)
        target=integer(item.get('target_page',free),10,49)
        require(not self.references.get(('FBN',target)) and target not in self.layers, '新页会接管既有切页或底层引用')
        require(type(item.get('allow_overlap',False)) is bool, 'allow_overlap 必须是布尔值')
        name=item['name']; _validate(dict(kind='text',max_length=32),name)
        require(re.fullmatch(r'[\w -]+',name) and name.strip()==name and target not in self.pages and
                all(n.casefold()!=name.casefold() for n,_ in self.pages.values()), '画面重号、重名或名称无效')
        original,raw=self.pages[source]; wda=_read_value(raw)
        require(exact(item['expected'],dict(name=original,size=wda[:2],count=len(self.rows[source]))), '画面模板 expected 不符')
        require(len(wda)==20 and wda[2]==wda[4]==0 and wda[7:]==[1,0,0,0,0,0,0,0,-1,-1,-1,0,1]
                and all(re.fullmatch('#[0-9a-fA-F]{6}',wda[i]) for i in (3,5,6)), '只支持无底层关联的基本画面模板')
        integer(wda[0],1,8192); integer(wda[1],1,8192)
        self.pages[target]=(name,raw)
        self.additions['window_table'].append((target,name,raw))
        self.created_pages.append(dict(page=target,name=name,source_page=source,op=item['op'],size=wda[:2]))
        if item['op']=='copy_page':
            for record in self.rows[source]:
                row,data,pcn,oldname=record
                require(pcn['EGI']==0, '整页复制不支持分组对象')
                rect=bounds(data)
                request=dict(op='copy',page=source,object_id=str(row[0]),target_page=target,x=rect[0],y=rect[1],
                             expected=dict(type=row[2],name=oldname,bounds=rect),allow_overlap=item.get('allow_overlap',False))
                self.element(request,record)

    def text(self,item):
        # Independent single-language TX layout calibrated with the vendor's
        # 1.3.68 V107L save. No object/UID/image data is taken from the project.
        keys(item,'op target_page expected x y width height text','allow_overlap grid')
        target=integer(item['target_page'],10,49)
        name,raw=self.pages[target]; size=_read_value(raw)[:2]
        require(exact(item['expected'],dict(name=name,size=size)), '独立文字目标画面不符')
        w=integer(item['width'],1,8192); h=integer(item['height'],1,8192)
        _validate(dict(kind='text',max_length=4096),item['text'])
        family='HarmonyOS Sans SC Medium'
        require(family in self.fonts, '未找到独立文字的原生默认字体')
        style=[0,0,family,'#000000',20,1,0,0,1,0,0,1,0,w,h,0,0]
        data=dict(CTP=dict(TPU=0),OBS=dict(NOR=[0,0,0,0,w,h,0]),PBS=dict(IDE=[''],IIN=1),
                  SBS=dict(SUE=[0],SUX=[0,0,2]),TEX=dict(DIS=[[style]],TCB=[item['text']],
                  TCT=[1,0,0,0,0,0],TLI=0,TSE=1))
        props=dict(EGI=0,ESI=0,PBS=dict(IPC=[['',0,0,0,'#80DDFF','',':/PictureLibrary/System Background-Standard/A.svg']],
                   IPD=[['',1,'#7CC2FF',0,0,'#F0F0F0','#F0F0F0','',0]],IPE=0,IPX=0,PDS=0,SBC='#E6E6FA',STC='#55ffff',STV=0))
        row=(None,None,1,None,json.dumps(data,ensure_ascii=False,separators=(',',':')),json.dumps(props,separators=(',',':')))
        request={k:v for k,v in item.items() if k!='text'}
        request.update(page=0,object_id=None,expected=dict(type=1,name='TX_0',bounds=[0,0,w,h]))
        self.element(request,(row,data,props,'TX_0'))

    def element(self,item,record=None):
        keys(item,'op page object_id expected target_page x y','width height grid allow_overlap changes binding')
        source=integer(item['page']); target=integer(item['target_page'],10,49)
        require(target in self.pages, '目标画面不存在')
        require(target not in self.layers, '目标被用作底层窗口，会影响其他画面')
        if record is None:
            record=self.index.get((source,item['object_id']))
        require(record is not None, '模板页号/EID 不匹配')
        row,data,pcn,name=record; eid,_,typ,_,raw,props=row
        validate_template(typ,data,pcn)
        rect=bounds(data)
        require(name and exact(item['expected'],dict(type=typ,name=name,bounds=rect)), '模板 expected 类型、名称或外框不匹配')
        wda=_read_value(self.pages[target][1]); require(len(wda)==20, '未知窗口尺寸布局')
        width,height=[integer(n,1,8192) for n in wda[:2]]
        w=integer(item.get('width',rect[2]),1,width); h=integer(item.get('height',rect[3]),1,height)
        require([w,h]==rect[2:] or typ not in (3,18,30,34,49,54,56), '该类型只能等尺寸复制')
        x=integer(item['x']); y=integer(item['y']); allow=item.get('allow_overlap',False)
        require(type(allow) is bool,'allow_overlap 必须是布尔值')
        grid=item.get('grid',dict(rows=1,columns=1,dx=0,dy=0)); keys(grid,'rows columns dx dy')
        rows,cols,dx,dy=[integer(grid[k],int(k in ('rows','columns')),8192) for k in ('rows','columns','dx','dy')]
        require(len(self.created)+rows*cols<=2000, '每份清单最多新增 2000 个对象')
        patches={'EDA':{},'PCN':{('EGI',):0}}
        ctp=data.get('CTP',{})
        if typ==11:
            require(integer(ctp['FBN'],10,49) in self.pages, '模板切页目标不存在')
        self.bind(item,typ,data,patches)
        patch_fields(item,typ,data,pcn,patches,self.pages,self.fonts)
        for path,value in patches['EDA'].items():
            if path[0] in ('TEX','SIN') and ('DIS' in path or path[0]=='SIN') and path[-1] in (0,1):
                require(value<(w,h)[path[-1]], '文字偏移超出新对象外框')
        eda=JsonDocument(raw); properties=JsonDocument(props)
        for i in range(rows*cols):
            left=x+i%cols*dx; top=y+i//cols*dy
            require(left+w<=width and top+h<=height,'对象超出画面边界')
            hits=[]; order=4000; serial=0; index=-1
            for r,other,attrs,_ in self.rows[target]:
                order=max(order,r[3]); serial=max(serial,r[0]&65535)
                if r[2]==typ:
                    index=max(index,integer(attrs['ESI']))
            for layer in dict.fromkeys([target,*[p for p in wda[8:11] if p],4]):
                require(layer in self.pages or layer==4,'底层窗口不存在')
                for r,other,_,_ in self.rows[layer]:
                    a,b,c,d=bounds(other)
                    if left<a+c and a<left+w and top<b+d and b<top+h:
                        hits.append([layer,str(r[0])])
            require(allow or not hits, '与已有对象叠放，需要显式 allow_overlap:true：'+str(hits[:8]))
            new_id=(target<<16)+integer(serial+1,1,65535); new_order=integer(order+1,4001,5999)
            patches['PCN']['ESI',]=integer(index+1)
            new_rect=[left,top,w,h]
            for n,v in enumerate(new_rect,2):
                patches['EDA']['OBS','NOR',n]=v
            if typ==54 and ctp['MOD'] in (4,5,6):
                for n,v in enumerate(new_rect[:2]):
                    patches['EDA']['CTP','POL',0,n]=v
            new_row=(new_id,target,typ,new_order,eda.replace(patches['EDA']),properties.replace(patches['PCN']))
            _,newdata,newprops,newname=self.register(new_row,False)
            require(newname and sum(n==newname for *_,n in self.rows[target])==1,'目标名称冲突')
            self.additions['element_table'].append(new_row)
            refs={k:v for k,v in newdata.get('CTP',{}).items() if k in ('RED','WRI','FBN')}
            self.used.update(refs.items())
            self.created.append(dict(op=item['op'],page=target,object_id=str(new_id),type=typ,order=new_order,
                                     name=newname,bounds=new_rect,source_page=source if eid is not None else None,
                                     source_object_id=str(eid) if eid is not None else None,
                                     source_group=pcn['EGI'],group=newprops['EGI'],index=newprops['ESI'],overlaps=hits,
                                     dependencies=refs,changes=item.get('changes',[]),
                                     eda_sha256=_sha(new_row[4].encode()),pcn_sha256=_sha(new_row[5].encode())))


def plan(db,items):
    try:
        p=Plan(db)
        for item in items:
            require(isinstance(item,dict),'制作项须为对象')
            if item.get('op') in ('blank_page','copy_page'):
                p.page(item)
            elif item.get('op')=='add_text':
                p.text(item)
            elif item.get('op') in ('add','copy'):
                p.element(item)
            else:
                raise WriterError('只接受 add_text/add/copy/blank_page/copy_page；既有字段编辑请另用清单')
        refs=[]
        for role,ref in sorted(p.used):
            roles=['FBN'] if role=='FBN' else ['RED','WRI']
            refs.append(dict(role=role,value=ref,location=None if role=='FBN' else dict(zip(LOCATION,p.locations[ref])),
                             direct_users={k:p.references[k,ref] for k in roles}))
        return p.additions,p.created,p.created_pages,refs
    except (KeyError,IndexError,TypeError,AttributeError,OverflowError) as error:
        raise WriterError(f'模板、目标或依赖结构未核实：{error}') from None


def templates(source, page=None, object_id=None):
    """Return selectable original IDs and exact old values, never serialized as project input."""
    from writer import _read_source, _database, _package, BASELINE
    from contextlib import closing
    _,raw=_read_source(source)
    with closing(_database(_package(raw)[2]['data'])) as db:
        try:
            p=Plan(db)
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise WriterError(f'工程结构未核实：{error}') from None
    result=[]; blocked=[]
    for (number,oid),(row,data,props,name) in p.index.items():
        if page is not None and page!=number or object_id is not None and object_id!=oid:
            continue
        typ=row[2]; info=dict(page=number,object_id=oid)
        try:
            validate_template(typ,data,props)
            ctp=data.get('CTP',{})
            p.bind({},typ,data,{})
            if typ==11:
                require(integer(ctp['FBN'],10,49) in p.pages, '切页目标不存在')
            require(name, '无法确定厂家前缀')
            expected=dict(type=typ,name=name,bounds=bounds(data))
            refs={k:dict(value=ctp[k],users=p.references[k,ctp[k]],location=dict(zip(LOCATION,p.locations[ctp[k]])) if k!='FBN' else None)
                  for k in ('RED','WRI','FBN') if k in ctp}
            result.append(dict(**info,expected=expected,order=row[3],references=refs,EDA=data,PCN=props))
        except (ValueError,KeyError,IndexError,TypeError,AttributeError) as error:
            blocked.append(dict(**info,reason=str(error)))
    return dict(software_baseline=BASELINE,source_sha256=_sha(raw),templates=result,match_count=len(result),excluded=blocked,
                pages=[dict(page=k,name=v[0],size=_read_value(v[1])[:2],count=len(p.rows[k])) for k,v in p.pages.items()])
