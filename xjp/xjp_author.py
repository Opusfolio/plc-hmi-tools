"""Create a new XJP from the manufacturer's blank template and checked native records.

This does not extend save_copy's editing whitelist. It never edits an existing
project, deserializes .NET objects, executes actions or accesses a device.
"""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from io import BytesIO
import hashlib,json,copy,re
from xjp_envelope import unwrap_xjp
from xjp_writer import WriterError,_destination
from xjp_reader import read_project

CONTROL_TYPES={'StaticStringControl','FunctionKeyControl','PilotLampCommonControl','DigitalControl','MultiPilotLampControl','GRectangleControl','ClockBubbleControl'}
ADDRESS_FIELDS=('DevId','DBId','StaNo','RegType','Addr','Addr2','Count','DataType','DataFmt','LHBytes','IsBool')
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def walk(x):
    if isinstance(x,dict):
        yield x
        for v in x.values():yield from walk(v)
    elif isinstance(x,list):
        for v in x:yield from walk(v)
def _key(x):return tuple(x.get(k) for k in ADDRESS_FIELDS)
def create_new_project(template,output,context,pages,global_pages,labels,allowed_writes,expected_sha256):
    """Bounded native construction: native text/rectangle/button/lamp/number records.

    labels is the result of the installed vendor's exported-XML address converter.
    Every external reference must exactly match a converted label. Existing ZIP
    members other than the two project sections and replacement page 1 remain raw.
    """
    template=Path(template);target=_destination(output)
    if target.exists() or target.resolve()==template.resolve():raise WriterError('只允许创建全新工程')
    if digest(template)!=expected_sha256:raise WriterError('厂家模板自读取后已变化')
    if not 1<=len(pages)<=200:raise WriterError('新建画面数量越界')
    setting=context['Setting'];model=setting['SelSeries']
    if (setting['ScreenWidth'],setting['ScreenHeight'])!=(model['Width'],model['Height']):raise WriterError('型号与画面分辨率不一致')
    if context.get('Macros',{}).get('macros',{}).keys()-{'$type'}:raise WriterError('新工程不接收宏脚本')
    page_ids={p['WinId'] for p in pages}
    bottom_users={pid:[] for pid in page_ids}
    for page in pages:
        layer=page['Tempelement']
        bottom=layer['BottomWinId']
        if layer['TopWinId'] or page.get('UsedTopWinIds'):
            raise WriterError('不支持新建顶层引用')
        if bottom:
            if bottom not in page_ids or bottom==page['WinId']:
                raise WriterError('底层画面编号无效')
            bottom_users[bottom].append(page['WinId'])
    ids=set();refs=0;write_count=0
    for page in pages:
        pid=page['WinId']
        if pid in ids or not 1<=pid<20000:raise WriterError('用户画面编号重复或进入系统画面范围')
        ids.add(pid)
        if page['Size']!={'W':setting['ScreenWidth'],'H':setting['ScreenHeight']}:raise WriterError('画面尺寸不一致')
        if sorted(page.get('UsedBtmWinIds',[]))!=sorted(bottom_users[pid]) or (bottom_users[pid] and page['Tempelement']['BottomWinId']):
            raise WriterError('底层引用清单不一致或出现嵌套')
        location=((page.get('pageConfig') or {}).get('cfg') or {}).get('CtxLocation','0, 0')
        try:ox,oy=map(float,location.split(','))
        except (TypeError,ValueError,AttributeError):raise WriterError('画布原点不可识别') from None
        names=set()
        for shape in page['shapes']:
            typ=shape.get('$type','').split('.')[-1]
            if typ not in CONTROL_TYPES:raise WriterError('不支持新建此元件: '+typ)
            p=shape['Property'];name=p['CtrlName']
            if name in names or not name:raise WriterError('画面元件名重复或为空')
            names.add(name)
            x,y,w,h=(p[k] for k in ['X','Y','Width','Height'])
            x-=ox;y-=oy
            if not (0<=x<x+w<=setting['ScreenWidth'] and 0<=y<y+h<=setting['ScreenHeight']):raise WriterError('元件超出画面: '+name)
            if p['WinNo']!=pid or p.get('RotateAngle',0)!=0 or p.get('MirrorState',0)!=0:raise WriterError('画面归属或几何无效')
            if typ=='FunctionKeyControl':
                for action in p['PressStates']+p['ReleaseStates']:
                    if action.get('Name') not in ['SetCoil','SwitchScreen']:raise WriterError('禁止未验证的按键动作')
                    if action['Name']=='SwitchScreen':
                        if action['Action']!=2:raise WriterError('按编号切换画面要求 Action=2')
                    else:
                        v=action['WriteVarIdRef']['VarInfo'];label=v.get('UsedLabelName')
                        if label not in allowed_writes or v.get('DataType') not in [1,2]:raise WriterError('禁止写反馈/未知变量: '+str(label))
                        if action['Opt'] not in [0,1,2]:raise WriterError('线圈操作不在已验证范围')
                        write_count+=1
            if typ=='DigitalControl' and p['AllowInput']:
                v=p['WriteVar']['VarInfo']
                if v.get('UsedLabelName') not in allowed_writes:raise WriterError('数值输入不得写反馈')
                write_count+=1
            for v in walk(p):
                if v.get('DevId')==1 and 'RegType' in v and 'Addr' in v:
                    label=v.get('UsedLabelName');expected=labels.get(label)
                    if expected is None or _key(v)!=_key(expected):raise WriterError('变量地址与PLC导出转换结果不一致: '+str(label))
                    refs+=1
        for v in walk(page):
            if v.get('Name')=='SwitchScreen' and v['WinNo'] not in {p['WinId'] for p in pages}:raise WriterError('页面跳转目标不存在')
    before=template.read_bytes()
    with ZipFile(BytesIO(unwrap_xjp(before))) as z:
        raw={n:z.read(n) for n in z.namelist() if not n.endswith('.lock')};comment=z.comment
    def encoded(x):return json.dumps(x,ensure_ascii=False,separators=(',',':')).encode('utf8')
    raw['ContextGroup/Context']=encoded(context);raw['PagesGroup/Pages']=encoded(global_pages)
    for p in pages:raw['PageScreens/'+str(p['WinId'])]=encoded(p)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as fp:
        with ZipFile(fp,'w',compression=ZIP_DEFLATED) as z:
            z.comment=comment
            for n,data in raw.items():z.writestr(n,data)
    with ZipFile(target) as z:
        if z.testzip() is not None:raise WriterError('输出CRC校验失败')
        for n,data in raw.items():
            if z.read(n)!=data:raise WriterError('输出成员回读不一致')
    if template.read_bytes()!=before:raise WriterError('厂家模板被改变')
    parsed=read_project(target)
    return dict(output_path=str(target),sha256=digest(target),new_pages=len(pages),external_references=refs,write_bindings=write_count,verified_crc=True,source_unchanged=True,reader_summary=parsed['summary'],vendor_open='未执行',vendor_compile='未执行',device_run='未执行')
