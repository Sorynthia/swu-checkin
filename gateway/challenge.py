"""Read the supported 412 HTML document as data."""
from dataclasses import dataclass
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit

APP_URL = 'https://ehallxgdt.swu.edu.cn/xsfwdt/sys/swmcqdkappswu/*default/index.do'
HOST = 'ehallxgdt.swu.edu.cn'
P_COOKIE = '61zqTsrO93nzP'


def read_js_string(source: str, offset: int) -> tuple[str, int]:
    """Read a quoted JS literal as data, including its common escape forms."""
    if offset < 0 or offset >= len(source) or source[offset] not in ('"', "'"):
        raise ValueError('Expected a quoted JavaScript string')
    quote = source[offset]
    offset += 1
    result = []
    escapes = {'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}
    while offset < len(source):
        char = source[offset]
        offset += 1
        if char == quote:
            return ''.join(result), offset
        if char in '\r\n':
            raise ValueError('Unescaped newline in JavaScript string')
        if char != '\\':
            result.append(char)
            continue
        if offset >= len(source):
            break
        char = source[offset]
        offset += 1
        if char in '\r\n':
            if char == '\r' and source[offset:offset + 1] == '\n':
                offset += 1
            continue
        if char in escapes:
            result.append(escapes[char])
        elif char in ('x', 'u'):
            if char == 'u' and source[offset:offset + 1] == '{':
                end = source.find('}', offset + 1)
                digits = source[offset + 1:end] if end >= 0 else ''
                offset = end + 1
                if not digits or not re.fullmatch('[0-9a-fA-F]{1,6}', digits):
                    raise ValueError('Invalid JavaScript Unicode escape')
            else:
                count = 2 if char == 'x' else 4
                digits = source[offset:offset + count]
                offset += count
                if len(digits) != count or not re.fullmatch('[0-9a-fA-F]+', digits):
                    raise ValueError('Invalid JavaScript hex escape')
            try:
                result.append(chr(int(digits, 16)))
            except ValueError as exc:
                raise ValueError('Invalid JavaScript code point') from exc
        elif char in '01234567':
            digits = char
            count = 3 if char in '0123' else 2
            while len(digits) < count and source[offset:offset + 1] in tuple('01234567'):
                digits += source[offset]
                offset += 1
            result.append(chr(int(digits, 8)))
        else:
            result.append(char)
    raise ValueError('Unterminated JavaScript string')


class _Document(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.scripts = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and attrs.get('src'):
            self.scripts.append(attrs['src'])


@dataclass(frozen=True)
class ChallengePage:
    script_url: str
    cd: str


def parse_challenge(html: str, url: str = APP_URL) -> ChallengePage:
    document = _Document(html)
    scripts = [urljoin(url, src) for src in document.scripts if '/McjZKLTL5CJT/' in src]
    match = re.search(r'\$_ts\.cd\s*=\s*(?=[\'\"])', html)
    nsd = re.search(r'\$_ts\.nsd\s*=\s*([0-9]+)', html)
    if len(scripts) != 1 or not match or not nsd:
        raise ValueError('Unrecognized 412 challenge page')
    script_url = scripts[0]
    parsed = urlsplit(script_url)
    if parsed.scheme != 'https' or parsed.hostname != HOST or parsed.port not in (None, 443):
        raise ValueError('Unexpected challenge script origin')
    cd, _ = read_js_string(html, match.end())
    if len(cd) > 16384:
        raise ValueError('Oversize challenge data')
    return ChallengePage(script_url, cd)
