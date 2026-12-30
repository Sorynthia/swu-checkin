"""Pure Python AES-128-CBC for the recovered gateway envelope."""


def _mul(a: int, b: int) -> int:
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = ((a << 1) ^ (0x11B if a & 0x80 else 0)) & 255
        b >>= 1
    return result


def _sbox(value: int) -> int:
    inverse, base, exponent = 1, value, 254
    while exponent:
        if exponent & 1:
            inverse = _mul(inverse, base)
        base = _mul(base, base)
        exponent >>= 1
    return inverse ^ 0x63 ^ (
        ((inverse << 1) | (inverse >> 7)) & 255
    ) ^ (((inverse << 2) | (inverse >> 6)) & 255) ^ (
        ((inverse << 3) | (inverse >> 5)) & 255
    ) ^ (((inverse << 4) | (inverse >> 4)) & 255)


_SBOX = tuple(_sbox(i) for i in range(256))


def _expand_key(key: bytes) -> list[list[int]]:
    if len(key) != 16:
        raise ValueError('AES-128 requires a 16-byte key')
    expanded = list(key)
    rcon = 1
    while len(expanded) < 176:
        word = expanded[-4:]
        if len(expanded) % 16 == 0:
            word = [_SBOX[v] for v in word[1:] + word[:1]]
            word[0] ^= rcon
            rcon = _mul(rcon, 2)
        for value in word:
            expanded.append(expanded[-16] ^ value)
    return [expanded[i:i + 16] for i in range(0, 176, 16)]


def _encrypt_block(block: bytes, round_keys: list[list[int]]) -> bytes:
    state = [a ^ b for a, b in zip(block, round_keys[0])]
    for round_index in range(1, 11):
        state = [_SBOX[value] for value in state]
        state = [state[4 * ((column + row) % 4) + row]
                 for column in range(4) for row in range(4)]
        if round_index < 10:
            for column in range(4):
                pos = column * 4
                a, b, c, d = state[pos:pos + 4]
                state[pos:pos + 4] = [
                    _mul(a, 2) ^ _mul(b, 3) ^ c ^ d,
                    a ^ _mul(b, 2) ^ _mul(c, 3) ^ d,
                    a ^ b ^ _mul(c, 2) ^ _mul(d, 3),
                    _mul(a, 3) ^ b ^ c ^ _mul(d, 2),
                ]
        state = [a ^ b for a, b in zip(state, round_keys[round_index])]
    return bytes(state)


def encrypt_cbc(data: bytes, key: bytes, iv: bytes, *, pad: bool = True) -> bytes:
    """Encrypt AES-128-CBC; the IV is supplied by the caller, never prepended."""
    if len(iv) != 16:
        raise ValueError('AES-CBC requires a 16-byte IV')
    if pad:
        count = 16 - len(data) % 16
        data += bytes([count]) * count
    elif len(data) % 16:
        raise ValueError('Unpadded AES-CBC data must have complete blocks')
    keys = _expand_key(key)
    previous, result = iv, bytearray()
    for pos in range(0, len(data), 16):
        previous = _encrypt_block(bytes(a ^ b for a, b in zip(
            data[pos:pos + 16], previous)), keys)
        result.extend(previous)
    return bytes(result)


