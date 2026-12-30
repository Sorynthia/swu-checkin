"""Compatibility wrapper for the IDM JavaScript strEnc credential encoding."""
from .des import strEnc


def _utf16_units(value: str) -> str:
    # JavaScript charCodeAt/length use UTF-16 units, including surrogate pairs.
    encoded = value.encode("utf-16-le", errors="surrogatepass")
    return "".join(chr(int.from_bytes(encoded[i:i + 2], "little")) for i in range(0, len(encoded), 2))


def encrypt_credential(value: str, random: str) -> str:
    if not isinstance(value, str) or not isinstance(random, str) or not random:
        raise ValueError("凭证和 random 必须是字符串，random 不能为空")
    return strEnc(_utf16_units(value), _utf16_units(random), "", "")
