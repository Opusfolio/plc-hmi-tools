"""Verify an inventory of SCPrj originals and record decoded instruction locations."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from instructions import SOFTWARE, instruction_sites, reference
from project_view import Project


def inspect_file(path, expected_sha, names):
    project = Project.open(path)
    if project.container["file_sha256"] != expected_sha:
        raise ValueError(f"{path} 与旧清单 SHA256 不符")
    counts = defaultdict(Counter)
    examples = {}
    for _, site in instruction_sites(project):
        node = site.get("node")
        if node:
            key = node.get("name", "")
            kind = "lad_nodes"
            example = dict(block=site["block"], network=site["network"], node_id=node.get("id"),
                           instance=node.get("instance"), offset=node.get("offset"))
        else:
            key = site.get("name") or site.get("declared_type") or site["call"]
            kind = "st_operators" if "operator" in site else "st_calls"
            example = dict(block=site["block"], line=site["line"], column=site["column"],
                           token=site.get("call", site.get("operator")))
        name = names.get(key.casefold())
        if name:
            counts[name][kind] += 1
            examples.setdefault(name, example)
    if sha256(path.read_bytes()).hexdigest() != expected_sha:
        raise ValueError(f"{path} 在检查期间变化")
    info = dict(path=path.as_posix(), sha256=expected_sha, original_unchanged=True,
                metadata=project.configuration["metadata"], blocks=len(project.programs),
                instructions={k:dict(counts[k], example=examples[k]) for k in sorted(counts)})
    return info, counts


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=f"{SOFTWARE}，从工作区根目录核对逐文件清单中的 SCPrj")
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--file-records", type=Path, required=True, help="输出含工程路径和首个位置的 JSON")
    parser.add_argument("--observations", type=Path, required=True, help="输出去除工程名称的统计 JSON")
    args = parser.parse_args()
    outputs = (args.file_records.resolve(), args.observations.resolve())
    if outputs[0] == outputs[1] or args.inventory.resolve() in outputs or any(p.suffix.lower() != ".json" for p in outputs):
        parser.error("两个验证输出须为不同的 JSON 路径，并与原始清单分开。")
    names = {r["name"].casefold():r["name"] for r in reference()["instructions"]}
    inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig"))
    files = []
    observations = defaultdict(Counter)
    seen = set()
    for row in inventory:
        if row["格式"] != "scprj":
            continue
        file, counts = inspect_file(Path(row["路径"]), row["SHA256"], names)
        files.append(file)
        if row["SHA256"] in seen:
            continue
        seen.add(row["SHA256"])
        for name, found in counts.items():
            observations[name].update(found)
            observations[name]["different_sha256"] += 1
    data = {k:dict(status="在真实工程中定位至调用语法、ST 运算符或 LAD 节点。", **v)
            for k,v in sorted(observations.items())}
    write(args.file_records, dict(software=SOFTWARE, source_inventory=args.inventory.as_posix(), files=files))
    write(args.observations, dict(software=SOFTWARE, files=len(files), distinct_sha256=len(seen),
          method="每条指令在每个 SHA256 去重统计工程数；LAD 按调用节点，ST 分列直接调用、已声明标量实例与可判定的运算符。",
          observations=data))


if __name__ == "__main__":
    main()
