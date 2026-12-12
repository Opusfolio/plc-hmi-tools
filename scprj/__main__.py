import argparse
import sys
from instructions import VERSION_NOTE, find_instruction, instruction, reference


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=f"{VERSION_NOTE}。离线读取工程并将指定修改写入独立副本。")
    parser.add_argument("--version", action="version", version=VERSION_NOTE)
    parser.add_argument("project", nargs="?", help=".scprj 工程路径")
    parser.add_argument("--export", metavar="FILE.zip", help="直接导出解析包并退出")
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--instructions", action="store_true", help="列出厂家指令、功能块与 CNC 指令目录")
    view.add_argument("--instruction", metavar="NAME", help="按完整指令名查询用法、引脚、机型与出处")
    view.add_argument("--find-instruction", metavar="NAME", help="查 LAD 指令或实例、ST 调用、算术、逻辑或比较操作")
    view.add_argument("--summary", action="store_true", help="显示工程概览并退出")
    view.add_argument("--json", action="store_true", help="向标准输出写入 UTF-8 工程数据")
    view.add_argument("--block", metavar="NAME", help="向标准输出写入一个同名唯一的程序块")
    view.add_argument("--blocks", action="store_true", help="读取程序块目录和按存储顺序排列的任务调用")
    parser.add_argument("--network", type=int, action="append", help="指定 LAD 网络。配合 --pin-fields 可重复给出多个网络")
    parser.add_argument("--pin-fields", action="store_true", help="配合 --block、--network 列出功能块引脚写入选择器、类型和连线限制")
    parser.add_argument("--instance", help="精确筛选 --pin-fields 的实例名")
    parser.add_argument("--pin", help="精确筛选 --pin-fields 的引脚名")
    parser.add_argument("--block-out", metavar="文件.st", help="将 --block 的 ST 正文按原始换行写到新 UTF-8 文件")
    view.add_argument("--apply", metavar="变更.json", help="按清单修改 ST、功能块引脚或追加内部 BOOL、简单 LAD 网络。必填 source_sha256，各 ST 项另填 expected_block_sha256")
    parser.add_argument("--out", metavar="副本.scprj", help="--apply 生成的新工程路径")
    args = parser.parse_args()
    if args.instance is not None or args.pin is not None:
        if not args.pin_fields or args.instance == "" or args.pin == "":
            parser.error("--instance 和 --pin 需要 --pin-fields 及非空名称。")
    if args.instructions or args.instruction is not None:
        if args.project or args.export or args.network is not None or args.out or args.block_out or args.pin_fields:
            parser.error("指令资料独立于工程，请单独使用 --instruction 或 --instructions。")
        import json
        try:
            if args.instructions:
                db = reference()
                result = dict(software=db["software"], count=len(db["instructions"]),
                              instructions=[r["name"] for r in db["instructions"]])
            else:
                result = instruction(args.instruction)
            sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
        except (ValueError, OSError) as exc:
            parser.exit(1, str(exc) + "\n")
        return
    if bool(args.apply) != bool(args.out) or (args.apply and args.export):
        parser.error("--apply 与 --out 配合使用，写回与 --export 分开执行。")
    if args.block_out and not args.block:
        parser.error("--block-out 需要指定 --block。")
    if args.network is not None and (not args.block or min(args.network) < 1 or args.block_out):
        parser.error("--network 需要 --block 和从 1 开始的网络号，与 --block-out 分开使用。")
    if args.network and len(args.network) > 1 and not args.pin_fields:
        parser.error("一次读取多个网络需要 --pin-fields。")
    if args.network and len(args.network) != len(set(args.network)):
        parser.error("网络编号重复。")
    if args.pin_fields and args.network is None:
        parser.error("--pin-fields 需要 --block 与 --network。")
    if args.export or args.summary or args.json or args.block or args.blocks or args.apply or args.find_instruction is not None:
        if not args.project:
            parser.error("请提供 .scprj 工程路径")
        from project_view import Project, pretty
        try:
            if args.apply:
                from change_file import load_changes
                from writer import write_copy
                changes = load_changes(args.apply, require_hashes=True)
                print(write_copy(args.project, args.out, changes))
                return
            project = Project.open(args.project)
            if args.export:
                project.export(args.export)
            if args.summary or args.json or args.block or args.blocks or args.find_instruction is not None:
                if args.find_instruction is not None:
                    text = pretty(find_instruction(project, args.find_instruction))
                elif args.blocks:
                    text = pretty(project.block_index())
                elif args.summary:
                    text = project.summary()
                elif args.json:
                    text = pretty(project.report())
                else:
                    candidates = [p for p in project.programs if p["name"] == args.block]
                    if len(candidates) != 1:
                        parser.error(f"找到 {len(candidates)} 个同名程序块。可用 --json 查看全部程序块。")
                    block = candidates[0]
                    if args.network is not None:
                        networks = {}
                        for n in block.get("networks", []):
                            if n["number"] in networks:
                                parser.error("当前块的 LAD 网络编号不唯一。")
                            networks[n["number"]] = n
                        if any(number not in networks for number in args.network):
                            parser.error("当前块没有唯一匹配的 LAD 网络。")
                        view = dict(block=block["name"], block_sha256=project.lad_sha256(block),
                                    source_sha256=project.container["file_sha256"])
                        if args.pin_fields:
                            from lad_pins import fields
                            view["pin_fields"] = [
                                field for number in args.network
                                for field in fields(project, block, networks[number],
                                                    instance=args.instance, pin_name=args.pin)]
                            view["match_count"] = len(view["pin_fields"])
                        else:
                            view["network"] = networks[args.network[0]]
                        text = pretty(view)
                    elif args.block_out:
                        if "source" not in block:
                            parser.error("所选程序块没有可导出的 ST 正文。")
                        with open(args.block_out, "xb") as target:
                            target.write(block["source"].encode("utf-8"))
                        return
                    else:
                        text = block["source"] if "source" in block else pretty(block)
                if sys.stdout.isatty():
                    sys.stdout.write(text.replace("\r\n","\n"))
                else:
                    sys.stdout.buffer.write(text.encode("utf-8"))
        except Exception as exc:
            parser.exit(1, str(exc)+"\n")
    else:
        from desktop import run
        run(args.project)

if __name__ == "__main__":
    main()
