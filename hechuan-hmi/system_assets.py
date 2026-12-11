"""Read Qt RCC v1 assets as bytes; never import or execute the vendor runtime."""
import base64
import copy
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import struct
import xml.etree.ElementTree as ET
import zlib

LIMIT=32*1024*1024


def rcc_files(data):
    if len(data)<20 or data[:4]!=b'qres':raise ValueError('不是 Qt RCC')
    version,tree,contents,names=struct.unpack_from('>4I',data,4)
    if version!=1:raise ValueError('仅支持已核对的 RCC v1')
    if not 20<=contents<=names<=tree<len(data):raise ValueError('RCC 区段越界')
    result,seen={},set()
    def node(index,parent,depth):
        if index in seen or depth>40 or len(seen)>50000:raise ValueError('RCC 目录循环或过大')
        seen.add(index);at=tree+index*14
        if at+14>len(data):raise ValueError('RCC 节点截断')
        no,flags=struct.unpack_from('>IH',data,at);pos=names+no
        if pos+6>tree:raise ValueError('RCC 名称越界')
        length=struct.unpack_from('>H',data,pos)[0]
        if pos+6+length*2>tree:raise ValueError('RCC 名称截断')
        name=data[pos+6:pos+6+length*2].decode('utf-16-be')
        path=parent+'/'+name
        if flags&2:
            count,first=struct.unpack_from('>II',data,at+6)
            if count>50000:raise ValueError('RCC 子节点过多')
            for i in range(count):node(first+i,path,depth+1)
        else:
            offset=struct.unpack_from('>I',data,at+10)[0];pos=contents+offset
            if pos+4>names:raise ValueError('RCC 数据越界')
            length=struct.unpack_from('>I',data,pos)[0]
            if pos+4+length>names or length>LIMIT:raise ValueError('RCC 文件截断')
            raw=data[pos+4:pos+4+length]
            if flags&1:
                if len(raw)<4:raise ValueError('RCC 压缩记录截断')
                expected=struct.unpack_from('>I',raw)[0]
                if expected>LIMIT:raise ValueError('RCC 解压结果过大')
                decompressor=zlib.decompressobj();raw=decompressor.decompress(raw[4:],expected+1)
                if len(raw)!=expected or not decompressor.eof:raise ValueError('RCC 压缩长度不符')
            if path.startswith('/PhotoLibrary/'):
                path=':/'+path[len('/PhotoLibrary/'):]
            result[path]=raw
    node(0,'',0)
    return result


def styled_svg(raw,fill,files,path):
    """Preserve SVG contours and gradient overlays, add saved tint beneath tint masks."""
    if len(raw)>LIMIT or b'<!ENTITY' in raw.upper():raise ValueError('不支持的 SVG')
    root=ET.fromstring(raw)
    svg='{http://www.w3.org/2000/svg}'
    if root.tag!=svg+'svg':raise ValueError('不是 SVG 根节点')
    root.set('preserveAspectRatio','none')
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',str(fill)):fill=None
    tint_masks=0
    for parent in list(root.iter()):
        for child in list(parent):
            local=child.tag.split('}')[-1]
            if local in ('script','foreignObject'):
                parent.remove(child);continue
            for key in list(child.attrib):
                if key.lower().startswith('on'):del child.attrib[key]
            if local=='image':
                key=next((k for k in child.attrib if k.split('}')[-1]=='href'),None)
                href=child.get(key,'') if key else ''
                if href and not href.startswith('data:'):
                    target=str(PurePosixPath(path).parent/href)
                    asset=files.get(target)
                    if not asset:
                        parent.remove(child);continue
                    mime='image/png' if asset.startswith(b'\x89PNG') else 'image/jpeg' if asset.startswith(b'\xff\xd8\xff') else None
                    if not mime:
                        parent.remove(child);continue
                    child.set(key,f'data:{mime};base64,'+base64.b64encode(asset).decode())
            identity=child.get('id','')
            if fill and local in ('path','rect','circle','ellipse','polygon') and identity.startswith(('grad_', 'pure_')):
                under=copy.deepcopy(child)
                under.attrib.pop('id',None);under.set('style',f'fill:{fill};fill-opacity:1;opacity:1;stroke:none')
                parent.insert(list(parent).index(child),under);tint_masks+=1
    # These simple library frames are transparent borders with no tint-mask
    # path. Their saved color fills the background in the vendor editor.
    if fill and (path.endswith('/System Background-Standard/G.svg') or path.endswith('/System Button-Flat/Square.svg')) and not tint_masks:
        box=root.get('viewBox','0 0 280 86').replace(',',' ').split()
        if len(box)==4:
            rect=ET.Element(svg+'rect',dict(x=box[0],y=box[1],width=box[2],height=box[3],fill=fill))
            root.insert(0,rect)
    if fill and '/System Control Panel - Selector Switch/' in path and path.endswith('_2.svg') and not tint_masks:
        # This library stores selector body (_1) and handle (_2) as separate
        # layers. Keep the handle silhouette below highlights and the arrow.
        # The first path is a drop shadow extending past the disc. The st3
        # silhouette is the handle body; tinting the shadow creates overhang.
        first=next((child for child in root if child.tag==svg+'path' and child.get('class')=='st3'),None)
        if first is not None:
            under=copy.deepcopy(first);under.set('style',f'fill:{fill};fill-opacity:1;opacity:1;stroke:none')
            root.insert(list(root).index(first),under)
        body=next((child for child in root if child.tag==svg+'path' and child.get('class')=='st4'),None)
        if body is not None:
            # Selector handles do not use the grad_/pure_ naming convention.
            # The final body path carries the editor's saved tint, while its
            # cut-out and the preceding arrow/edge paths retain their detail.
            body.set('style',f'fill:{fill};fill-opacity:1;opacity:1')
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def load_system_assets(pages):
    candidates=[Path(os.environ['HECHUAN_HMI_RCC'])] if os.environ.get('HECHUAN_HMI_RCC') else []
    candidates.extend([Path('D:/HC_Touch_VPro/SystemPhotoRec.rcc'),Path('C:/HC_Touch_VPro/SystemPhotoRec.rcc')])
    source=next((p for p in candidates if p.is_file()),None)
    if source is None:return {},'本机未找到 SystemPhotoRec.rcc，厂家系统图片保持缺失提示'
    try:
        if source.stat().st_size>LIMIT:raise ValueError('RCC 超过读取上限')
        files=rcc_files(source.read_bytes())
    except (ValueError,UnicodeError,struct.error) as error:
        return {},'系统素材读取失败：'+str(error)
    needed=set()
    for page in pages:
        for obj in page['objects']:
            for item in obj['properties'].get('PBS',{}).get('IPC',[]):
                if isinstance(item,list) and len(item)>6 and isinstance(item[6],str) and item[6].startswith(':/PictureLibrary/'):
                    needed.add((item[6],str(item[4])))
                    if '/System Control Panel - Selector Switch/' in item[6] and item[6].endswith('_1.svg'):
                        companion=item[6][:-6]+'_2.svg'
                        if companion in files:needed.add((companion,str(item[4])))
    result={}
    for path,color in sorted(needed):
        raw=files.get(path)
        if not raw:continue
        mime='image/png' if raw.startswith(b'\x89PNG') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else None
        if path.lower().endswith('.svg'):
            try:raw=styled_svg(raw,color,files,path);mime='image/svg+xml'
            except (ValueError,ET.ParseError):continue
        if mime:
            result[path+'|'+color]={'mime':mime,'bytes':len(raw),'data':base64.b64encode(raw).decode('ascii'),'sha256':hashlib.sha256(raw).hexdigest()}
    return result,f'从本机 {source.name} 只读加载 {len(result)} 个所需系统图片状态；不执行厂家代码'
