"""Read an SCPrj container and its length-prefixed Unicode CString records.

This module handles the on-disk container and serialization only. Named
objects, code blocks and access settings are interpreted at a higher level.
Offsets are byte offsets in the uncompressed archive; end offsets are exclusive.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import struct
from typing import Iterator
import zlib


MAGIC = bytes.fromhex("45 36 27 18")
STRING_MARK = bytes.fromhex("ff fe ff")
MAX_ARCHIVE_SIZE = 256 * 1024 * 1024
CHUNK = 128 * 1024


class FormatError(ValueError):
    """The container is invalid or its version is unsupported."""


@dataclass(frozen=True, slots=True)
class TextRecord:
    offset: int
    end: int
    text: str


def read_string(data: bytes, offset: int) -> TextRecord | None:
    """Read one Unicode MFC CString at offset, including empty strings."""
    if offset < 0 or not data.startswith(STRING_MARK, offset):
        return None
    cursor = offset + len(STRING_MARK)
    if cursor >= len(data):
        return None
    size = data[cursor]
    cursor += 1
    if size == 0xFF:
        # MFC stores the number of UTF-16 code units as BYTE, WORD, DWORD,
        # or (for an extended archive) QWORD, with all-ones escape values.
        for width in (2, 4, 8):
            if cursor + width > len(data):
                return None
            size = int.from_bytes(data[cursor:cursor + width], "little")
            cursor += width
            if size < (1 << (width * 8)) - 1:
                break
    end = cursor + size * 2
    if end > len(data):
        return None
    try:
        text = data[cursor:end].decode("utf-16-le")
    except UnicodeDecodeError:
        return None
    return TextRecord(offset, end, text)


def iter_strings(data: bytes) -> Iterator[TextRecord]:
    """Yield valid marked records in file order, retaining original whitespace."""
    cursor = 0
    while True:
        start = data.find(STRING_MARK, cursor)
        if start < 0:
            return
        record = read_string(data, start)
        if record is None:
            cursor = start + 1
        else:
            yield record
            cursor = record.end


def native_mask(file_size: int) -> int:
    """Mask used by Sysctrl Studio for the length field and the zlib stream."""
    if file_size < 10:
        raise FormatError("工程文件过短。")
    return sum(int(digit) for digit in str(file_size - len(MAGIC)))


def load_container(path: str | Path, *, max_size: int = MAX_ARCHIVE_SIZE) -> tuple[bytes, dict]:
    """Read the original file once and return its payload and container metadata."""
    if max_size <= 0:
        raise ValueError("max_size must be positive")
    with Path(path).open("rb") as file:
        header = file.read(10)
        if len(header) != 10 or header[:4] != MAGIC:
            raise FormatError("无法识别此 .scprj 文件头。")
        digest = hashlib.sha256(header)
        mask = native_mask(os.fstat(file.fileno()).st_size)
        table = bytes(value ^ mask for value in range(256))
        expected = struct.unpack("<I", header[4:8].translate(table))[0]
        prefix = header[8:10].translate(table)
        if prefix[0] != 0x78 or int.from_bytes(prefix, "big") % 31 or prefix[1] & 0x20:
            raise FormatError("按工程文件长度校验时未识别到有效的 zlib 封装。")
        if not (0 < expected <= max_size):
            raise FormatError(f"工程声明的解压长度为 {expected} 字节，支持上限为 {max_size} 字节。")
        inflater = zlib.decompressobj()
        raw = bytearray()
        compressed_size = len(prefix)
        piece = prefix
        while piece:
            if inflater.eof:
                raise FormatError("压缩流结束后仍有数据。")
            try:
                raw.extend(inflater.decompress(piece, expected - len(raw) + 1))
            except zlib.error as exc:
                raise FormatError("工程压缩流或校验和无效。") from exc
            if len(raw) > expected or inflater.unconsumed_tail:
                raise FormatError("解压长度超出工程头的声明。")
            if inflater.unused_data:
                raise FormatError("压缩流结束后仍有数据。")
            original = file.read(CHUNK)
            digest.update(original)
            piece = original.translate(table)
            compressed_size += len(piece)
            # A zlib stream can be slightly larger than the original.
            if compressed_size > max_size + max_size // 100 + CHUNK:
                raise FormatError("压缩输入超过限制。")
        if not inflater.eof or len(raw) != expected:
            raise FormatError("工程压缩流不完整或解压长度不匹配。")
        if raw[:len(STRING_MARK)] != STRING_MARK:
            raise FormatError("未知的工程归档格式。")
        archive = bytes(raw)
        vendor = read_string(archive, 0)
        if not vendor or vendor.text != "Sysctrl Studio":
            raise FormatError("缺少 Sysctrl Studio 工程标识。")
        return archive, {"file_sha256": digest.hexdigest(), "file_bytes": compressed_size + 8,
                         "header_hex": header[:8].hex(" "), "magic": MAGIC.hex(" "),
                         "compression": "zlib", "compressed_offset": 8,
                         "compressed_bytes": compressed_size, "declared_archive_bytes": expected,
                         "payload_adler32": f"{zlib.adler32(archive):08x}"}


def decode_project(path: str | Path, *, max_size: int = MAX_ARCHIVE_SIZE) -> bytes:
    """Return the verified complete archive, or raise FormatError on failure."""
    return load_container(path, max_size=max_size)[0]
