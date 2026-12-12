"""信捷 XDP 工程命令行。"""

import argparse
import json
from pathlib import Path
import sys
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from catalog import Catalog
from instruction_reference import VENDOR_VERSION, occurrences, occurrences_many, reference, wire_occurrences
from workflow import apply_manifest, export_bundle, field_rows
from xdp_core import load_project


def emit(text):
    if sys.stdout.isatty():
        sys.stdout.write(text)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=f"信捷工程工具 · 制作依据 {VENDOR_VERSION}。")
    parser.add_argument("--version", action="version", version=VENDOR_VERSION)
    parser.add_argument("project", type=Path, nargs="?", help="输入 .xdp 工程，查询手册时可省略")
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--summary", action="store_true", help="工程概览与 ST 块列表（默认）")
    view.add_argument("--json", action="store_true", help="输出工程对象索引（UTF-8 JSON）")
    view.add_argument("--object", metavar="ID", help="查看索引中的对象详情")
    view.add_argument("--fields", metavar="归档成员", help="列出该成员可修改的配置字段与原值")
    view.add_argument("--block", metavar="块名", help="查看指定 ST 块的正文")
    view.add_argument("--blocks", action="store_true", help="返回程序块及主梯形图入口的精简 JSON 索引")
    view.add_argument("--instructions", action="store_true", help="列出版本化指令/功能块索引和厂家来源")
    view.add_argument("--instruction", metavar="NAME", help="精确查询一条指令的用法与厂家证据")
    view.add_argument("--find-instruction", metavar="NAME", action="append",
                      help="定位 LAD 助记符和 ST 调用、声明或文字，可重复给出多个名称")
    parser.add_argument("--calls-only", action="store_true", help="仅列出 ST 调用")
    parser.add_argument("--instance", help="按 ST 实例名或带下标的实例表达式筛选调用")
    view.add_argument("--wire-code", metavar="N", type=int, help="按 CompressLines 原始线码定位梯形图单元")
    parser.add_argument("--in-block", help="限定指令或线码查询，ST 可用 plc/块名，LD 用 --blocks 返回的 id")
    view.add_argument("--export", metavar="解析.zip", type=Path, help="导出完整解析包")
    view.add_argument("--apply", metavar="清单.json", type=Path,
                      help="写入新副本，须提供 source_sha256 和每项 ST 的 expected_block_sha256")
    parser.add_argument("--block-out", type=Path, metavar="正文.st", help="将选中块导出为新的 UTF-8 文件")
    parser.add_argument("--out", type=Path, metavar="副本.xdp", help="修改后的新工程路径")
    args = parser.parse_args()
    if bool(args.apply) != bool(args.out):
        parser.error("--apply 和 --out 必须一起使用。")
    if args.block_out and not args.block:
        parser.error("--block-out 必须与 --block 一起使用。")
    if args.in_block is not None and args.find_instruction is None and args.wire_code is None:
        parser.error("--in-block 必须与 --find-instruction 或 --wire-code 一起使用。")
    if (args.calls_only or args.instance is not None) and not args.find_instruction:
        parser.error("--calls-only 和 --instance 仅适用于 --find-instruction。")
    try:
        if args.instructions or args.instruction is not None:
            result=reference(args.instruction)
            if args.project is not None and args.instruction is not None:
                result["project_occurrences"]=occurrences(load_project(args.project),args.instruction)
            emit(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return
        if args.project is None:
            parser.error("此操作需要 .xdp 工程。")
        project = load_project(args.project)
        if args.find_instruction is not None:
            result = occurrences_many(project, args.find_instruction, args.in_block,
                                      calls_only=args.calls_only, instance=args.instance)
            emit(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        elif args.wire_code is not None:
            emit(json.dumps(wire_occurrences(project, args.wire_code, args.in_block),
                            ensure_ascii=False, indent=2) + "\n")
        elif args.apply:
            print(apply_manifest(project, args.apply, args.out, require_hashes=True))
        elif args.export:
            print(export_bundle(project, args.export))
        elif args.fields:
            emit(json.dumps(field_rows(project, args.fields), indent=2, ensure_ascii=False) + "\n")
        elif args.block:
            source = project.get_block(args.block).source
            if args.block_out:
                with args.block_out.open("xb") as output:
                    output.write(source.encode("utf-8"))
            else:
                emit(source)
        else:
            catalog = Catalog(project, programs_only=args.blocks)
            if args.blocks:
                nodes = catalog.index()
                hashes = {block.key: block.source_sha256 for block in project.blocks}
                programs = [n for n in nodes if n['parent'] == 'programs']
                for node in programs:
                    if node['block'] in hashes:
                        node['block_sha256'] = hashes[node['block']]
                emit(json.dumps(dict(source_sha256=project.sha256,
                                     programs=programs,
                                     entry=[n for n in nodes if n['parent'] == 'entry']),
                                ensure_ascii=False, indent=2) + "\n")
            elif args.object:
                emit(catalog.detail(args.object) + "\n")
            elif args.json:
                emit(json.dumps(catalog.index(), indent=2, ensure_ascii=False) + "\n")
            else:
                emit(catalog.summary() + "\n")
                for block in project.blocks:
                    emit(f"  {block.key}  ({block.kind})\n")
    except (OSError, ValueError, KeyError, RuntimeError, ParseError, BadZipFile) as exc:
        parser.exit(1, f"处理失败：{exc}\n")


if __name__ == "__main__":
    main()
