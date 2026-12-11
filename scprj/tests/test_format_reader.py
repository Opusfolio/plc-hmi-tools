"""Regression checks for the file wrapper and MFC string reader (stdlib only)."""
import struct
from pathlib import Path
import tempfile
import unittest
import zlib

from format_reader import MAGIC, STRING_MARK, FormatError, decode_project, iter_strings, read_string


def cstring(text, width=1):
    encoded = text.encode("utf-16-le")
    units = len(encoded) // 2
    escapes = {1: b"", 2: b"\xff", 4: b"\xff" * 3, 8: b"\xff" * 7}
    return STRING_MARK + escapes[width] + units.to_bytes(width, "little") + encoded


def wrapped(raw, mask=None, size=None):
    body = struct.pack("<I", len(raw) if size is None else size) + zlib.compress(raw)
    if mask is None:
        # Vendor mask is the sum of decimal digits for bytes following the magic.
        mask = sum(map(int, str(len(body))))
    table = bytes(i ^ mask for i in range(256))
    return MAGIC + body.translate(table)


class FileFormatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "新项目.scprj"
        self.producer = cstring("Sysctrl Studio")

    def decode(self, blob, **kwargs):
        self.path.write_bytes(blob)
        return decode_project(self.path, **kwargs)

    def test_changed_content_without_any_index(self):
        for text in ("首次创建", "不同的新源码🌱"):
            raw = self.producer + cstring(text)
            self.assertEqual(self.decode(wrapped(raw)), raw)
            self.assertEqual([record.text for record in iter_strings(raw)], ["Sysctrl Studio", text])

    def test_cstring_width_and_truncation(self):
        for width, text in ((1, ""), (1, "🧰中文"), (2, "a" * 255), (4, "a" * 65535), (8, "pass")):
            data = cstring(text, width)
            record = read_string(data, 0)
            self.assertEqual((record.offset, record.end, record.text), (0, len(data), text))
            self.assertIsNone(read_string(data[:-1], 0))
        partial = STRING_MARK + b"\xff\xfd\xff" + b"xx" + cstring("valid")
        self.assertEqual([rec.text for rec in iter_strings(partial)], ["valid"])

    def test_large_length_byte_and_checksum(self):
        raw = self.producer + bytes(16 * 1024 * 1024)
        self.assertEqual(self.decode(wrapped(raw)), raw)
        blob = bytearray(wrapped(self.producer))
        blob[-1] ^= 1
        with self.assertRaises(FormatError):
            self.decode(blob)

    def test_invalid_inputs(self):
        raw = self.producer
        blob = wrapped(raw)
        for problem in (blob[:-1], blob + b"x", b"PK\x03\x04" + blob[4:], wrapped(cstring("Other")),
                        wrapped(raw, size=len(raw) + 1), wrapped(raw, size=len(raw) - 1)):
            with self.subTest(problem=problem), self.assertRaises(FormatError):
                self.decode(problem)
        with self.assertRaises(FormatError):
            self.decode(blob, max_size=10)

    def test_valid_zlib_with_wrong_native_mask_is_rejected(self):
        raw = self.producer + cstring("错用修改前的掩码")
        with self.assertRaises(FormatError):
            self.decode(wrapped(raw, mask=0xff))


if __name__ == "__main__":
    unittest.main()
