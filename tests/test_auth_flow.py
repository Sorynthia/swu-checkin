"""Regression tests for SWU's CAS-to-gateway login return flow."""

from types import SimpleNamespace

from get_info import extract_return_ticket, extract_ticket_from_url


def test_extract_ticket_from_normal_query():
    assert extract_ticket_from_url("https://example.test/callback?ticket=ST-123&state=abc") == "ST-123"


def test_extract_ticket_from_gateway_path_tail():
    assert extract_ticket_from_url("https://of.swu.edu.cn/&ticket=ST-123") == "ST-123"


def test_extract_return_ticket_from_resolve_redirect_history():
    response = SimpleNamespace(
        url="https://of.swu.edu.cn/",
        history=[
            SimpleNamespace(headers={"Location": "https://of.swu.edu.cn/gateway/resolve?next=%2F&ticket=ST-456"}),
        ],
    )
    assert extract_return_ticket(response) == "ST-456"
