import unittest

from format_reader import read_string
from writer import cstring


class SourceEncodingTests(unittest.TestCase):
    def test_mfc_lengths_count_utf16_code_units(self):
        for units, header_size in [(254, 4), (255, 6), (65533, 6), (65534, 10), (65535, 10)]:
            with self.subTest(units=units):
                text = "a" * (units - 2) + "🙂"
                record = cstring(text)
                self.assertEqual(len(record), header_size + units * 2)
                self.assertEqual(read_string(record, 0).text, text)
