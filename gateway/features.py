"""Frame and mask the fixed browser feature template."""

import struct
from collections.abc import Iterable

from .codec import encode_length


def xor_writer_mask(data: bytes, seed: int) -> bytes:
    """VM 4 / _$pB / _$hO: symmetric little-endian writer mask."""
    if not isinstance(seed, int):
        raise ValueError('Writer seed must be an integer')
    output = bytearray(data)
    state = seed
    for index in range(len(output)):
        if index % 4 == 0:
            state = 15679 * (state & 0xFFFF) + 2531011
        output[index] ^= state >> (8 * (index % 4)) & 255
    return bytes(output)


def build_feature_buffer(fields: Iterable[tuple[int, bytes]], *, seed: int) -> bytes:
    """Mask up to 128 bytes per field and 1024 bytes of the combined buffer."""
    output = bytearray()
    for tag, payload in fields:
        if not isinstance(tag, int) or not 0 <= tag <= 255:
            raise ValueError('Feature tag must fit in one byte')
        if not payload:
            continue
        child_seed = (seed + tag + 1) & 0xFFFFFFFF
        encoded = xor_writer_mask(payload[:128], child_seed) + payload[128:]
        output.extend(bytes([tag]) + encode_length(len(encoded)) + encoded)
    return xor_writer_mask(bytes(output[:1024]), seed) + bytes(output[1024:])


def build_cookie_header(challenge_seconds: int, runtime_seconds: int) -> bytes:
    """VM 135: two u32be values; first comes from data table[21] in this sample.

    The caller supplies the already rounded seconds used by the JS runtime.
    """
    return struct.pack('>II', challenge_seconds & 0xFFFFFFFF, runtime_seconds & 0xFFFFFFFF)
