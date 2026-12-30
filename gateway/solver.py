"""Reusable 412 response handler for authentication redirects."""
import secrets
import time
from urllib.parse import urlsplit
import zlib

from .challenge import HOST, P_COOKIE, parse_challenge
from .constants import ALPHABET, BROWSER_FIELDS, SUPPORTED_SCRIPT_PATH, USER_AGENT
from .codec import build_uncompressed_cookie_envelope
from .features import build_cookie_header, build_feature_buffer
from .patch_vm import recover_challenge


class GatewaySolver:
    user_agent = USER_AGENT

    def build_cookie(self, table, *, runtime_seconds, iv=None):
        seconds = int(table[21])
        fields = []
        for tag, original in BROWSER_FIELDS:
            payload = bytearray(original)
            if tag == 3 and len(payload) >= 18:
                payload[4:8] = zlib.crc32(self.user_agent.encode('utf-8')).to_bytes(4, 'big')
            elif tag == 10 and len(payload) == 19:
                payload[2:6] = (seconds & 0xFFFFFFFF).to_bytes(4, 'big')
            fields.append((tag, bytes(payload)))
        return build_uncompressed_cookie_envelope(
            header=build_cookie_header(seconds, runtime_seconds),
            dynamic_block=table[2],
            features=build_feature_buffer(fields, seed=int(table[47])),
            inner_key=table[17], outer_key=table[16],
            iv=secrets.token_bytes(16) if iv is None else iv,
            alphabet=ALPHABET,
        )

    def solve(self, response, session) -> None:
        """Set a new P for this response; caller repeats the blocked GET once."""
        started = time.monotonic()
        url = urlsplit(response.url)
        if response.status_code != 412 or url.scheme != 'https' or url.hostname != HOST:
            raise ValueError('Unsupported challenge origin or status')
        page = parse_challenge(response.text, response.url)
        if urlsplit(page.script_url).path != SUPPORTED_SCRIPT_PATH:
            raise ValueError('Gateway script version changed')
        table = recover_challenge(page.cd)
        seconds = int(table[21]) + int(time.monotonic() - started + 0.5)
        cookie = self.build_cookie(table, runtime_seconds=seconds)
        # Remove applicable older P cookies to avoid sending duplicate names.
        for old in list(session.cookies):
            if old.name == P_COOKIE and old.domain.lstrip('.') == HOST:
                session.cookies.clear(old.domain, old.path, old.name)
        session.cookies.set(P_COOKIE, cookie, domain=HOST, path='/', secure=True)
