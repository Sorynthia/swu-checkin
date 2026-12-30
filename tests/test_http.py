import pytest
import requests

from src.errors import OutcomeUnknown, ProtectionError
from src.http import HttpClient, encode_form_data


ENTRY = "https://ehallxgdt.swu.edu.cn/xsfwdt/sys/swmcqdkappswu/*default/index.do"


class _Response:
    def __init__(self, status, url=ENTRY, payload=None):
        self.status_code = status
        self.url = url
        self.headers = {}
        self.content = b"{}" if payload is not None else b""
        self._payload = payload
        self.encoding = None

    @property
    def text(self):
        return "{}"

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.cookies = requests.cookies.RequestsCookieJar()
        self.headers = {}

    def request(self, method, url, **kwargs):
        if kwargs.get("headers") is not None:
            kwargs["headers"] = dict(kwargs["headers"])
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected extra request")
        return self.responses.pop(0)


class _Gateway:
    user_agent = "test-agent"

    def __init__(self, error=None):
        self.solved = []
        self.error = error

    def solve(self, response, session):
        if self.error is not None:
            raise self.error
        self.solved.append((response.status_code, session))
        session.cookies.set("61zqTsrO93nzP", "fresh", domain="ehallxgdt.swu.edu.cn", path="/")


def test_get_412_is_solved_and_retried_once_with_referer():
    session = _Session([_Response(412), _Response(200, payload={"ok": True})])
    gateway = _Gateway()
    http = HttpClient(session=session, gateway=gateway)
    response = http.request("GET", ENTRY)
    assert response.status_code == 200
    assert len(session.calls) == 2
    assert [call[0] for call in session.calls] == ["GET", "GET"]
    assert "Referer" not in session.calls[0][2]["headers"]
    assert session.calls[1][2]["headers"]["Referer"] == ENTRY
    assert len(gateway.solved) == 1
    assert session.cookies.get("61zqTsrO93nzP") == "fresh"


def test_repeated_412_after_solve_is_not_looped():
    session = _Session([_Response(412), _Response(412)])
    gateway = _Gateway()
    http = HttpClient(session=session, gateway=gateway)
    with pytest.raises(ProtectionError):
        http.request("GET", ENTRY)
    assert len(session.calls) == 2
    assert len(gateway.solved) == 1


def test_solver_failure_becomes_protection_error():
    session = _Session([_Response(412)])
    http = HttpClient(session=session, gateway=_Gateway(ValueError("bad challenge")))
    with pytest.raises(ProtectionError, match="bad challenge"):
        http.request("GET", ENTRY)
    assert len(session.calls) == 1


def test_post_412_is_never_replayed():
    session = _Session([_Response(412)])
    gateway = _Gateway()
    http = HttpClient(session=session, gateway=gateway)
    with pytest.raises(ProtectionError):
        http.request("POST", ENTRY, body=b"a=b", state_changing=True)
    assert len(session.calls) == 1
    assert gateway.solved == []


def test_state_changing_post_500_is_outcome_unknown():
    session = _Session([_Response(500)])
    http = HttpClient(session=session, gateway=_Gateway())
    with pytest.raises(OutcomeUnknown):
        http.request("POST", ENTRY, body=b"a=b", state_changing=True)
    assert len(session.calls) == 1


def test_encode_form_data_wire_format():
    body = encode_form_data({"APPID": "1", "name": "中文 测试"})
    assert body.startswith(b"data=%7B%22APPID%22%3A%221%22")
    assert b"%E4%B8%AD%E6%96%87" in body
