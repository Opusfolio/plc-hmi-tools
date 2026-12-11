"""Open an SCPrj file, assemble its decoded objects and export its complete payload."""
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import zipfile

from configuration import parse_configuration
from comm_details import enrich_configuration
from format_reader import load_container, iter_strings
from programs import extract_programs
from technology import parse_technology


LABELS = {
    "tasks": "任务", "global_tables": "全局变量表", "type_tables": "数据类型表",
    "axes": "运动轴", "network_nodes": "网络与通讯", "hardware_settings": "硬件配置",
    "hardware_parameters": "硬件参数", "traces": "跟踪", "cams": "电子凸轮",
    "cnc": "数控配置", "object_index": "工程对象索引",
}
NOTES = "工程对象按已识别的字段布局显示。未确认含义的专有字段可在原始归档中按偏移查看。梯形图的图形符号以已验证的类型为准。"


def pretty(value):
    return json.dumps(value, indent=2, ensure_ascii=False)


@dataclass
class Project:
    path: Path
    raw: bytes
    records: list
    configuration: dict
    programs: list
    container: dict

    @classmethod
    def open(cls, path):
        path = Path(path)
        raw, container = load_container(path)
        rows = list(iter_strings(raw))
        structural_errors = (ValueError, IndexError, struct.error, KeyError)
        try:
            config = parse_configuration(raw, rows)
        except structural_errors as exc:
            config = {key: [] for key in LABELS}
            config.update(metadata={"product": rows[0].text}, warnings=[f"配置字段布局未识别：{exc}"])
        try:
            enrich_configuration(raw, rows, config)
            config.update(parse_technology(raw, rows))
        except structural_errors as exc:
            config["warnings"].append(f"部分运动或通讯配置布局尚未识别：{exc}")
        for item in config.get("cams", []) + config.get("cnc", []):
            if "unparsed" in item:
                config["warnings"].append(f"{item.get('name','')}：{item['unparsed']}")
        try:
            programs = extract_programs(raw, rows)
        except structural_errors as exc:
            programs = []
            config["warnings"].append(f"程序块布局未识别：{exc}")
        counted = sum(row["kind"] == "Pou" for row in config["object_index"])
        if len(programs) != counted:
            config["warnings"].append(f"工程索引列出 {counted} 个 POU，程序块解析器识别了 {len(programs)} 个。")
        for block in programs:
            if block.get("status") == "unsupported":
                config["warnings"].append(f"{block['name']}：{block.get('reason','未识别的程序块')}")
            for net in block.get("networks", []):
                if net.get("layout") is None:
                    config["warnings"].append(f"{block['name']}：网络 {net['number']} 的连线尚未识别")
        return cls(path, raw, rows, config, programs, container)

    def report(self):
        return {"file": self.path.name, "container": self.container, "archive_bytes": len(self.raw),
                "archive_sha256": hashlib.sha256(self.raw).hexdigest(),
                "offset_unit": "bytes in archive.bin; range end is exclusive",
                "coverage_note": NOTES, "configuration": self.configuration, "programs": self.programs}

    def block_index(self):
        programs = []
        for block in self.programs:
            row = {k: block[k] for k in ("name", "language", "kind", "status", "offset")}
            if "source" in block:
                row["block_sha256"] = hashlib.sha256(block["source"].encode("utf-8")).hexdigest()
            if "networks" in block:
                row["network_count"] = len(block["networks"])
                row["block_sha256"] = self.lad_sha256(block)
            programs.append(row)
        return dict(source_sha256=self.container["file_sha256"], programs=programs,
                    tasks=self.configuration["tasks"], warnings=self.configuration["warnings"])

    def lad_sha256(self, block):
        return hashlib.sha256(self.raw[block["offset"]:block["end"]]).hexdigest()

    def summary_rows(self):
        config = self.configuration
        meta = config["metadata"]
        return [("归档版本", meta.get("archive_version", "未知")), ("保存软件", meta.get("saved_with", "未知")),
                ("控制器", meta.get("cpu_model", meta.get("cpu_id", "未知"))), ("程序块", len(self.programs)),
                ("任务", len(config["tasks"])), ("全局变量", sum(len(g["variables"]) for g in config["global_tables"])),
                ("归档大小", f"{len(self.raw):,} 字节")]

    def summary(self):
        config = self.configuration
        lines = [self.path.name, "", *(key + " " * (12 - 2 * len(key)) + str(value)
                                      for key, value in self.summary_rows()), "", NOTES]
        if config["warnings"]:
            lines.extend(["", "解析提示", *config["warnings"]])
        return "\n".join(lines)

    def export(self, destination):
        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(f"目标文件已存在：{destination}")
        # Build privately and publish only a finished archive; never overwrite another file.
        handle, name = tempfile.mkstemp(dir=destination.parent, suffix=".partial")
        os.close(handle)
        try:
            with zipfile.ZipFile(name, "w", compression=zipfile.ZIP_DEFLATED) as out:
                out.writestr("工程概览.txt", self.summary())
                out.writestr("工程.json", pretty(self.report()))
                out.writestr("archive.bin", self.raw)
                for index, program in enumerate(self.programs, 1):
                    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", program.get("name", "POU"))[:100].rstrip(" .")
                    prefix = f"POU/{index:03d}_{stem}"
                    if isinstance(program.get("source"), str):
                        out.writestr(prefix + ".st", program["source"])
                    elif program.get("networks"):
                        from ladder_draw import network_svg
                        out.writestr(prefix + ".ld.json", pretty(program["networks"]))
                        for net in program["networks"]:
                            if net.get("layout"):
                                out.writestr(f"{prefix}/网络_{net['number']:03d}.svg", network_svg(net["layout"]))
                with out.open("归档字段.jsonl","w") as index:
                    def put(v):
                        index.write((json.dumps(v, ensure_ascii=False) + "\n").encode("utf-8"))
                    cursor = 0
                    for row in self.records:
                        if cursor < row.offset:
                            put({"offset":cursor,"end":row.offset,"kind":"bytes"})
                        put({"kind":"text", **asdict(row)})
                        cursor = row.end
                    if cursor < len(self.raw):
                        put({"offset":cursor,"end":len(self.raw),"kind":"bytes"})
            # Both paths are on the same volume. Windows rename is atomic and refuses collisions.
            if os.name == "nt":
                os.rename(name, destination)
            else:
                os.link(name, destination)
        finally:
            Path(name).unlink(missing_ok=True)
