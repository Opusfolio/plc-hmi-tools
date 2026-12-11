"""Ordinary XJP save-envelope compatibility; no vendor DLL execution."""
import hashlib
import io
import struct
import unittest
import zipfile
from xjp_envelope import EnvelopeError, inspect_header, unwrap_xjp, wrap_xjp, _aes_cbc, _version_parameters


def make_wrapped(payload, version=1):
    """Synthetic fixture only: wrap supplied bytes with the verified format."""
    salt = bytes(range(16))
    derived = hashlib.pbkdf2_hmac('sha1', _version_parameters()[str(version)].encode('utf-8'), salt, 10000, 48)
    header = b'AESENC' + struct.pack('<6i', version, 256, 128, 16, 1, 2) + salt + derived[32:] + b'\0\0'
    cipher = _aes_cbc(payload, derived[:32], derived[32:], decrypt=False)
    return header + cipher


def fixture(version=1):
    content = io.BytesIO()
    with zipfile.ZipFile(content, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('PageScreens/1', '{"WinId":1,"WinName":"fixture"}')
    plain = content.getvalue()
    return make_wrapped(plain, version), plain


class EnvelopeTests(unittest.TestCase):
    def test_standard_nist_aes256_cbc_known_answer(self):
        # NIST SP800-38A F.2.5/F.2.6 AES-256-CBC, first two complete blocks.
        key = bytes.fromhex('603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4')
        iv = bytes.fromhex('000102030405060708090a0b0c0d0e0f')
        cipher = bytes.fromhex('f58c4c04d6e5f1ba779eabfb5f7bfbd69cfc4e967edb808d679f777bc6702c7d')
        plain = bytes.fromhex('6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51')
        self.assertEqual(_aes_cbc(cipher, key, iv, padded=False), plain)
        self.assertEqual(_aes_cbc(plain, key, iv, decrypt=False, padded=False), cipher)

    def test_plain_zip_and_both_supported_versions(self):
        for version in (0, 1):
            wrapped, expected = fixture(version)
            self.assertEqual(inspect_header(wrapped).version, version)
            self.assertEqual(unwrap_xjp(wrapped), expected)
            self.assertIs(unwrap_xjp(expected), expected)
            with zipfile.ZipFile(io.BytesIO(unwrap_xjp(wrapped))) as archive:
                self.assertIsNone(archive.testzip())

    def test_public_wrapper_roundtrip_and_fresh_salt(self):
        _,plain=fixture()
        for version in (0,1):
            first,second=wrap_xjp(plain,version),wrap_xjp(plain,version)
            self.assertNotEqual(first[30:46],second[30:46])
            self.assertEqual(inspect_header(first).version,version)
            self.assertEqual(unwrap_xjp(first),plain)
        with self.assertRaises(EnvelopeError):wrap_xjp(b'not a ZIP')

    def test_truncated_header_and_body_rejected(self):
        wrapped, _ = fixture()
        for length in (6, 30, 63, 64, len(wrapped)-1):
            with self.subTest(length=length), self.assertRaises(EnvelopeError):
                unwrap_xjp(wrapped[:length])

    def test_unknown_version_not_treated_as_user_password(self):
        wrapped, _ = fixture()
        altered = bytearray(wrapped)
        struct.pack_into('<i', altered, 6, 99)
        with self.assertRaisesRegex(EnvelopeError, '版本'):
            unwrap_xjp(bytes(altered))

    def test_invalid_algorithm_and_reserved_fields_rejected(self):
        wrapped, _ = fixture()
        for offset, value in ((10, 128), (14, 256), (18, 0), (22, 2), (26, 1), (62, 1)):
            altered = bytearray(wrapped)
            if offset == 62: altered[offset] = value
            else: struct.pack_into('<i', altered, offset, value)
            with self.subTest(offset=offset), self.assertRaises(EnvelopeError):
                unwrap_xjp(bytes(altered))

    def test_wrong_iv_and_salt_rejected_before_aes(self):
        wrapped, _ = fixture()
        for offset in (30, 46):
            altered = bytearray(wrapped); altered[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaisesRegex(EnvelopeError, 'IV'):
                unwrap_xjp(bytes(altered))

    def test_bad_pkcs7_padding_rejected(self):
        key, iv = bytes(range(32)), bytes(range(16))
        cipher = bytearray(_aes_cbc(b'0123456789abcdef', key, iv, decrypt=False))
        # A full padding block ends in 0x10; flip previous ciphertext byte so
        # its final plaintext byte becomes 0x90, an impossible PKCS7 length.
        cipher[-17] ^= 0x80
        with self.assertRaises(EnvelopeError): _aes_cbc(bytes(cipher), key, iv)

    def test_unknown_plain_data_gives_format_error(self):
        with self.assertRaisesRegex(EnvelopeError, '不能据此认定工程设置了密码'):
            unwrap_xjp(b'not an XJP archive')


if __name__ == '__main__': unittest.main()
