"""Read stored control captions and unambiguous string-library references."""
from collections import defaultdict
import json


def items(value):
    if isinstance(value, dict):
        value = value.get('$values')
    return value if isinstance(value, list) else []


def library_index(payloads):
    context = json.loads(payloads.get('ContextGroup/Context', b'{}'))
    tables = context.get('DataTables') if isinstance(context, dict) else None
    index = defaultdict(list)
    if not isinstance(tables, dict):
        return index
    label = tables.get('StrLabelDT')
    status = tables.get('StrStatusDT')
    for table in items(label.get('StrLabelTBs') if isinstance(label, dict) else None):
        if not isinstance(table, dict) or type(table.get('TableId')) is not int:
            continue
        for row in items(table.get('Rows')):
            if not isinstance(row, dict) or type(row.get('RowId')) is not int:
                continue
            key = ('row', table['TableId'], row['RowId'])
            index[key].append([items(row.get('Langs'))])
    for row in items(status.get('StringStatusDt') if isinstance(status, dict) else None):
        if not isinstance(row, dict) or type(row.get('Id')) is not int:
            continue
        key = ('status', row['Id'])
        index[key].append([items(state) for state in items(row.get('Langs'))])
    return index


def caption_records(prop, library):
    result = []

    def visit(node, path):
        if isinstance(node, list):
            for i, child in enumerate(node):
                visit(child, [*path, i])
        elif isinstance(node, dict):
            if isinstance(node.get('DefaultText'), list):
                record = dict(path=path, stored=node['DefaultText'], visible=node.get('IsTextVisble'))
                key = None
                if type(node.get('TableNo')) is int and node['TableNo'] >= 0 and type(node.get('RowNo')) is int:
                    key = ('row', node['TableNo'], node.get('RowNo'))
                elif type(node.get('Id')) is int and node['Id'] >= 0 and node.get('LabelName'):
                    key = ('status', node['Id'])
                if key:
                    record['library_ref'] = key
                    matches = library.get(key, [])
                    if len(matches) == 1:
                        record['state_languages'] = matches[0]
                result.append(record)
            for name, child in node.items():
                if isinstance(child, (dict, list)):
                    visit(child, [*path, name])

    visit(prop, [])
    return result
