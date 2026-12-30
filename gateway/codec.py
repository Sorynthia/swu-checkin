"""Challenge-table and cookie codecs for the supported gateway build."""

import base64
import struct
import zlib

from .aes import encrypt_cbc


def encode_length(value: int) -> bytes:
    """The writer's big-endian, prefix-length integer encoding (not LEB128)."""
    if not isinstance(value, int) or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError('Length must be an unsigned 32-bit integer')
    if value <= 0x7F:
        return bytes([value])
    if value <= 0x3FFF:
        return bytes([0x80 | (value >> 8), value & 255])
    if value <= 0x1FFFFF:
        return bytes([0xC0 | (value >> 16), (value >> 8) & 255, value & 255])
    if value <= 0xFFFFFFF:
        return bytes([0xE0 | (value >> 24), (value >> 16) & 255,
                      (value >> 8) & 255, value & 255])
    return b'\xf0' + struct.pack('>I', value)


def custom_base64(data: bytes, alphabet: str) -> str:
    """Unpadded Base64 using the caller's captured 64-character alphabet."""
    if len(alphabet) != 64 or len(set(alphabet)) != 64 or not alphabet.isascii():
        raise ValueError('Alphabet must contain 64 distinct ASCII characters')
    standard = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
    return base64.b64encode(data).decode('ascii').rstrip('=').translate(
        str.maketrans(standard, alphabet))


def decode_custom_base64(encoded: str, alphabet: str) -> bytes:
    """Decode the custom 64-symbol alphabet, rejecting malformed input."""
    custom_base64(b'', alphabet)
    standard = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
    if any(symbol not in alphabet for symbol in encoded):
        raise ValueError('Invalid challenge Base64')
    try:
        translated = encoded.translate(str.maketrans(alphabet, standard))
        return base64.b64decode(translated + '=' * (-len(translated) % 4), validate=True)
    except (ValueError, UnicodeError) as exc:
        raise ValueError('Invalid challenge Base64') from exc


def decode_length(data: bytes, offset: int = 0) -> tuple[int, int]:
    """Read the writer's prefix integer; return (value, next_offset)."""
    if offset < 0 or offset >= len(data):
        raise ValueError('Truncated length prefix')
    first, offset = data[offset], offset + 1
    if first < 128:
        return first, offset
    if first < 192:
        extra, value = 1, first & 63
    elif first < 224:
        extra, value = 2, first & 31
    elif first < 240:
        extra, value = 3, first & 15
    elif first == 240:
        extra, value = 4, 0
    else:
        raise ValueError('Invalid length prefix')
    if offset + extra > len(data):
        raise ValueError('Truncated length value')
    for byte in data[offset:offset + extra]:
        value = value << 8 | byte
    return value, offset + extra


def decode_challenge_table(cd: str, *, alphabet: str, xor_key: bytes) -> tuple[bytes, ...]:
    """VM 34 data portion: decode $_ts.cd with an explicit VM-derived XOR key.

    The prefix updates VM code. patch_vm handles the supported build's patch
    programs and derives the XOR key before calling this byte-level codec.
    """
    if len(xor_key) != 8:
        raise ValueError('Challenge table XOR key must contain eight bytes')
    raw = decode_custom_base64(cd, alphabet)
    if len(raw) < 2:
        raise ValueError('Truncated challenge prefix')
    skip = 2 + int.from_bytes(raw[:2], 'big')
    if skip >= len(raw):
        raise ValueError('Truncated challenge table')
    payload = bytes(value ^ xor_key[i % 8] for i, value in enumerate(raw[skip:]))
    count, offset = payload[0], 1
    result = []
    for _ in range(count):
        length, offset = decode_length(payload, offset)
        if offset + length > len(payload):
            raise ValueError('Truncated challenge table entry')
        result.append(payload[offset:offset + length])
        offset += length
    if offset != len(payload):
        raise ValueError('Unexpected trailing challenge data')
    return tuple(result)


def build_uncompressed_cookie_envelope(*, header: bytes, dynamic_block: bytes,
                                      features: bytes, inner_key: bytes,
                                      outer_key: bytes, iv: bytes,
                                      alphabet: str) -> str:
    """Reproduce the observed VM 43 flag=4 path from explicit input material.

    Header and field framing live in features. Feature values are supplied by
    an explicit browser compatibility profile. Compression is not implemented.
    """
    if len(header) != 8 or len(dynamic_block) != 48 or len(features) < 16:
        raise ValueError('This sample requires header=8, dynamic block=48, features>=16')
    mixed = bytes(value ^ dynamic_block[i] if i < 16 else value
                  for i, value in enumerate(features))
    encrypted_features = encrypt_cbc(mixed, inner_key, bytes(16))
    fields = (b'\x04' + encode_length(len(header)) + header
              + encode_length(len(dynamic_block)) + dynamic_block
              + encode_length(len(encrypted_features)) + encrypted_features)
    plain = struct.pack('>I', zlib.crc32(fields)) + fields
    encrypted = iv + encrypt_cbc(plain, outer_key, iv)
    return 'a' + custom_base64(encrypted, alphabet)
