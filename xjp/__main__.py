import argparse
import json
from pathlib import Path
import runpy
import sys
from xjp_reader import read_project, compare, write_export
from control_guide import find_controls, reference, vendor_version


def main():
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stderr, 'reconfigure'): sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=f'信捷 XJP 本地工程工具 · 制作依据 {vendor_version()}')
    parser.add_argument('--version', action='version', version=vendor_version())
    parser.add_argument('project', type=Path, nargs='?')
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--diff', type=Path, help='与另一个 XJP 版本比较')
    parser.add_argument('--section', help='查看分区，支持唯一名称片段')
    parser.add_argument('--out', type=Path, help='导出到新的文本文件；拒绝覆盖已有文件')
    parser.add_argument('--fields', action='store_true', help='列出允许编辑的既有元件字段')
    parser.add_argument('--edits', type=Path, help='本地 JSON 编辑清单，每项必填与快照同类型的 expected 原值')
    parser.add_argument('--save-copy', type=Path, help='另存为全新的 .xjp 副本')
    parser.add_argument('--expected-sha256', help='编辑读取时的源工程 SHA256；保存时必填')
    parser.add_argument('--guide', nargs='?', const='', metavar='名称', help='列出完整控件工具箱，或按软件名称、保存类型查用法')
    parser.add_argument('--find-control', nargs='?', const='', metavar='名称', help='在当前文件中按工具箱控件类型查找；省略名称包含其他类型')
    parser.add_argument('--page', type=int, help='限制控件所属画面')
    parser.add_argument('--at', type=int, nargs=2, metavar=('X','Y'), help='画布坐标，可命中多个重叠对象')
    parser.add_argument('--switch-to', type=int, metavar='N', help='仅选有“画面编号”直接切到已存在画面 N 的动作')
    parser.add_argument('--event', choices=['PressStates','ReleaseStates'], help='限制按下或释放事件')
    parser.add_argument('--object-id', help='按控件索引精确筛选，组合子项使用 0/1 格式')
    parser.add_argument('--references', action='store_true', help='列出全工程同目标直接切页动作和同文字库引用')
    parser.add_argument('--offset', type=int, help='跳过的控件候选数，默认 0')
    parser.add_argument('--limit', type=int, help='输出控件候选数，默认 20')
    parser.add_argument('--compose', type=Path, help='按原生模板清单追加控件或画面，只保存全新副本')
    args = parser.parse_args()
    if args.compose:
        if not (args.project and args.save_copy and args.expected_sha256) or any(
                v is not None and v is not False for k,v in vars(args).items()
                if k not in ('project','compose','save_copy','expected_sha256')):
            parser.error('--compose 仅与工程、--save-copy、--expected-sha256 一起使用')
        from xjp_writer import compose_copy, _unique_keys, _finite_float
        try:
            manifest = json.loads(args.compose.read_text('utf-8-sig'), object_pairs_hook=_unique_keys,
                                  parse_constant=_finite_float, parse_float=_finite_float)
            print(json.dumps(compose_copy(args.project, args.save_copy, manifest, args.expected_sha256),
                             ensure_ascii=False, indent=2))
            return
        except (OSError, ValueError, RecursionError) as error:
            parser.exit(1, str(error)+'\n')
    filters = (args.page, args.at, args.switch_to, args.event, args.offset, args.limit, args.object_id)
    if (args.references or any(f is not None for f in filters)) and args.find_control is None:
        parser.error('控件筛选选项须配合 --find-control')
    if args.guide is not None or args.find_control is not None:
        if any((args.summary, args.json, args.fields, args.edits, args.save_copy, args.expected_sha256,
                args.section, args.diff)):
            parser.error('控件资料、控件查找及其他工程操作请分别调用')
        try:
            if args.guide is not None:
                if args.project is not None or args.find_control is not None:
                    parser.error('--guide 独立查询资料，无需工程文件')
                result = reference(args.guide)
            else:
                if args.project is None:
                    parser.error('--find-control 需要工程文件')
                offset = 0 if args.offset is None else args.offset
                limit = 20 if args.limit is None else args.limit
                if offset < 0 or limit < 1:
                    parser.error('--offset 须非负，--limit 须大于零')
                result = find_controls(args.project, args.find_control, args.page, args.at,
                                       args.switch_to, args.event, offset, limit,
                                       object_id=args.object_id, references=args.references)
            output = json.dumps(result, ensure_ascii=False, indent=2)
            if args.out:
                write_export(args.out, output)
            else:
                print(output)
            return
        except (ValueError, OSError) as error:
            parser.exit(1, str(error) + chr(10))
    if args.project is None:
        runpy.run_path(str(Path(__file__).with_name('XJP工程工具.pyw')), run_name='__main__')
        return
    try:
        if args.save_copy or args.edits or args.expected_sha256:
            if not (args.save_copy and args.edits and args.expected_sha256):
                parser.error('保存需要同时提供 --edits、--save-copy、--expected-sha256')
            if args.diff or args.section or args.out or args.fields or args.json:
                parser.error('保存不能与读取、对比或导出选项混用')
            from xjp_writer import save_copy
            edits = json.loads(args.edits.read_text(encoding='utf-8-sig'))
            saved = save_copy(args.project, args.save_copy, edits, args.expected_sha256, require_expected=True)
            print(json.dumps(saved, ensure_ascii=False, indent=2))
            return
        if args.fields:
            if args.diff or args.section: parser.error('--fields 不能与 --diff/--section 混用')
            from xjp_writer import load_snapshot
            text = json.dumps(load_snapshot(args.project), ensure_ascii=False, indent=2)
            if args.out: write_export(args.out, text)
            else: print(text)
            return
        report = read_project(args.project)
        if args.section:
            sections = report['sections']
            matches = [args.section] if args.section in sections else [key for key in sections if args.section in key]
            if len(matches) != 1: parser.error(f'找到 {len(matches)} 个分区，请用更准确的名称')
            text = json.dumps(report['sections'][matches[0]], ensure_ascii=False, indent=2, sort_keys=True)
        elif args.diff:
            text = compare(report, read_project(args.diff))
        elif args.json:
            text = json.dumps(report, ensure_ascii=False, indent=2)
        else:
            text = json.dumps({k: report[k] for k in ('format', 'skipped', 'summary', 'warnings')}, ensure_ascii=False, indent=2)
        if args.out: write_export(args.out, text)
        else: print(text)
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + chr(10))


if __name__ == '__main__': main()
