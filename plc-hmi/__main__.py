"""Unified offline CLI. Load only the backend selected by the input suffix."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from plc_preview import scprj_changes, xdp_changes


ROOT = Path(__file__).resolve().parent.parent
BACKENDS = {".xdp": "xdp", ".scprj": "scprj", ".xjp": "xjp", ".hmi": "hechuan-hmi"}


def inspect_project(source, backend):
    option = "--blocks" if source.suffix.lower() in (".xdp", ".scprj") else "--fields"
    result = subprocess.run([sys.executable, "-X", "utf8", str(backend), str(source), option],
                            capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise ValueError(result.stderr.strip() or "读取工程失败")
    return json.loads(result.stdout)


def read_plan(path, expected, suffix):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    stored = data.get("source_sha256") if isinstance(data, dict) else None
    for digest in (stored, expected):
        if digest is not None and not (isinstance(digest, str) and re.fullmatch("[0-9a-fA-F]{64}", digest)):
            raise ValueError("源 SHA256 须为 64 位十六进制")
    if stored and expected and stored.lower() != expected.lower():
        raise ValueError("清单和命令行的源 SHA256 不一致")
    digest = stored or expected
    if not digest:
        raise ValueError("请从 inspect 取得 source_sha256，填入清单或通过 --expected-sha256 指定")
    if suffix in (".xjp", ".hmi"):
        if isinstance(data, dict):
            if set(data) - {"source_sha256", "edits"} or "edits" not in data:
                raise ValueError("HMI 清单应包含 edits 数组和源 SHA256")
            data = data["edits"]
        if not isinstance(data, list):
            raise ValueError("HMI 编辑项须为数组")
    else:
        if not isinstance(data, dict):
            raise ValueError("PLC 清单须为 JSON 对象")
        data["source_sha256"] = digest.lower()
    return data, digest.lower()


def write(source, target, data, digest, base_dir, preview):
    suffix = source.suffix.lower()
    if suffix == ".xdp":
        from workflow import apply_changes
        from xdp_core import load_project
        project = load_project(source)
        apply_changes(project, data, base_dir, target)
        if preview:
            return xdp_changes(project, target, data)
    elif suffix == ".scprj":
        from change_file import resolve_sources
        from writer import write_copy
        from project_view import Project
        data = resolve_sources(data, base_dir)
        original = Project.open(source) if preview else None
        if preview and original.container["file_sha256"] != digest:
            raise ValueError("源工程 SHA256 已变化")
        write_copy(source, target, data)
        if preview:
            return {"changes": scprj_changes(original, Project.open(target), data)}
    else:
        if suffix == ".xjp":
            from xjp_writer import save_copy
        else:
            from writer import save_copy
        result = save_copy(source, target, data, digest)
        return {"changes": result["changed"]}


def main():
    parser = argparse.ArgumentParser(prog="plc-hmi", description="按后缀读取、预览和修改 PLC / HMI 工程")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in (("inspect", "读取程序目录或可写字段及源 SHA256"),
                              ("preview", "在临时副本中验证修改并回读差异"),
                              ("apply", "写入并验证新的工程副本")):
        command = commands.add_parser(name, help=description)
        command.add_argument("project", type=Path)
        if name != "inspect":
            command.add_argument("--changes", required=True, type=Path, metavar="清单.json")
            command.add_argument("--expected-sha256", help="读取时的 SHA256，可替代清单内的 source_sha256")
        if name == "apply":
            command.add_argument("--out", type=Path, required=True, help="全新的同格式副本路径")
    args = parser.parse_args()
    suffix = args.project.suffix.lower()
    if suffix not in BACKENDS:
        parser.error("支持 .xdp、.scprj、.xjp、.hmi")
    backend = ROOT / BACKENDS[suffix]
    sys.path.insert(0, str(backend))
    try:
        if args.command == "inspect":
            report = inspect_project(args.project, backend)
        else:
            source = args.project
            data, digest = read_plan(args.changes, args.expected_sha256, suffix)
            report = dict(operation=args.command, format=suffix, source_sha256=digest)
            if args.command == "preview":
                with tempfile.TemporaryDirectory(prefix="plc-hmi-") as folder:
                    target = Path(folder) / "copy" / ("preview" + suffix)
                    report.update(write(source, target, data, digest, args.changes.parent, True))
            else:
                target = args.out
                if target.suffix.lower() != suffix or target.is_symlink() or target.exists():
                    raise ValueError("--out 必须是全新且后缀与源工程一致的文件")
                write(source, target, data, digest, args.changes.parent, False)
                report["output_path"] = str(target.absolute())
            report["verification"] = dict(file_readback="passed", vendor_open="not_run",
                                          offline_compile="not_run", device_run="not_run")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, ParseError, BadZipFile, sqlite3.Error) as error:
        parser.exit(1, f"处理失败：{error}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
