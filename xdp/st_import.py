"""Import scalar ST FB declarations and scalar structures into version-5 copies."""
import re
from xml.etree import ElementTree as ET
from structure_edits import Document


def clean(text):
    return re.sub(r'\(\*[\s\S]*?\*\)|//[^\n]*',
                  lambda m: ''.join('\n' if c=='\n' else ' ' for c in m[0]), text)


def declarations(text, scope):
    result=[]
    for line in clean(text).split(';'):
        if not line.strip():
            continue
        match=re.fullmatch(r'\s*(\w+)\s*:\s*(\w+)\s*',line)
        if not match:
            raise ValueError('导入仅支持无初值的标量声明：'+line.strip())
        name,typ=match.groups()
        if not name.isidentifier() or not typ.isidentifier():
            raise ValueError('无效的声明名称或类型。')
        result.append((scope,name,typ))
    if len({x[1].casefold() for x in result})!=len(result):
        raise ValueError('导入声明名称重复。')
    return result


def parse(source):
    stripped=clean(source).strip()
    header=re.match(r'FUNCTION_BLOCK\s+(\w+)\b',stripped)
    if header:
        name=header[1]
        # Find declaration boundaries in the original text, keeping implementation comments.
        start=re.search(r'\bFUNCTION_BLOCK\s+'+re.escape(name)+r'\b',clean(source)).end()
        pos=start
        variables=[]
        comments={}
        while True:
            section=re.match(r'\s*(VAR_INPUT|VAR_IN_OUT|VAR_OUTPUT|VAR)\b([\s\S]*?)\bEND_VAR\b',clean(source)[pos:])
            if not section:
                break
            variables.extend(declarations(section[2],section[1]))
            raw_section=source[pos:pos+section.end()]
            for m in re.finditer(r'(\w+)\s*:\s*\w+\s*;[^\S\n]*\(\*([^\n]*?)\*\)',raw_section):
                comments[m[1]]=m[2].strip()
            pos+=section.end()
        end=re.search(r'\bEND_FUNCTION_BLOCK\s*$',clean(source))
        if end is None or not variables or len({v[1].casefold() for v in variables})!=len(variables):
            raise ValueError('FB 声明不完整或重名。')
        return dict(kind='fb',name=name,variables=variables,comments=comments,source=source[pos:end.start()].strip()+'\n')
    match=re.fullmatch(r'TYPE\s+(\w+)\s*:\s*STRUCT\b([\s\S]*?)END_STRUCT\s*;?\s*END_TYPE',stripped)
    if match:
        return dict(kind='struct',name=match[1],variables=declarations(match[2],'MEMBER'),source=source)
    raise ValueError('仅支持 FUNCTION_BLOCK 或单个标量 STRUCT 类型。')


def sub(parent,tag,value=None):
    element=ET.SubElement(parent,tag)
    element.text=value
    return element


def apply_imports(archive,intended,items):
    if ET.fromstring(archive.read('prjinfo.xmd')).findtext('FileVersion')!='5':
        raise ValueError('ST 对象导入仅支持文件版本5。')
    docs={}
    imported=[]
    def get(member):
        if member not in docs:
            docs[member]=Document(intended.get(member,archive.read(member)))
        return docs[member]
    for item in items:
        if set(item)-{'source','plc'} or not isinstance(item.get('source'),str):
            raise ValueError('导入项应包含 source 和可选 plc。')
        plc=item.get('plc','plc1')
        definition=parse(item['source'])
        name=definition['name']
        pou=get(plc+'/poulist.xmd')
        types=get(plc+'/usertypelist.xmd')
        used={e.text.casefold() for d in (pou,types) for e in d.root.iter()
              if e.tag in ('Name','TypeName') and e.text}
        if name.casefold() in used:
            raise ValueError('导入对象重名：'+name)
        if definition['kind']=='fb':
            container=pou.root.find('STPOUList')
            if container is None:
                container=ET.Element('STPOUList')
                pou.append(pou.root,container)
            entry=ET.Element('POUInfo')
            sub(entry,'Name',name)
            info=sub(entry,'ExtendInfo')
            for key,val in [('Author',''),('Version','1.0.0'),('DateTime',''),('Comment','ST 导入')]:
                sub(info,key,val)
            params=sub(entry,'ParamVars')
            for scope,var,typ in definition['variables']:
                record=sub(params,'VarDataInfo')
                base=sub(record,'BaseInfo')
                for key,val in [('VarName',var),('VarClassify',scope),('NetworkPublicity','false'),
                                ('VarProperty','0'),('IsSysVar','false'),('VarType',typ),
                                ('VarMap',None),('VarComment',definition['comments'].get(var)),('IsForbid','false')]:
                    sub(base,key,val)
                sub(record,'Childs')
            for key,val in [('ID','0'),('ResultCode',None),('STResultCode',None),
                            ('SourceCode',definition['source']),('MarkerList',None),
                            ('Type','FunctionBlock'),('Language','ST'),('IsInternalEnable','false')]:
                sub(entry,key,val)
            encryption=sub(entry,'EncryptInfo')
            sub(encryption,'IsEncrypt','false')
            sub(encryption,'Password')
            sub(sub(entry,'TypeAttributes'),'CommentInfos')
            sub(entry,'Zoom','0')
            sub(entry,'StatementModel','false')
            pou.append(container,entry)
            imported.append((plc+'/'+name,definition['source']))
        else:
            tables=types.root.findall('UserTypeTableList/UserStructTypeTable')
            if len(tables)!=1:
                raise ValueError('需唯一的用户数据类型表。')
            table=tables[0]
            entry=ET.Element('UserStructTypeInfo')
            info=sub(entry,'TypeInfo')
            sub(info,'TypeName',name)
            sub(info,'TypeKind','Struct')
            members=sub(info,'Members')
            for _,var,typ in definition['variables']:
                member=sub(members,'MemberInfoStruct')
                sub(member,'MemberName',var)
                sub(member,'MemberType',typ)
                sub(member,'MemberComment','毫秒，范围 0～32767')
            sub(sub(info,'TypeAttributes'),'CommentInfos')
            sub(info,'TypeComment','气缸时间参数，单位 ms')
            types.append(table.find('UserStructTypeList'),entry)
            declaration=table.find('TextOfTextEditor')
            types.set_text(declaration,(declaration.text or '')+'\n'+definition['source'])
            types.set_text(table.find('NeedRecompile'),'true')
    for member,doc in docs.items():
        if doc.edits:
            intended[member]=doc.render()
    return dict(imported)
