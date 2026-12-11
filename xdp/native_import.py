"""Replace existing native POU/type records while retaining unrelated XML bytes."""
import copy
import re
import uuid
import json
from xml.etree import ElementTree as ET
from xml.parsers import expat


def signature(element):
    return (element.tag,element.attrib,(element.text or '').strip(),tuple(signature(c) for c in element))


def validate_type_declaration(name, old_text, new_text, replacement):
    """Allow one named STRUCT replacement in a shared table, preserving other text."""
    from st_import import clean
    pattern = re.compile(r'\bTYPE\s+'+re.escape(name)+r'\s*:\s*STRUCT\b[\s\S]*?\bEND_STRUCT\s*;?\s*END_TYPE\b', re.I)
    old = list(pattern.finditer(clean(old_text)))
    new = list(pattern.finditer(clean(new_text)))
    if len(old) != 1 or len(new) != 1:
        raise ValueError('类型文本需有唯一对应的STRUCT声明：'+name)
    a,b=old[0],new[0]
    if old_text[:a.start()]+old_text[a.end():] != new_text[:b.start()]+new_text[b.end():]:
        raise ValueError('类型替换不能同时改动其他声明或表外文本。')
    body=re.fullmatch(r'TYPE\s+\w+\s*:\s*STRUCT\b([\s\S]*?)END_STRUCT\s*;?\s*END_TYPE',new[0][0],re.I)[1]
    members=[]
    for statement in body.split(';'):
        if not statement.strip(): continue
        field=re.fullmatch(r'\s*(\w+)\s*:\s*(?:(ARRAY)\s*\[\s*0\s*\.\.\s*(\d+)\s*\]\s*OF\s*)?(\w+)\s*',statement,re.I)
        if not field:
            raise ValueError('共享类型表替换仅支持标量或从0开始的一维数组成员。')
        member,arr,last,typ=field.groups()
        members.append((member,typ+(f'[{int(last)+1}]' if arr else '')))
    xml_members=[(m.findtext('MemberName'),m.findtext('MemberType'))
                 for m in replacement.findall('TypeInfo/Members/MemberInfoStruct')]
    if members!=xml_members or len({m.casefold() for m,_ in members})!=len(members):
        raise ValueError('类型文本与原生结构成员不一致或重名。')


def replace_nodes(data, root, changes):
    parser=expat.ParserCreate()
    elements=iter(root.iter())
    stack=[]
    patches=[]
    def start(tag,attrs):
        stack.append((next(elements),parser.CurrentByteIndex))
    def end(tag):
        element,offset=stack.pop()
        if element not in changes:
            return
        opening_end=data.index(b'>',offset)+1
        stop=opening_end if data[offset:opening_end].rstrip().endswith(b'/>') else parser.CurrentByteIndex+len(tag.encode())+3
        replacement=changes[element]
        fragment=b''
        if replacement is not None:
            clone=copy.deepcopy(replacement)
            clone.tail=None
            fragment=ET.tostring(clone,encoding='utf-8')
        patches.append((offset,stop,fragment))
    parser.StartElementHandler=start
    parser.EndElementHandler=end
    parser.Parse(data,True)
    parents={child:parent for parent in root.iter() for child in parent}
    for old,new in changes.items():
        parent=parents[old]
        index=list(parent).index(old)
        parent.remove(old)
        if new is not None:
            parent.insert(index,new)
    for first,last,fragment in sorted(patches,reverse=True):
        data=data[:first]+fragment+data[last:]
    if signature(ET.fromstring(data))!=signature(root):
        raise ValueError('原生记录替换回读失败。')
    return data


def apply_native(archive,intended,items):
    if ET.fromstring(archive.read('prjinfo.xmd')).findtext('FileVersion')!='5':
        raise ValueError('原生记录替换仅支持版本5。')
    documents={}
    source_changes={}
    seen=set()
    def get(member):
        if member not in documents:
            raw=intended.get(member,archive.read(member))
            documents[member]=(raw,ET.fromstring(raw),{})
        return documents[member]
    def flush():
        for member,(raw,root,changes) in list(documents.items()):
            if changes:
                updated=replace_nodes(raw,root,changes)
                documents[member]=(updated,ET.fromstring(updated),{})
    for item in items:
        flush()
        if set(item)-{'kind','name','plc','xml','declaration'}:
            raise ValueError('原生替换清单存在未知字段。')
        kind=item.get('kind')
        name=item.get('name')
        plc=item.get('plc','plc1')
        if not isinstance(name,str) or not name.isidentifier() or not re.fullmatch(r'plc\d+',plc):
            raise ValueError('原生对象名称或PLC无效。')
        key=(plc,kind.replace('remove_',''),name)
        if key in seen:
            raise ValueError('同一对象不能重复替换或删除。')
        seen.add(key)
        if kind in ('pou','add_pou','remove_pou'):
            _,root,changes=get(plc+'/poulist.xmd')
            records=[p for p in root.findall('STPOUList/POUInfo') if p.findtext('Name')==name]
            if kind=='add_pou' and records:
                raise ValueError('新增ST块已存在：'+name)
            if kind!='add_pou' and len(records)!=1:
                raise ValueError('需唯一的已有ST块：'+name)
            if kind=='remove_pou':
                changes[records[0]]=None
                source_changes[plc+'/'+name]=None
                continue
            imported=ET.fromstring(item['xml'])
            if imported.tag!='SerialPOUFile' or imported.findtext('Encrypt')!='false':
                raise ValueError('需未加密的原生xpou文件。')
            candidates=imported.findall('CommonPOU/CommonInfoData')
            if len(candidates)!=1:
                raise ValueError('xpou必须包含一个普通POU。')
            block=copy.deepcopy(candidates[0])
            block.tag='POUInfo'
            if (block.findtext('Name')!=name or block.findtext('Language')!='ST' or
                block.findtext('Type')!='FunctionBlock' or block.findtext('EncryptInfo/IsEncrypt')!='false'):
                raise ValueError('导入名称、语言、类型或加密状态不符。')
            variables=block.findall('ParamVars/VarDataInfo/BaseInfo')
            names=[v.findtext('VarName','').casefold() for v in variables]
            if len(set(names))!=len(names) or not all(n.isidentifier() for n in names):
                raise ValueError('xpou变量名无效或重名。')
            if kind=='add_pou':
                from structure_edits import Document
                member=plc+'/poulist.xmd'
                doc=Document(documents[member][0])
                container=doc.root.find('STPOUList')
                if container is None:
                    raise ValueError('新增原生块需要已有STPOUList。')
                doc.append(container,block)
                updated=doc.render()
                documents[member]=(updated,ET.fromstring(updated),{})
            else:
                changes[records[0]]=block
            source_changes[plc+'/'+name]=block.findtext('SourceCode','')
        elif kind=='move_instances':
            from instance_move import move_instances
            move_instances(get, plc, name, ET.fromstring(item['xml']))
        elif kind=='append_global_instances':
            from instance_move import append_instances
            append_instances(get, plc, name, ET.fromstring(item['xml']))
        elif kind=='rename_pous':
            from pou_rename import rename_pous
            source_changes.update(rename_pous(archive, get, plc, ET.fromstring(item['xml'])))
        elif kind=='real_types':
            member=plc+'/usertypelist.xmd'
            raw,root,changes=get(member)
            records=[t for t in root.findall('UserTypeTableList/UserStructTypeTable') if t.findtext('UserStructListTableName')==name]
            payload=ET.fromstring(item['xml'])
            if len(records)!=1 or payload.tag!='UserStructTypeTable':
                raise ValueError('REAL类型转换需要唯一匹配的类型表。')
            expected=copy.deepcopy(records[0])
            for field in expected.iter('MemberType'):
                field.text=re.sub(r'\bLREAL\b','REAL',field.text or '')
            text=expected.find('TextOfTextEditor')
            if text is not None: text.text=re.sub(r'\bLREAL\b','REAL',text.text or '')
            expected.find('NeedRecompile').text='true'
            if signature(payload)!=signature(expected):
                raise ValueError('REAL转换不能同时改动其他类型内容。')
            changes[records[0]]=payload
        elif kind=='library':
            from structure_edits import Document
            member=plc+'/libusinginfo.xmd'
            raw,root,changes=get(member)
            payload=ET.fromstring(item['xml'])
            if (payload.tag!='IECPOULibraryUsingInfo' or payload.findtext('Name')!=name
                or not payload.findtext('Version')):
                raise ValueError('库引用记录无效。')
            matches=[r for r in root.findall('LibraryInfo/IECPOULibraryUsingInfo') if r.findtext('Name')==name]
            if matches:
                if len(matches)!=1 or matches[0].findtext('Version')!=payload.findtext('Version'):
                    raise ValueError('已有库引用版本与请求不一致。')
            else:
                doc=Document(raw)
                container=doc.root.find('LibraryInfo')
                if container is None:
                    raise ValueError('缺少库引用容器。')
                doc.append(container,payload)
                updated=doc.render()
                documents[member]=(updated,ET.fromstring(updated),{})
        elif kind=='axis_config':
            import base64
            import struct
            member=plc+'/configmodule/axisconfig.xmd'
            raw,root,changes=get(member)
            payload=ET.fromstring(item['xml'])
            old_axes=root.findall('AxisList/SingleAxisSaveData')
            axes=payload.findall('AxisList/SingleAxisSaveData')
            if payload.tag!=root.tag or len(axes)!=len(old_axes)+1:
                raise ValueError('虚拟轴扩展须保留已有轴并只新增一个。')
            if any(signature(a)!=signature(b) for a,b in zip(old_axes,axes)):
                raise ValueError('虚拟轴扩展不能同时修改原轴。')
            for index,axis in enumerate(axes):
                reg=next((r for r in axis.findall('RegData/SaveRegData') if r.findtext('RegIndex')=='8000'),None)
                if (axis.findtext('AxisIndex')!=str(index) or axis.findtext('AxisVarName')!=f'BMC_Axis{index:03d}'
                    or reg is None or struct.unpack('<H',base64.b64decode(reg.findtext('Data')))[0]!=1):
                    raise ValueError('轴序号、引用名或虚拟轴类型不符。')
            count=next(r for r in payload.findall('SystemSaveData/SaveRegData') if r.findtext('RegIndex')=='810')
            if struct.unpack('<H',base64.b64decode(count.findtext('Data')))[0]!=len(axes):
                raise ValueError('控制轴数与配置不一致。')
            documents[member]=(ET.tostring(payload,encoding='utf-8',xml_declaration=True),payload,{})
        elif kind in ('add_type','global_table','global','system_axis'):
            from structure_edits import Document
            member=plc+('/usertypelist.xmd' if kind=='add_type' else '/globalvartablelist.xmd')
            raw,root,changes=get(member)
            payload=ET.fromstring(item['xml'])
            doc=Document(raw)
            if kind=='add_type':
                if payload.tag!='UserStructTypeInfo' or payload.findtext('TypeInfo/TypeName')!=name:
                    raise ValueError('新增类型名不符。')
                if any(t.text==name for t in root.iter('TypeName')):
                    raise ValueError('新增类型重名。')
                tables=doc.root.findall('UserTypeTableList/UserStructTypeTable')
                if len(tables)!=1:
                    raise ValueError('新增类型需要唯一类型表。')
                table=tables[0]
                doc.append(table.find('UserStructTypeList'),payload)
                text=table.find('TextOfTextEditor')
                doc.set_text(text,(text.text or '')+'\n'+item['declaration'])
                doc.set_text(table.find('NeedRecompile'),'true')
            elif kind=='global_table':
                if payload.tag!='GVT' or payload.findtext('GVTName')!=name or payload.findtext('GVTClassify')!='GTV_DEFAULT':
                    raise ValueError('新增全局变量表无效。')
                if any(t.text==name for t in root.iter('GVTName')):
                    raise ValueError('全局变量表重名。')
                existing={(n.text or '').casefold() for n in root.iter('VarName')}
                names=[(n.text or '').casefold() for n in payload.iter('VarName')]
                if len(names)!=len(set(names)) or existing.intersection(names):
                    raise ValueError('新增全局变量名称冲突。')
                doc.append(doc.root.find('GlobalVarTableList'),payload)
            elif kind=='system_axis':
                if (payload.tag!='VarDataInfo' or payload.findtext('BaseInfo/VarName')!=name or
                    payload.findtext('BaseInfo/VarType')!='BMC_AXIS_REF' or payload.findtext('BaseInfo/IsSysVar')!='true'
                    or not re.fullmatch(r'BMC_Axis\d{3}',name)):
                    raise ValueError('系统轴引用记录无效。')
                if any(v.text==name for v in root.iter('VarName')):
                    raise ValueError('系统轴引用重名。')
                tables=[t for t in doc.root.findall('GlobalVarTableList/GVT') if t.findtext('GVTName')=='_SYS_AXIS']
                if len(tables)!=1:
                    raise ValueError('需唯一系统轴变量表。')
                doc.append(tables[0].find('GlobalVars'),payload)
            else:
                if payload.tag!='VarDataInfo' or payload.findtext('BaseInfo/VarName')!=name:
                    raise ValueError('全局变量记录名称不符。')
                records=[v for v in root.findall('.//GlobalVars/VarDataInfo') if v.findtext('BaseInfo/VarName')==name]
                if len(records)!=1:
                    raise ValueError('需唯一已有全局变量。')
                # 数组扩容同时同步文本视图，避免切换声明模式后恢复旧的数组上限。
                before=records[0].findtext('BaseInfo/VarType','')
                after=payload.findtext('BaseInfo/VarType','')
                old_array=re.fullmatch(r'(\w+)\[(\d+)\]',before)
                new_array=re.fullmatch(r'(\w+)\[(\d+)\]',after)
                if before!=after and old_array and new_array and old_array[1]==new_array[1]:
                    table=next(t for t in root.findall('GlobalVarTableList/GVT') if records[0] in list(t.find('GlobalVars')))
                    text=table.find('TextOfTextEditor')
                    if text is not None and (text.text or '').strip():
                        pattern=r'(?m)(^\s*'+re.escape(name)+r'\s*:\s*)([^;]+)(;)'
                        matches=list(re.finditer(pattern,text.text))
                        if len(matches)!=1:
                            raise ValueError('数组调整需要唯一对应文本声明：'+name)
                        old_decl=f'ARRAY[0..{int(old_array[2])-1}]OF{old_array[1]}'
                        if re.sub(r'\s+','',matches[0][2]).casefold()!=old_decl.casefold():
                            raise ValueError('数组原文本声明与表格记录不一致：'+name)
                        replacement=copy.deepcopy(text)
                        replacement.text=re.sub(pattern,lambda m:m[1]+f'ARRAY[0..{int(new_array[2])-1}] OF {new_array[1]}'+m[3],text.text)
                        changes[text]=replacement
                changes[records[0]]=payload
                continue
            updated=doc.render()
            documents[member]=(updated,ET.fromstring(updated),{})
        elif kind=='main_entry':
            payload=ET.fromstring(item['xml'])
            if (payload.tag!='MainEntry' or payload.attrib or len(payload)!=4
                    or {c.tag for c in payload}!={'PreviousInstance','InstanceName','TypeName','TableName'}
                    or any(len(c) or c.attrib for c in payload)):
                raise ValueError('主入口需明确旧实例、新实例、POU类型和用户变量表。')
            old_name=payload.findtext('PreviousInstance','')
            new_name=payload.findtext('InstanceName','')
            type_name=payload.findtext('TypeName','')
            table_name=payload.findtext('TableName','')
            if (name!=new_name or not all(x.isidentifier() for x in [old_name,new_name,type_name,table_name])
                    or old_name==new_name):
                raise ValueError('主入口实例名称或类型无效。')
            member=plc+'/globalvartablelist.xmd'
            _,root,changes=get(member)
            records=[v for v in root.findall('.//GlobalVars/VarDataInfo') if v.findtext('BaseInfo/VarName')==old_name]
            if (len(records)!=1 or records[0].findtext('BaseInfo/IsSysVar')!='false'
                    or any((v.text or '').casefold()==new_name.casefold() for v in root.iter('VarName'))):
                raise ValueError('主入口需要唯一用户实例，且新实例名不能冲突。')
            tables=[t for t in root.findall('GlobalVarTableList/GVT') if t.findtext('GVTName')==table_name and t.findtext('GVTClassify')=='GTV_DEFAULT']
            if len(tables)!=1:
                raise ValueError('主入口目标用户变量表不存在。')
            _,pous,_=get(plc+'/poulist.xmd')
            if len([p for p in pous.findall('STPOUList/POUInfo') if p.findtext('Name')==type_name and p.findtext('Type')=='FunctionBlock'])!=1:
                raise ValueError('主入口POU类型不存在。')
            if any(re.search(r'(?<!\w)'+re.escape(old_name)+r'(?!\w)',p.findtext('SourceCode','')) for p in pous.findall('STPOUList/POUInfo')):
                raise ValueError('旧入口还被ST正文引用，需先明确处理调用方。')
            # 只替换已核对的、主梯形图中的单个常通POU调用，并同步主模块镜像。
            for ladder_member,path in [(plc+'/ladnodes_instlist.xmd','LadNodes/CompressLadNodes'),
                                       (plc+'/ladmodules.xmd','LadModuleInfos/LadModuleInfo/LadNodes/CompressLadNodes')]:
                _,ladder,ladder_changes=get(ladder_member)
                nodes=ladder.findall(path)
                matches=[n for n in nodes if old_name+'\t(\t)' in (n.text or '')]
                if len(matches)!=1:
                    raise ValueError('主梯形图及镜像需各有唯一的旧POU调用。')
                old_node=matches[0];text=old_node.text or ''
                if (text.count(old_name+'\t(\t)')!=1 or len(text.strip().splitlines())!=1
                        or 'LD\tSM0,' not in text or text.count(',45,')!=1):
                    raise ValueError('仅支持单网络SM0常通POU入口，不改动其他梯形图。')
                new_node=copy.deepcopy(old_node);new_node.text=text.replace(old_name+'\t(\t)',new_name+'\t(\t)')
                ladder_changes[old_node]=new_node
            record=copy.deepcopy(records[0]);base=record.find('BaseInfo')
            base.find('VarName').text=new_name;base.find('VarType').text=type_name
            for child in list(base):
                if child.tag=='VarAnonMapAddr':base.remove(child)
            atom=base.find('VarValue')
            if atom is not None:
                value=json.loads(atom.text or '{}');value.update(DataName=new_name,DataType=type_name,Childs=[])
                atom.text=json.dumps(value,ensure_ascii=False,separators=(',',':'))
            comment=base.find('VarComment')
            if comment is not None:comment.text='ST主程序入口实例，由主梯形图SM0每扫描调用'
            childs=record.find('Childs')
            if childs is not None:childs.clear()
            # 同步移除源表中唯一、无初值的普通标量实例声明，其他文本保持。
            old_type=records[0].findtext('BaseInfo/VarType','')
            for table in root.findall('GlobalVarTableList/GVT'):
                declaration=table.find('TextOfTextEditor')
                text=table.findtext('TextOfTextEditor','')
                references=re.findall(r'(?<!\w)'+re.escape(old_name)+r'(?!\w)',text)
                if references:
                    pattern=r'(?m)^[ \t]*'+re.escape(old_name)+r'[ \t]*:[ \t]*'+re.escape(old_type)+r'[ \t]*;[ \t]*(?:\r?\n|$)'
                    if len(references)!=1 or len(re.findall(pattern,text))!=1:
                        raise ValueError('旧入口文本声明不属于已确认的普通标量格式。')
                    replacement=copy.deepcopy(declaration);replacement.text=re.sub(pattern,'',text,count=1)
                    changes[declaration]=replacement
            changes[records[0]]=None
            flush()
            from structure_edits import Document
            raw,_,_=get(member);doc=Document(raw)
            table=next(t for t in doc.root.findall('GlobalVarTableList/GVT') if t.findtext('GVTName')==table_name)
            doc.append(table.find('GlobalVars'),record)
            text=table.find('TextOfTextEditor')
            if text is not None:
                if (text.text or '').strip():
                    raise ValueError('主入口目标表需为空声明，避免改动其他声明段。')
                doc.set_text(text,'VAR_GLOBAL\n    '+new_name+' : '+type_name+';\nEND_VAR\n')
            updated=doc.render();documents[member]=(updated,ET.fromstring(updated),{})
        elif kind=='rename_global_table':
            member=plc+'/globalvartablelist.xmd'
            _,root,changes=get(member)
            tables=root.findall('GlobalVarTableList/GVT')
            records=[t for t in tables if t.findtext('GVTName')==name and t.findtext('GVTClassify')=='GTV_DEFAULT']
            payload=ET.fromstring(item['xml'])
            target=(payload.text or '').strip()
            if (len(records)!=1 or payload.tag!='GVTName' or len(payload) or payload.attrib
                    or not target.isidentifier() or target==name):
                raise ValueError('变量表重命名需要唯一用户表及有效的新GVTName。')
            if any((t.findtext('GVTName') or '').casefold()==target.casefold() for t in tables):
                raise ValueError('目标变量表名称已存在。')
            changed=copy.deepcopy(records[0].find('GVTName'));changed.text=target
            changes[records[0].find('GVTName')]=changed
            # 文件夹中若引用该变量表，同步重命名引用，保持原分类结构。
            folder_member=plc+'/gloalfolderlist.xmd'
            if folder_member in archive.namelist():
                _,folders,folder_changes=get(folder_member)
                for ref in folders.findall('.//ChildGlobalVarTables/string'):
                    if ref.text==name:
                        replacement=copy.deepcopy(ref);replacement.text=target
                        folder_changes[ref]=replacement
        elif kind=='pou_folders':
            member=plc+'/gloalfolderlist.xmd'
            _,root,changes=get(member)
            payload=ET.fromstring(item['xml'])
            original=root.find('GloalFolderList')
            updated=payload.find('GloalFolderList')
            if (root.tag!='SerialFolders' or root.findtext('Version')!='0' or original is None
                    or payload.tag!='SerialFolders' or payload.findtext('Version')!='0' or updated is None
                    or {e.tag for e in payload}!={'Version','GloalFolderList'}):
                raise ValueError('POU文件夹需要版本0的SerialFolders。')
            required={'Name','Type','CurDepth','ID','ChildFolders','ChildUserTypeTables',
                      'ChildGlobalVarTables','ChildPOUs','ChidPOULibrarys','POULibParentFolderIDs'}
            def validate_folders(container):
                names=set();ids=set();members=[]
                for folder in container:
                    if (folder.tag!='IECFolderLibrarySerializable' or len(folder)!=len(required)
                            or {c.tag for c in folder}!=required or folder.findtext('Type')!='143'
                            or folder.findtext('CurDepth')!='1' or folder.attrib):
                        raise ValueError('仅支持已确认的一级POU文件夹格式。')
                    caption=(folder.findtext('Name') or '').strip()
                    identifier=folder.findtext('ID','')
                    try:parsed_id=str(uuid.UUID(identifier))
                    except ValueError:raise ValueError('POU文件夹ID必须为UUID。')
                    if not caption or caption.casefold() in names or parsed_id in ids:
                        raise ValueError('POU文件夹名称或ID重复。')
                    names.add(caption.casefold());ids.add(parsed_id)
                    for tag in required-{'Name','Type','CurDepth','ID','ChildPOUs'}:
                        node=folder.find(tag)
                        if len(node) or (node.text or '').strip() or node.attrib:
                            raise ValueError('本次POU分类不能改动嵌套文件夹或其他对象分类。')
                    for ref in folder.find('ChildPOUs'):
                        if ref.tag!='string' or len(ref) or ref.attrib or not ref.text:
                            raise ValueError('POU文件夹引用格式无效。')
                        members.append(ref.text)
                if len({m.casefold() for m in members})!=len(members):
                    raise ValueError('同一POU不能重复分配文件夹。')
                return members
            validate_folders(original)
            members=validate_folders(updated)
            _,pous,_=get(plc+'/poulist.xmd')
            known={p.findtext('Name') for p in pous.findall('STPOUList/POUInfo')}
            if not set(members)<=known:
                raise ValueError('POU文件夹引用了不存在的程序块。')
            changes[original]=copy.deepcopy(updated)
        elif kind=='type':
            _,root,changes=get(plc+'/usertypelist.xmd')
            records=[r for r in root.findall('.//UserStructTypeInfo') if r.findtext('TypeInfo/TypeName')==name]
            tables=root.findall('UserTypeTableList/UserStructTypeTable')
            if len(records)!=1 or len(tables)!=1:
                raise ValueError('类型替换需要唯一类型表及唯一匹配的结构类型。')
            replacement=ET.fromstring(item['xml'])
            if replacement.tag!='UserStructTypeInfo' or replacement.findtext('TypeInfo/TypeName')!=name:
                raise ValueError('结构类型记录名称不匹配。')
            if len(tables[0].findall('UserStructTypeList/UserStructTypeInfo'))>1:
                validate_type_declaration(name,tables[0].findtext('TextOfTextEditor',''),item['declaration'],replacement)
            changes[records[0]]=replacement
            for tag,value in [('TextOfTextEditor',item['declaration']),('NeedRecompile','true')]:
                old=tables[0].find(tag)
                if old is None:
                    raise ValueError('类型表缺少必要字段。')
                new=copy.deepcopy(old)
                new.text=value
                changes[old]=new
        else:
            raise ValueError('未知的原生记录操作类型。')
    flush()
    for member,(raw,root,changes) in documents.items():
        intended[member]=raw
    return source_changes
