"""Find HMI control candidates using one native-format reader per process."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3
import sys


def query(controls, fields, args):
    editable = defaultdict(list)
    for field in fields:
        editable[field['page'], field['object_id']].append({
            key: field[key] for key in ('field', 'value', 'kind', 'minimum', 'maximum', 'choices',
                                        'max_length', 'utf16_bytes', 'pattern') if key in field})
    matches = []
    for control in controls:
        if args.page is not None and control['page'] != args.page:
            continue
        if args.object_id is not None and control['object_id'] != args.object_id:
            continue
        if args.name is not None and control.get('name') != args.name:
            continue
        if args.type is not None and str(control.get('type', '')) != args.type:
            continue
        if args.text is not None and not any(args.text.casefold() in text.casefold()
                                             for text in control['texts']):
            continue
        if args.at is not None:
            x, y = args.at
            if not any(left <= x < left+w and top <= y < top+h for left, top, w, h in control['bounds']):
                continue
        matches.append(dict(control, fields=editable[control['page'], control['object_id']]))
    return matches


def main():
    parser = argparse.ArgumentParser(description='按所属画面、已存文字、控件编号或画布坐标查询候选控件及可写字段。')
    parser.add_argument('project', type=Path)
    parser.add_argument('--page', type=int, help='保存控件的画面编号')
    parser.add_argument('--object-id', help='当前快照的精确控件编号')
    parser.add_argument('--name', help='精确控件名（仅提供名称的格式）')
    parser.add_argument('--type', help='精确控件类型或原始类型编号')
    parser.add_argument('--text', help='已解析的保存文字包含此文本')
    parser.add_argument('--at', type=int, nargs=2, metavar=('X','Y'), help='保存的控件矩形包含该点')
    parser.add_argument('--limit', type=int, default=20, help='最多返回多少个候选，默认 20')
    parser.add_argument('--offset', type=int, default=0, help='跳过的候选数量')
    args = parser.parse_args()
    if args.offset < 0 or args.limit < 1:
        parser.error('offset 须非负，limit 须大于零')
    folders = {'.xjp': 'xjp', '.hmi': 'hechuan-hmi'}
    ext = args.project.suffix.lower()
    if ext not in folders:
        parser.error('支持 .xjp 和 .hmi')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / folders[ext]))
    if ext == '.xjp':
        from xjp_writer import read_controls
    else:
        from writer import read_controls
    try:
        digest, controls, fields = read_controls(args.project, args.page)
        matches = query(controls, fields, args)
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        parser.exit(1, str(error) + '\n')
    result = dict(source_sha256=digest, match_count=len(matches), offset=args.offset,
                  candidates=matches[args.offset:args.offset + args.limit])
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
