"""Rebase an existing native canvas while retaining screen-relative geometry.

Uses raw scalar spans and the existing exclusive-copy writer. Unknown page or
component geometry is rejected rather than guessed. No actions/addresses change.
"""
from xjp_writer import (_read_source,_archive,_sha,_destination,JsonDocument,
                        _pair,_number,_display_number,_geometry,_save_payload_copy,WriterError)
import os,re

def load_origin_snapshot(source):
    path,raw=_read_source(source);_,payloads,_=_archive(raw);pages=[]
    for member,data in payloads.items():
        if not member.startswith('PageScreens/') or member.endswith('/'):continue
        p=JsonDocument(data).value
        if not isinstance(p,dict) or type(p.get('WinId')) is not int:continue
        cfg=(p.get('pageConfig') or {}).get('cfg') or {};origin=_pair(cfg.get('CtxLocation'))
        pages.append(dict(page=p['WinId'],name=p.get('WinName',''),member=member,origin=origin,
            size=p.get('Size'),editor_size=[cfg.get('Width'),cfg.get('Height')],objects=len(p.get('shapes') or [])))
    return dict(source_path=str(path),source_sha256=_sha(raw),pages=pages)

def save_origin_copy(source,out,page_numbers,expected_sha256,new_origin=(300,300)):
    if not isinstance(expected_sha256,str) or not re.fullmatch(r'[0-9a-fA-F]{64}',expected_sha256):raise WriterError('需要本次读取的源SHA256')
    if not isinstance(page_numbers,list) or not page_numbers or any(type(n) is not int for n in page_numbers) or len(set(page_numbers))!=len(page_numbers):raise WriterError('画面清单必须唯一且非空')
    if not isinstance(new_origin,(tuple,list)) or len(new_origin)!=2 or any(not _number(v,0,2000) for v in new_origin):raise WriterError('原点超出支持范围')
    path,raw=_read_source(source)
    if _sha(raw)!=expected_sha256.lower():raise WriterError('源工程有新保存，不能使用旧快照')
    target=_destination(out)
    if os.path.normcase(str(target.resolve()))==os.path.normcase(str(path)) or target.exists() or target.is_symlink():raise WriterError('只能写入全新副本')
    entries,payloads,comment=_archive(raw);selected=set(page_numbers);found=set();changes=[]
    for member,data in list(payloads.items()):
        if not member.startswith('PageScreens/') or member.endswith('/'):continue
        doc=JsonDocument(data);p=doc.value
        if not isinstance(p,dict) or p.get('WinId') not in selected:continue
        number=p['WinId']
        if number in found:raise WriterError('画面编号重复')
        found.add(number);cfg=(p.get('pageConfig') or {}).get('cfg') or {};old=_pair(cfg.get('CtxLocation'))
        size=p.get('Size') or {};w,h=size.get('W'),size.get('H')
        if old is None or not _number(w,1,8192) or not _number(h,1,8192):raise WriterError('缺少可识别的原点或画面尺寸')
        delta=[new_origin[i]-old[i] for i in range(2)]
        if delta==[0,0]:continue
        required=['CtxLocation','Width','Height','Rect','CtxWidth','CtxHeight']
        if any(k not in cfg for k in required) or (cfg['CtxWidth'],cfg['CtxHeight'])!=(w,h):raise WriterError('编辑区域尺寸不明确')
        prefix=('pageConfig','cfg');width=w+2*new_origin[0];height=h+2*new_origin[1]
        patches={prefix+('CtxLocation',):', '.join(format(v,'.15g') for v in new_origin),prefix+('Width',):_display_number(width),prefix+('Height',):_display_number(height),prefix+('Rect',):f'0, 0, {width:g}, {height:g}'}
        ss=p.get('shapes')
        if not isinstance(ss,list):raise WriterError('画面元件列表不可识别')
        for i,s in enumerate(ss):
            prop=s.get('Property') if isinstance(s,dict) else None
            if not isinstance(prop,dict) or 'shapes' in s:raise WriterError('暂不支持组合元件的原点迁移')
            if prop.get('RotateAngle') or prop.get('MirrorState') or prop.get('AttachPointList') or prop.get('PtSE') or prop.get('ApCalculatorList'):raise WriterError('存在未支持的旋转/镜像/附着几何，拒绝迁移')
            pos=_pair(prop.get('Position'));sz=_pair(prop.get('Size'))
            if pos is None or sz is None:raise WriterError('元件坐标或尺寸不可识别')
            pr=('shapes',i,'Property');logical=[pos[j]-old[j] for j in range(2)]
            patches.update(_geometry(prop,pr,old,{'x':logical[0]+delta[0],'y':logical[1]+delta[1]}))
            center=prop.get('RotateCenter')
            if center is not None:
                if not isinstance(center,dict) or set(center)!={'X','Y'} or any(not _number(center[k],-100000,100000) for k in ['X','Y']):raise WriterError('旋转中心格式不明确')
                for j,k in enumerate(['X','Y']):patches[pr+('RotateCenter',k)]=_display_number(center[k]+delta[j])
        payloads[member]=doc.replace(patches)
        changes.append(dict(page=number,before_origin=old,after_origin=list(new_origin),delta=delta,objects=len(ss),scalar_fields=len(patches)))
    if found!=selected:raise WriterError('找不到指定画面')
    if not changes:raise WriterError('原点已符合目标，没有变化')
    return _save_payload_copy(path,raw,entries,payloads,comment,target,expected_sha256,changes)
