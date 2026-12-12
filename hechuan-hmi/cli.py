import argparse
import json
import difflib
import sys
import sqlite3
from pathlib import Path
from reader import read_project
from control_guide import BASELINE, guide, locate, locate_setting

def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=BASELINE + ' 工程查看、控件定位与副本编辑')
    parser.add_argument('--version', action='version', version=BASELINE)
    parser.add_argument('project', type=Path, nargs='?')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--templates', action='store_true', help='列出可派生模板、原值、页面及直接引用，可按 --page/--object-id 筛选')
    modes.add_argument('--guide', nargs='?', const='', metavar='控件名', help='列出目录或读取一个控件的用法，无需工程')
    modes.add_argument('--find-control', nargs='?', const='', metavar='控件名或对象名', help='按软件名或对象树编号准确查询')
    modes.add_argument('--find-setting', metavar='工程设置名', help='按厂家名称在工程中定位已核实的设置表和记录')
    parser.add_argument('--record-id', help='限定 --find-setting 返回的精确记录号，例如 1 或 OPA')
    parser.add_argument('--page', type=int, help='画面编号')
    parser.add_argument('--at', nargs=2, type=int, metavar=('X','Y'), help='列出包含此点的所有对象')
    parser.add_argument('--object-id', help='工程 element_table.EID')
    parser.add_argument('--switch-to', type=int, help='功能键直接切换基本窗口的目标编号')
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--diff', type=Path, help='与另一份 .hmi 的已识别内容比较')
    parser.add_argument('--section', help='按分区完整名称或唯一子串查看')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--fields',action='store_true',help='供代理读取可编辑字段与源 SHA256')
    parser.add_argument('--edits',type=Path,help='白名单编辑清单 JSON 文件')
    parser.add_argument('--save-copy',type=Path,help='只新建 .hmi 副本，不覆盖')
    parser.add_argument('--expected-sha256',help='读取字段快照时的源文件 SHA256')
    args=parser.parse_args()
    if args.record_id is not None and args.find_setting is None:
        parser.error('--record-id 仅适用于 --find-setting')
    if args.templates or any(value is not None for value in (args.guide, args.find_control, args.find_setting)):
        if any((args.edits,args.save_copy,args.expected_sha256,args.fields,args.summary,args.json,args.diff,args.section,args.serve,args.open)):
            parser.error('控件查询与其他模式须分别调用')
        if args.guide is not None and (args.project or any(x is not None for x in (args.page,args.at,args.switch_to,args.object_id))):
            parser.error('--guide 只接受控件名称及可选 --out')
        if args.guide is None and not args.project:
            parser.error('查找工程对象或设置需要提供 .hmi 工程')
        if args.find_setting is not None and any(x is not None for x in (args.page,args.at,args.switch_to,args.object_id)):
            parser.error('画面对象定位条件仅适用于 --find-control')
        try:
            if args.templates:
                if args.at is not None or args.switch_to is not None:
                    parser.error('--templates 只接受 --page 和 --object-id 筛选')
                from creation import templates
                result = templates(args.project, args.page, args.object_id)
            elif args.guide is not None:
                result = guide(args.guide)
            elif args.find_setting is not None:
                result = locate_setting(args.project, args.find_setting, args.record_id)
            else:
                result = locate(args.project, args.find_control, page=args.page, point=args.at,
                                switch=args.switch_to, object_id=args.object_id)
            data = json.dumps(result, ensure_ascii=False, indent=2)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                with args.out.open('x', encoding='utf-8') as output:
                    output.write(data)
            else:
                print(data)
        except (OSError, ValueError, sqlite3.DatabaseError) as error:
            parser.error(str(error))
        return
    if not args.project:
        parser.error('需要提供工程或 --guide')
    if any(x is not None for x in (args.page,args.at,args.switch_to,args.object_id)):
        parser.error('定位条件需要 --find-control')
    writing=any((args.edits,args.save_copy,args.expected_sha256))
    if writing:
        if not all((args.edits,args.save_copy,args.expected_sha256)) or any((args.fields,args.summary,args.json,args.out,args.diff,args.section,args.serve,args.open)):
            parser.error('副本写入需同时提供 --edits、--save-copy、--expected-sha256，不能混合查看或导出选项')
        from writer import save_copy, _unique_keys
        try:
            edits = json.loads(args.edits.read_text(encoding='utf-8-sig'), object_pairs_hook=_unique_keys)
            report = save_copy(args.project, args.save_copy, edits, args.expected_sha256)
        except (ValueError,OSError,sqlite3.DatabaseError) as error:parser.error(str(error))
        print(json.dumps(report,ensure_ascii=False,indent=2));return
    if args.fields:
        if any((args.summary,args.json,args.diff,args.section,args.serve,args.open)):parser.error('--fields 不能混合其他查看模式')
        from writer import load_snapshot
        try:report=load_snapshot(args.project)
        except (ValueError,OSError,sqlite3.DatabaseError) as error:parser.error(str(error))
        text=json.dumps(report,ensure_ascii=False,indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True,exist_ok=True)
            with args.out.open('x',encoding='utf-8') as output:output.write(text)
        else:print(text)
        return
    if args.serve or args.open:
        from web_preview import serve
        serve(args.project, args.port, args.open)
        return
    report=read_project(args.project)
    report['software_baseline']=BASELINE
    if args.diff:
        other=read_project(args.diff)
        if report.get('skipped') or other.get('skipped'):
            text='加密交付版已跳过，不比较内容。'
        else:
            def snapshot(value):
                return dict(sections=value['sections'],resources={k:{p:v for p,v in r.items() if p!='data'} for k,r in value['resources'].items()})
            text=''.join(difflib.unified_diff(json.dumps(snapshot(report),ensure_ascii=False,indent=2,sort_keys=True).splitlines(True),json.dumps(snapshot(other),ensure_ascii=False,indent=2,sort_keys=True).splitlines(True),fromfile=args.project.name,tofile=args.diff.name)) or '已识别内容无变化；未知字段不能据此认定相同。'
    else:
        if args.section:
            sections = report['sections']
            matches = [args.section] if args.section in sections else [key for key in sections if args.section in key]
            if len(matches)!=1:parser.error(f'分区需唯一匹配，当前匹配 {len(matches)} 项')
            report={matches[0]:report['sections'][matches[0]]}
        elif args.summary or not args.json:
            report={k:v for k,v in report.items() if k not in ('sections','resources','system_resources','pages')}
        text=json.dumps(report,ensure_ascii=False,indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        with args.out.open('x',encoding='utf-8') as output:output.write(text)
    else:
        print(text)

if __name__=='__main__':main()
