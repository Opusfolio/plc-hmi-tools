"""Find HMI control candidates using one native-format reader per process."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3
import sys


def field_index(fields):
    editable = defaultdict(list)
    for field in fields:
        editable[field['page'], field['object_id']].append({
            key: field[key] for key in ('field', 'value', 'kind', 'minimum', 'maximum', 'choices',
                                        'max_length', 'utf16_bytes', 'pattern', 'requires_expected') if key in field})
    return editable


def action_matches(control, event, target):
    if event is None and target is None:
        return True
    if 'switch_to' in control:
        return event is None and control['switch_to'] == target
    # Both predicates must belong to the same action, even with multiple events.
    return any((event is None or action['event'] == event)
               and (target is None or action.get('numbered_target_page') == target)
               for action in control.get('actions', ()))


def read_snapshot(reader, project, queries):
    """Push only predicates shared by all lookups into the native reader."""
    def shared(key):
        values = {getattr(q, key) for q in queries}
        return values.pop() if len(values) == 1 else None

    page = shared('page')
    if project.suffix.lower() == '.hmi':
        return reader(project, page, object_id=shared('object_id'), control_type=shared('type'))
    return reader(project, page)


def query(controls, editable, args):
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
        if args.intersects is not None:
            x, y, width, height = args.intersects
            if not any(left < x + width and top < y + height and left+w > x and top+h > y
                       for left, top, w, h in control['bounds']):
                continue
        if args.binding is not None or args.role is not None:
            if not any((args.role is None or b.get('role') == args.role) and
                       (args.binding is None or args.binding in (b.get('UsedLabelName'), b.get('address'),
                                                               str(b['Addr']) if 'Addr' in b else None))
                       for b in control.get('bindings', ())):
                continue
        if action_matches(control, args.event, args.switch_to):
            matches.append(control)
    candidates = [dict(c, fields=editable[c['page'], c['object_id']])
                  for c in matches[args.offset:args.offset + args.limit]]
    return dict(match_count=len(matches), offset=args.offset, candidates=candidates)


def binding_scope(controls, results):
    """Exact native shared references, not a conversion between address spaces."""
    def keys(b):
        if b.get('UsedLabelName'):
            yield ('label', b['UsedLabelName'])
        if type(b.get('reference')) is int:
            yield ('location', b['reference'])
        if all(b.get(k) is not None for k in ('DevId','DBId','StaNo','RegType','Addr','Addr2')):
            yield ('base', *(b[k] for k in ('DevId','DBId','StaNo','RegType','Addr','Addr2')))
        if all(b.get(k) is not None for k in ('driver','station','register','address')):
            yield ('display', *(b[k] for k in ('driver','station','register','address')))
    wanted = {key for r in results for c in r['candidates'] for b in c.get('bindings', ()) for key in keys(b)}
    index = defaultdict(list)
    for c in controls:
        for b in c.get('bindings', ()):
            for key in keys(b):
                if key in wanted:
                    index[key].append(dict(page=c['page'], object_id=c['object_id'], name=c.get('name'), role=b.get('role')))
    return [dict(key=k, count=len(rows), uses=rows) for k,rows in index.items()]


def filters():
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument('--page', type=int, help='保存控件的画面编号')
    parser.add_argument('--object-id', help='当前快照的精确控件编号')
    parser.add_argument('--name', help='精确控件名（仅提供名称的格式）')
    parser.add_argument('--type', help='精确控件类型或原始类型编号')
    parser.add_argument('--text', help='已解析的保存文字包含此文本')
    parser.add_argument('--at', type=int, nargs=2, metavar=('X','Y'), help='保存的控件矩形包含该点')
    parser.add_argument('--intersects', type=int, nargs=4, metavar=('X','Y','W','H'), help='检测拟新增矩形与保存外框的正面积交集')
    parser.add_argument('--event', choices=['PressStates', 'ReleaseStates'], help='信捷 XJP 按下或松开事件')
    parser.add_argument('--switch-to', type=int, help='XJP 或禾川 HMI 已解析的直接切页目标')
    parser.add_argument('--binding', help='精确标签全名或原生地址值（不换算站号或寄存器）')
    parser.add_argument('--role', help='同一绑定的原始 role')
    parser.add_argument('--limit', type=int, default=20, help='最多返回多少个候选，默认 20')
    parser.add_argument('--offset', type=int, default=0, help='跳过的候选数量')
    return parser


def read_queries(parser, options, args, ext):
    if args.batch is None:
        queries = [args]
    else:
        if any(getattr(args, k) != v for k, v in vars(options.parse_args([])).items()):
            parser.error('请在批量文件的每条查询中指定筛选条件和分页')
        rows = json.loads(args.batch.read_text(encoding='utf-8-sig'))
        if not isinstance(rows, list) or not rows:
            parser.error('批量文件应为非空的参数列表数组')
        queries = []
        for row in rows:
            if not isinstance(row, list) or not row or not all(isinstance(s, str) for s in row):
                parser.error('每条查询应为非空的命令行参数字符串数组')
            queries.append(options.parse_args(row))
    for item in queries:
        if item.offset < 0 or item.limit < 1:
            parser.error('offset 须非负，limit 须大于零')
        if item.intersects and min(item.intersects[2:]) < 1:
            parser.error('--intersects 仅支持 XJP 和禾川 HMI，宽高须为正数')
        if item.event is not None and ext != '.xjp':
            parser.error('--event 只适用于 XJP')
        if args.unique and item.offset:
            parser.error('--unique 需要从首个候选开始核对')
    return queries


def main():
    options = filters()
    parser = argparse.ArgumentParser(parents=[options],
        description='按画面和已存属性定位控件。依据 TouchWin Pro 2.4.1.260820r、HC Touch VPro 1.3.68。')
    parser.add_argument('project', type=Path)
    parser.add_argument('--batch', type=Path, help='按 JSON 参数数组批量查询同一快照')
    parser.add_argument('--unique', action='store_true', help='任一查询总命中数不为 1 时输出候选并返回状态码 3')
    parser.add_argument('--binding-scope', action='store_true', help='查询本次显示候选的全工程已解析绑定引用')
    parser.add_argument('--plc', type=Path, help='配套 PLC 工程，只读变量核对')
    parser.add_argument('--variable', action='append', help='全局变量名或含表名的完整路径，可重复')
    parser.add_argument('--tags', type=Path, help='XDPPro HMI_Label 导出 XML')
    parser.add_argument('--projects', metavar='关键词', help='在指定目录中查找正式工程候选，不解析副本')
    args = parser.parse_args()
    if args.projects is not None:
        if not args.project.is_dir() or args.batch or args.plc or args.tags or args.variable or args.binding_scope or any(
                getattr(args, k) != v for k, v in vars(options.parse_args([])).items()):
            parser.error('--projects 仅接受工程目录、关键词和可选 --unique')
        import os
        paths = []
        def incomplete(error):
            parser.exit(1, f'目录扫描不完整，不能确认唯一工程：{error}\n')
        for base, dirs, files in os.walk(args.project, onerror=incomplete):
            dirs[:] = [d for d in dirs if not d.startswith('.') and not Path(base, d).is_symlink()
                       and not getattr(Path(base, d), 'is_junction', lambda: False)()]
            for name in files:
                p = Path(base, name)
                if p.suffix.lower() in ('.hmi', '.xjp') and args.projects.casefold() in str(p).casefold():
                    paths.append(str(p))
        sys.stdout.reconfigure(encoding='utf-8')
        print(json.dumps(dict(match_count=len(paths), candidates=sorted(paths)), ensure_ascii=False, indent=2))
        if args.unique and len(paths) != 1:
            parser.exit(3, '工程未唯一确定。\n')
        return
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
        queries = read_queries(parser, options, args, ext)
        digest, controls, fields = read_snapshot(read_controls, args.project,
                                                  [options.parse_args([])] if args.binding_scope else queries)
        editable = field_index(fields)
        by_page = defaultdict(list)
        if len(queries) > 1:
            for control in controls:
                by_page[control['page']].append(control)
        results = [query(by_page[q.page] if q.page is not None and len(queries) > 1 else controls,
                         editable, q) for q in queries]
        if bool(args.plc) != bool(args.variable) or args.tags and ext != '.xjp' or args.tags and not args.plc:
            parser.error('--plc 与 --variable 须配合使用；--tags 限配套 XDP 工程')
        if args.plc:
            if args.plc.suffix.lower() != {'.xjp': '.xdp', '.hmi': '.scprj'}.get(ext):
                parser.error('PLC 与 HMI 格式不对应')
            from variable_lookup import lookup
            plc = lookup(args.plc, args.tags, args.variable)
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        parser.exit(1, str(error) + '\n')
    result = dict(source_sha256=digest)
    if args.binding_scope:
        result['binding_scope'] = binding_scope(controls, results)
    results_to_check = results
    if args.plc:
        result['plc'] = plc
        results_to_check = results + plc['queries']
    if args.batch is None:
        result.update(results[0])
    else:
        result['results'] = results
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.unique and any(row['match_count'] != 1 for row in results_to_check):
        parser.exit(3, '目标未唯一确定，请核对各查询的 match_count 和候选。\n')


if __name__ == '__main__':
    main()
