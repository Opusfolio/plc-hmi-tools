"""Read-only PLC globals and XDPPro HMI_Label comparisons; never infer write permission."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import sys
from xml.etree import ElementTree as ET


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def globals_for(path):
    tools = Path(__file__).resolve().parents[1]
    if path.suffix.lower() == '.scprj':
        sys.path.insert(0, str(tools / 'scprj'))
        from project_view import Project
        project = Project.open(str(path))
        for table in project.configuration['global_tables']:
            for v in table['variables']:
                yield dict(table=table['name'], **{k: v.get(k) for k in ('name', 'type', 'address', 'offset', 'comment')})
    else:
        sys.path.insert(0, str(tools / 'xdp'))
        from xdp_core import load_project
        from catalog import Catalog
        catalog = Catalog(load_project(str(path)), programs_only=True)
        for key, node in catalog.by_id.items():
            parent = catalog.by_id.get(node.parent)
            if not parent or parent.parent != 'globals' or node.member in catalog._locked:
                continue
            base = catalog._elements[key].find('BaseInfo')
            if base is None:
                continue
            explicit = base.findtext('VarMap')
            cached = base.findtext('VarAnonMapAddr')
            yield dict(plc=Path(node.member).parent.name.upper(), table=catalog._elements[node.parent].findtext('GVTName'),
                       name=base.findtext('VarName'), type=base.findtext('VarType'), address=explicit or cached,
                       explicit=explicit, cached=cached, comment=base.findtext('VarComment'),
                       forbid_raw=base.findtext('IsForbid'), property_raw=base.findtext('VarProperty'))


def labels(raw):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f'标签 XML 无效: {exc}') from exc
    if root.tag != 'HMI_Label' or not root.findtext('Header/ProjectName'):
        raise ValueError('只接受带项目名的 HMI_Label 导出')
    index = defaultdict(list)
    for table in root.findall('Table'):
        for var in table.findall('Variable'):
            key = (table.get('plc'), table.get('name'), var.get('name'))
            stack = [(key, var)]
            while stack:
                path, node = stack.pop()
                if len(path) > 64 or not all(path):
                    raise ValueError('标签路径缺失或层级过深')
                index[path].append({k: node.get(k) for k in ('type', 'mapAddress', 'modBusAddress')})
                stack.extend((path + (child.get('name'),), child) for child in node.findall('Element'))
    return root.findtext('Header/ProjectName'), index


def lookup(path, tags, names):
    before = digest(path)
    rows = list(globals_for(path))
    if digest(path) != before:
        raise ValueError('读取期间 PLC 已变化')
    result = dict(path=str(path), sha256=before, total=len(rows), access='未由变量表证明 HMI 读写权限；仅核对，不授权写入')
    if tags:
        raw = tags.read_bytes()
        project, index = labels(raw)
        result.update(export_project=project, export_sha256=sha256(raw).hexdigest(), filename_matches=project == path.stem)
    selected = defaultdict(list)
    for row in rows:
        key = tuple(row.get(k) for k in ('plc','table','name'))
        full = '/'.join(x for x in key if x)
        if tags:
            found = index.get(key, [])
            row['export'] = found
            row['exact_export_match'] = bool(project == path.stem and len(found) == 1 and all(key)
                and row['type'] and row['address'] and found[0]['type'] == row['type']
                and found[0]['mapAddress'] == row['address'])
        row['qualified'] = full
        for name in {full, row['name']}:
            selected[name].append(row)
    if tags:
        for key, found in index.items():
            if len(key) <= 3:
                continue
            full = '/'.join(key)
            if full not in names and key[-1] not in names:
                continue
            parent = selected['/'.join(key[:3])]
            for entry in found:
                candidate = dict(qualified=full, export=entry, source='仅导出成员，PLC 未独立证明成员地址',
                                 exact_export_match=False, parent_matches=len(parent)==1 and parent[0]['exact_export_match'])
                for name in (full, key[-1]):
                    selected[name].append(candidate)
    result['queries'] = [dict(variable=n, match_count=len(selected[n]), candidates=selected[n]) for n in dict.fromkeys(names)]
    return result
