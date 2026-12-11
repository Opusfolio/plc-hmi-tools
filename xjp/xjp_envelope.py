"""Read the vendor's ordinary AESENC save envelope without loading vendor code.

AESENC is a file format marker, not evidence of a user password. Supported
version constants are the vendor's fixed format parameters in the adjacent
small resource. They are never included in exceptions or diagnostics.
"""
import ctypes
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import struct

MAGIC = b'AESENC'
HEADER_SIZE = 64
MAX_SOURCE = 256 * 1024 * 1024


class EnvelopeError(ValueError):
    """Malformed, unsupported, or unreadable ordinary save envelope."""


@dataclass(frozen=True)
class EnvelopeHeader:
    version: int
    key_bits: int
    block_bits: int
    salt_size: int
    mode: int
    padding: int


def _version_parameters():
    try:
        data = json.loads(Path(__file__).with_name('envelope_parameters.json').read_text(encoding='utf-8'))
        versions = data['versions']
        if data['schema'] != 1 or not isinstance(versions, dict): raise ValueError
        if set(versions) != {'0', '1'} or any(not isinstance(v, str) or not 1 <= len(v) <= 1024 for v in versions.values()):
            raise ValueError
        return versions
    except (OSError, ValueError, KeyError, TypeError):
        raise EnvelopeError('XJP 普通封装的本地版本格式资源缺失或无效') from None


def inspect_header(source):
    """Return non-secret header metadata after strict supported-layout checks."""
    if not isinstance(source, bytes): raise TypeError('source must be bytes')
    if len(source) < HEADER_SIZE: raise EnvelopeError('AESENC 普通保存封装头已截断')
    if not source.startswith(MAGIC): raise EnvelopeError('不是 AESENC 普通保存封装')
    header = EnvelopeHeader(*struct.unpack_from('<6i', source, 6))
    if header.version not in (0, 1):
        raise EnvelopeError(f'尚不支持的 XJP 普通保存封装版本：{header.version}')
    if (header.key_bits, header.block_bits, header.salt_size, header.mode, header.padding) != (256, 128, 16, 1, 2):
        raise EnvelopeError('AESENC 普通保存封装的算法参数不受支持或已损坏')
    if source[62:64] != b'\0\0': raise EnvelopeError('AESENC 普通保存封装的保留字段无效')
    if len(source) <= HEADER_SIZE or (len(source) - HEADER_SIZE) % 16:
        raise EnvelopeError('AESENC 普通保存封装的密文长度无效或已截断')
    return header


def _aes_cbc_cng(payload, key, iv, *, decrypt=True, padded=True):
    """Windows system CNG only; all handles and key objects stay in this call."""
    bcrypt = ctypes.WinDLL('bcrypt.dll')
    handle = ctypes.c_void_p
    ulong = ctypes.c_ulong
    status_type = ctypes.c_long
    open_alg = bcrypt.BCryptOpenAlgorithmProvider
    open_alg.argtypes = [ctypes.POINTER(handle), ctypes.c_wchar_p, ctypes.c_wchar_p, ulong]
    open_alg.restype = status_type
    close_alg = bcrypt.BCryptCloseAlgorithmProvider
    close_alg.argtypes = [handle, ulong]; close_alg.restype = status_type
    get_property = bcrypt.BCryptGetProperty
    get_property.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_void_p, ulong, ctypes.POINTER(ulong), ulong]
    get_property.restype = status_type
    set_property = bcrypt.BCryptSetProperty
    set_property.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_void_p, ulong, ulong]
    set_property.restype = status_type
    generate_key = bcrypt.BCryptGenerateSymmetricKey
    generate_key.argtypes = [handle, ctypes.POINTER(handle), ctypes.c_void_p, ulong, ctypes.c_void_p, ulong, ulong]
    generate_key.restype = status_type
    destroy_key = bcrypt.BCryptDestroyKey
    destroy_key.argtypes = [handle]; destroy_key.restype = status_type
    operation = bcrypt.BCryptDecrypt if decrypt else bcrypt.BCryptEncrypt
    operation.argtypes = [handle, ctypes.c_void_p, ulong, ctypes.c_void_p, ctypes.c_void_p, ulong,
                          ctypes.c_void_p, ulong, ctypes.POINTER(ulong), ulong]
    operation.restype = status_type
    algorithm, symmetric = handle(), handle()
    key_buffer = ctypes.create_string_buffer(key, len(key))
    key_object = None
    def check(status):
        if status != 0:
            # Status values are safe diagnostics; key/IV/payload are never logged.
            raise EnvelopeError('XJP 普通保存封装的系统 AES 校验失败（状态 %08X）' % (status & 0xffffffff))
    try:
        check(open_alg(ctypes.byref(algorithm), 'AES', None, 0))
        chaining = 'ChainingModeCBC\0'.encode('utf-16-le')
        chaining_buffer = ctypes.create_string_buffer(chaining, len(chaining))
        check(set_property(algorithm, 'ChainingMode', chaining_buffer, len(chaining), 0))
        object_length, returned = ulong(), ulong()
        check(get_property(algorithm, 'ObjectLength', ctypes.byref(object_length), ctypes.sizeof(object_length), ctypes.byref(returned), 0))
        if not 0 < object_length.value < 1024 * 1024: raise EnvelopeError('系统 AES 对象大小无效')
        key_object = ctypes.create_string_buffer(object_length.value)
        check(generate_key(algorithm, ctypes.byref(symmetric), key_object, object_length.value, key_buffer, len(key), 0))
        input_buffer = ctypes.create_string_buffer(payload, len(payload))
        # CBC mutates the IV buffer, so each sizing/transform call gets a fresh copy.
        iv_buffer = ctypes.create_string_buffer(iv, len(iv))
        output_length = ulong()
        flags = 1 if padded else 0  # BCRYPT_BLOCK_PADDING
        check(operation(symmetric, input_buffer, len(payload), None, iv_buffer, len(iv),
                        None, 0, ctypes.byref(output_length), flags))
        if output_length.value > len(payload) + 16: raise EnvelopeError('系统 AES 输出长度无效')
        output_buffer = ctypes.create_string_buffer(max(1, output_length.value))
        iv_buffer = ctypes.create_string_buffer(iv, len(iv))
        written = ulong()
        check(operation(symmetric, input_buffer, len(payload), None, iv_buffer, len(iv),
                        output_buffer, len(output_buffer), ctypes.byref(written), flags))
        return output_buffer.raw[:written.value]
    finally:
        if symmetric.value: destroy_key(symmetric)
        if algorithm.value: close_alg(algorithm, 0)
        ctypes.memset(key_buffer, 0, len(key_buffer))
        if key_object is not None: ctypes.memset(key_object, 0, len(key_object))


def _aes_cbc(payload, key, iv, *, decrypt=True, padded=True):
    if len(key) != 32 or len(iv) != 16: raise EnvelopeError('系统 AES 参数长度无效')
    if not payload or (decrypt or not padded) and len(payload) % 16:
        raise EnvelopeError('系统 AES 数据块长度无效')
    if os.name == 'nt':
        return _aes_cbc_cng(payload, key, iv, decrypt=decrypt, padded=padded)
    try:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        raise EnvelopeError('当前平台缺少本地 AES 支持：Windows 使用系统 BCrypt；其他平台需安装 cryptography') from None
    try:
        if not decrypt and padded:
            padder = padding.PKCS7(128).padder()
            payload = padder.update(payload) + padder.finalize()
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
        operation = cipher.decryptor() if decrypt else cipher.encryptor()
        output = operation.update(payload) + operation.finalize()
        if decrypt and padded:
            unpadder = padding.PKCS7(128).unpadder()
            output = unpadder.update(output) + unpadder.finalize()
        return output
    except ValueError:
        raise EnvelopeError('XJP 普通保存封装的 AES 填充或密文校验失败') from None


def unwrap_xjp(source: bytes) -> bytes:
    """Return ZIP bytes for plain ZIP or known ordinary AESENC versions 0/1.

    All computation is local and in memory. This is not password guessing and
    does not handle user-password protection. The caller must validate the ZIP
    entries and their CRC after unwrapping; CBC alone provides no authentication.
    """
    if not isinstance(source, bytes): raise TypeError('source must be bytes')
    if len(source) > MAX_SOURCE: raise EnvelopeError('XJP 保存封装超过 256MB 限制')
    if source.startswith((b'PK\x03\x04', b'PK\x05\x06')): return source
    if not source.startswith(MAGIC):
        raise EnvelopeError('未识别的 XJP 保存格式；不能据此认定工程设置了密码')
    header = inspect_header(source)
    parameter = _version_parameters()[str(header.version)]
    derived = hashlib.pbkdf2_hmac('sha1', parameter.encode('utf-8'), source[30:46], 10000, dklen=48)
    if not hmac.compare_digest(derived[32:], source[46:62]):
        raise EnvelopeError('AESENC 普通保存封装的 IV 与已确认版本参数不一致')
    output = _aes_cbc(source[HEADER_SIZE:], derived[:32], derived[32:])
    if not output.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        raise EnvelopeError('AESENC 正文未还原为有效 XJP ZIP 结构')
    return output


def wrap_xjp(source: bytes, version: int = 1) -> bytes:
    """Create the known ordinary save envelope with a fresh random salt.

    This API wraps ZIP bytes only. It does not set or change a user password.
    """
    if not isinstance(source, bytes): raise TypeError('source must be bytes')
    if type(version) is not int or version not in (0, 1):
        raise EnvelopeError('尚不支持的 XJP 普通保存封装版本')
    if not source.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        raise EnvelopeError('普通保存封装只接受 XJP ZIP 数据')
    if len(source) + 80 > MAX_SOURCE:
        raise EnvelopeError('XJP 保存封装超过 256MB 限制')
    salt = os.urandom(16)
    parameter = _version_parameters()[str(version)]
    derived = hashlib.pbkdf2_hmac('sha1', parameter.encode('utf-8'), salt, 10000, dklen=48)
    header = MAGIC + struct.pack('<6i', version, 256, 128, 16, 1, 2) + salt + derived[32:] + b'\0\0'
    return header + _aes_cbc(source, derived[:32], derived[32:], decrypt=False)
