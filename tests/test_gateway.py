import pytest

import gateway.solver as solver_module
from gateway.aes import encrypt_cbc
from gateway.challenge import HOST, P_COOKIE, parse_challenge, read_js_string
from gateway.codec import (
    build_uncompressed_cookie_envelope,
    custom_base64,
    decode_custom_base64,
    decode_length,
    encode_length,
)
from gateway.constants import ALPHABET, SUPPORTED_SCRIPT_PATH
from gateway.features import build_cookie_header, build_feature_buffer, xor_writer_mask
from gateway.patch_vm import PatchError, validate_code
from gateway.solver import GatewaySolver


ENTRY = "https://ehallxgdt.swu.edu.cn/xsfwdt/sys/swmcqdkappswu/*default/index.do"
CHALLENGE_HTML = (
    '<html><head><script src="' + SUPPORTED_SCRIPT_PATH + '"></script></head>'
    '<body><script>$_ts.nsd=123;$_ts.cd="abc";</script></body></html>'
)


def _table():
    table = [b""] * 51
    table[2] = bytes(range(48))
    table[16] = bytes(range(16))
    table[17] = bytes(range(16, 32))
    table[21] = b"1798618851"
    table[47] = b"524751464"
    return table


def test_aes_cbc_matches_nist_vector():
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    plaintext = bytes.fromhex(
        "6bc1bee22e409f96e93d7e117393172a"
        "ae2d8a571e03ac9c9eb76fac45af8e51"
        "30c81c46a35ce411e5fbc1191a0a52ef"
        "f69f2445df4f9b17ad2b417be66c3710"
    )
    expected = bytes.fromhex(
        "7649abac8119b246cee98e9b12e9197d"
        "5086cb9b507219ee95db113a917678b2"
        "73bed6b8e3c1743b7116e69e22229516"
        "3ff1caa1681fac09120eca307586e1a7"
    )
    assert encrypt_cbc(plaintext, key, iv, pad=False) == expected
    padded = encrypt_cbc(b"abc", key, iv)
    assert len(padded) == 16
    assert len(encrypt_cbc(b"", key, iv)) == 16


@pytest.mark.parametrize(
    "value",
    [0, 1, 127, 128, 0x3FFF, 0x4000, 0x1FFFFF, 0x200000, 0xFFFFFFF, 0x10000000, 0xFFFFFFFF],
)
def test_length_prefix_round_trip(value):
    encoded = encode_length(value)
    decoded, offset = decode_length(encoded)
    assert decoded == value
    assert offset == len(encoded)


@pytest.mark.parametrize("value", [-1, 0x100000000])
def test_length_prefix_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        encode_length(value)


def test_custom_base64_round_trip_and_validation():
    raw = bytes(range(256)) + b"gateway"
    encoded = custom_base64(raw, ALPHABET)
    assert "=" not in encoded
    assert decode_custom_base64(encoded, ALPHABET) == raw
    with pytest.raises(ValueError):
        decode_custom_base64("not-in-alphabet!", ALPHABET)
    with pytest.raises(ValueError):
        custom_base64(b"x", "short")


def test_writer_mask_is_symmetric_and_framed():
    payload = bytes(range(200))
    masked = xor_writer_mask(payload, 12345)
    assert masked != payload
    assert xor_writer_mask(masked, 12345) == payload

    fields = [(3, b"A" * 150), (10, b"B" * 19)]
    buffer = build_feature_buffer(fields, seed=0x12345678)
    assert len(buffer) > 0
    assert build_cookie_header(1, 2) == b"\x00\x00\x00\x01\x00\x00\x00\x02"


def test_parse_challenge_reads_supported_script_and_cd():
    page = parse_challenge(CHALLENGE_HTML, ENTRY)
    assert page.script_url == "https://" + HOST + SUPPORTED_SCRIPT_PATH
    assert page.cd == "abc"


def test_read_js_string_handles_escapes():
    source = r'''"line\n\x41\u0042\u{1F600}\101\\\"" rest'''
    value, offset = read_js_string(source, 0)
    assert value == "line\nAB\U0001F600A\\\""
    assert source[offset:].strip() == "rest"
    with pytest.raises(ValueError):
        read_js_string("not quoted", 0)


def test_parse_challenge_rejects_foreign_script_origin():
    html = CHALLENGE_HTML.replace(
        'src="' + SUPPORTED_SCRIPT_PATH + '"',
        'src="https://evil.example' + SUPPORTED_SCRIPT_PATH + '"',
    )
    with pytest.raises(ValueError, match="origin"):
        parse_challenge(html, ENTRY)


def test_validate_code_rejects_unknown_opcode():
    with pytest.raises(PatchError):
        validate_code(b"\xff\x0c")


def test_cookie_builder_is_deterministic_for_fixed_iv():
    solver = GatewaySolver()
    iv = bytes(range(16))
    first = solver.build_cookie(_table(), runtime_seconds=1798619000, iv=iv)
    second = solver.build_cookie(_table(), runtime_seconds=1798619000, iv=iv)
    assert first == second
    assert first.startswith("a")
    raw = decode_custom_base64(first[1:], ALPHABET)
    assert raw[:16] == iv
    assert len(raw) > 16 and (len(raw) - 16) % 16 == 0
    other = solver.build_cookie(_table(), runtime_seconds=1798619000, iv=bytes(16))
    assert other != first


def test_envelope_rejects_wrong_shape():
    with pytest.raises(ValueError):
        build_uncompressed_cookie_envelope(
            header=b"short",
            dynamic_block=bytes(48),
            features=bytes(16),
            inner_key=bytes(16),
            outer_key=bytes(16),
            iv=bytes(16),
            alphabet=ALPHABET,
        )


class _OldCookie:
    def __init__(self):
        self.name = P_COOKIE
        self.domain = "." + HOST
        self.path = "/"


class _CookieJar:
    def __init__(self):
        self.items = [_OldCookie()]
        self.cleared = []

    def __iter__(self):
        return iter(self.items)

    def clear(self, domain, path, name):
        self.cleared.append((domain, path, name))
        self.items = []

    def set(self, name, value, domain, path, secure):
        self.items.append(type("Cookie", (), {
            "name": name, "value": value, "domain": domain, "path": path, "secure": secure,
        })())


class _Session:
    def __init__(self):
        self.cookies = _CookieJar()


class _Response:
    def __init__(self, status=412, url=ENTRY, text=""):
        self.status_code = status
        self.url = url
        self.text = text


def _stub_challenge(monkeypatch, *, script_path=SUPPORTED_SCRIPT_PATH):
    page = type("Page", (), {
        "script_url": "https://" + HOST + script_path,
        "cd": "abc",
    })()
    monkeypatch.setattr(solver_module, "parse_challenge", lambda html, url: page)
    monkeypatch.setattr(solver_module, "recover_challenge", lambda cd: _table())


def test_solver_sets_fresh_p_cookie_and_clears_old(monkeypatch):
    _stub_challenge(monkeypatch)
    session = _Session()
    GatewaySolver().solve(_Response(), session)
    assert session.cookies.cleared == [("." + HOST, "/", P_COOKIE)]
    cookies = list(session.cookies)
    assert len(cookies) == 1
    assert cookies[0].name == P_COOKIE
    assert cookies[0].domain == HOST
    assert cookies[0].path == "/"
    assert cookies[0].secure is True
    assert cookies[0].value.startswith("a")


def test_solver_rejects_unknown_script_version(monkeypatch):
    _stub_challenge(monkeypatch, script_path="/McjZKLTL5CJT/new-version.js")
    with pytest.raises(ValueError, match="script version changed"):
        GatewaySolver().solve(_Response(), _Session())


def test_solver_rejects_wrong_origin_and_status():
    with pytest.raises(ValueError, match="origin or status"):
        GatewaySolver().solve(_Response(status=200), _Session())
    with pytest.raises(ValueError, match="origin or status"):
        GatewaySolver().solve(
            _Response(url="https://example.com/McjZKLTL5CJT/u0yqWkttZykO.7d8b3b3.js"),
            _Session(),
        )
