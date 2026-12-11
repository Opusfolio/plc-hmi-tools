"""Read XDPPro project ST sources and write verified project copies."""

from __future__ import annotations

import copy
import hashlib
import io
import os
import re
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile


class XdpError(ValueError):
    """The project or requested change is not supported."""


@dataclass(frozen=True)
class Block:
    plc: str
    name: str
    kind: str
    source: str
    member: str
    index: int

    @property
    def key(self) -> str:
        return f"{self.plc}/{self.name}"

    @property
    def source_sha256(self) -> str:
        return hashlib.sha256(self.source.encode("utf-8")).hexdigest()


def _xml(archive: ZipFile, name: str) -> ET.Element:
    data = archive.read(name)
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise XdpError(f"{name} 不是有效的 XML：{exc}") from exc


def _blocks(archive: ZipFile, member: str, plc: str) -> list[Block]:
    root = _xml(archive, member)
    if root.tag != "SerialPOU":
        raise XdpError(f"{member} 的 POU 格式无法识别")
    result = []
    for idx, pou in enumerate(root.findall("STPOUList/POUInfo")):
        if pou.findtext("Language") != "ST":
            continue
        if pou.findtext("EncryptInfo/IsEncrypt") not in ("false", "0"):
            continue
        sources = pou.findall("SourceCode")
        if not sources:
            continue
        name = pou.findtext("Name")
        if not name or len(sources) != 1 or len(sources[0]):
            raise XdpError(f"{member} 包含无法识别的 ST 程序块")
        result.append(Block(plc, name, pou.findtext("Type", ""), sources[0].text or "", member, idx))
    return result


def _replace_sources(data: bytes, changes: dict[int, str]) -> bytes:
    """Locate exact UTF-8 element bounds via the parser (including empty tags).

    Avoid serializing the rest of the POU document: it also contains vendor
    declarations, compiled C and editor metadata with independent formatting.
    """
    parser = expat.ParserCreate()
    path = []
    pou_path = ["SerialPOU", "STPOUList", "POUInfo"]
    source_path = pou_path + ["SourceCode"]
    index = -1
    start_byte = 0
    replacements = []

    def start(tag, attrs):
        nonlocal index, start_byte
        path.append(tag)
        if path == pou_path:
            index += 1
        elif path == source_path and index in changes:
            if attrs:
                raise XdpError("暂不支持带属性的 SourceCode 节点")
            start_byte = parser.CurrentByteIndex

    def end(tag):
        if path == source_path and index in changes:
            opening = re.compile(rb"<SourceCode\s*(/?)>").match(data, start_byte)
            if opening is None:
                raise XdpError("无法定位 UTF-8 SourceCode 起始标签")
            value = escape(changes[index]).encode("utf-8")
            if opening.group(1):  # <SourceCode /> has no separate end tag.
                replacements.append((start_byte, opening.end(), b"<SourceCode>" + value + b"</SourceCode>"))
            else:
                stop = parser.CurrentByteIndex
                previous = data[opening.end():stop]
                if b"\r\n" in previous and b"\n" not in previous.replace(b"\r\n", b""):
                    value = value.replace(b"\n", b"\r\n")
                replacements.append((opening.end(), stop, value))
        path.pop()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(data, True)
    if len(replacements) != len(changes):
        raise XdpError("无法唯一定位全部待修改的 SourceCode")
    parts = []
    cursor = 0
    for start_byte, stop, content in replacements:
        parts.extend((data[cursor:start_byte], content))
        cursor = stop
    parts.append(data[cursor:])
    return b"".join(parts)


class Project:
    def __init__(self, path: Path, snapshot: bytes):
        self.path = path
        self._snapshot = snapshot
        self.sha256 = hashlib.sha256(snapshot).hexdigest()
        self.models: dict[str, str] = {}
        self._field_cache = {}
        blocks = []
        with ZipFile(io.BytesIO(snapshot)) as archive:
            names = archive.namelist()
            if len(set(names)) != len(names):
                raise XdpError("工程包包含重名条目")
            if "prjinfo.xmd" not in names:
                raise XdpError("无法识别 XDP 工程信息")
            info = _xml(archive, "prjinfo.xmd")
            if info.tag != "SeriableXDPProject":
                raise XdpError("无法识别 XDP 工程格式")
            self.version = info.findtext("XDPProVer", "")
            self.file_version = info.findtext("FileVersion", "")
            for member in names:
                match = re.fullmatch(r"(plc\d+)/poulist\.xmd", member, re.IGNORECASE)
                if not match:
                    continue
                plc = match.group(1)
                plc_info = f"{plc}/plcinfo.xmd"
                if plc_info in names:
                    self.models[plc] = _xml(archive, plc_info).findtext("VerInfo/SelInfo/ModelName", "")
                blocks.extend(_blocks(archive, member, plc))
        self.blocks = tuple(blocks)
        if len({b.key for b in blocks}) != len(blocks):
            raise XdpError("同一 PLC 内的 ST 程序块重名，无法唯一定位")

    def get_block(self, key_or_unique_name: str) -> Block:
        for block in self.blocks:
            if block.key == key_or_unique_name:
                return block
        matches = [block for block in self.blocks if block.name == key_or_unique_name]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise XdpError("多个 PLC 含有同名块，请使用 PLC/块名")
        raise XdpError(f"找不到可编辑的 ST 程序块：{key_or_unique_name}")

    def config_fields(self, member: str):
        from config_writer import editable_fields
        if member not in self._field_cache:
            with ZipFile(io.BytesIO(self._snapshot)) as archive:
                self._field_cache[member] = editable_fields(member, archive.read(member), archive.namelist())
        return self._field_cache[member]

    def write_copy(self, output: str | Path, changes: Mapping[str, str], config_changes=(),
                   *, globals=(), lad=(), imports=(), locals=(), native=()) -> Path:
        destination = Path(output).absolute()
        if destination.suffix.lower() != ".xdp":
            raise XdpError("输出文件需要使用 .xdp 扩展名")
        if destination.resolve() == self.path or destination.exists():
            raise FileExistsError(f"请选择新的副本文件名：{destination}")
        if self.path.read_bytes() != self._snapshot:
            raise XdpError("原工程自打开后已被修改，请重新打开")

        by_member = defaultdict(dict)
        expected = {b.key: b.source for b in self.blocks}
        seen = set()
        for key, value in changes.items():
            block = self.get_block(key)
            if block.key in seen:
                raise XdpError(f"重复指定块：{block.key}")
            seen.add(block.key)
            source = value.replace("\r\n", "\n").replace("\r", "\n")
            if block.source != source:
                expected[block.key] = source
                by_member[block.member][block.index] = source

        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, staged_name = tempfile.mkstemp(dir=destination.parent, suffix=".tmp")
        staged = Path(staged_name)
        try:
            with os.fdopen(fd, "wb") as stream, ZipFile(io.BytesIO(self._snapshot)) as original:
                intended = {name: _replace_sources(original.read(name), values)
                            for name, values in by_member.items()}
                if config_changes:
                    from config_writer import apply_config
                    apply_config(original, intended, config_changes)
                if globals or lad or locals:
                    from structure_edits import apply_structure
                    apply_structure(original, intended, globals, lad, locals)
                if imports:
                    from st_import import apply_imports
                    expected.update(apply_imports(original,intended,imports))
                if native:
                    from native_import import apply_native
                    for key,value in apply_native(original,intended,native).items():
                        if value is None:
                            expected.pop(key)
                        else:
                            expected[key]=value
                if intended:
                    with ZipFile(stream, "w") as copied:
                        copied.comment = original.comment
                        for entry in original.infolist():
                            data = intended[entry.filename] if entry.filename in intended else original.read(entry)
                            copied.writestr(copy.copy(entry), data)
                else:
                    stream.write(self._snapshot)
                stream.flush()
                with ZipFile(staged) as verified:
                    if verified.namelist() != original.namelist() or verified.comment != original.comment:
                        raise XdpError("工程包目录回读校验失败")
                    for name in original.namelist():
                        data = intended[name] if name in intended else original.read(name)
                        if verified.read(name) != data:
                            raise XdpError(f"{name} 内容回读校验失败")
            reopened = load_project(staged)
            if {b.key: b.source for b in reopened.blocks} != expected:
                raise XdpError("ST 正文回读校验失败")
            # Publish without replacing a file concurrently created by another writer.
            if self.path.read_bytes() != self._snapshot:
                raise XdpError("生成副本期间源工程已变化，请重新读取")
            if os.name == "nt":
                staged.rename(destination)
            else:
                os.link(staged, destination)
            return destination
        finally:
            staged.unlink(missing_ok=True)


def load_project(path: str | Path) -> Project:
    path = Path(path).resolve()
    try:
        return Project(path, path.read_bytes())
    except BadZipFile as exc:
        raise XdpError(f"XDP 工程包损坏或格式不支持：{path.name}") from exc
