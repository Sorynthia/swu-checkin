import json
import math
from urllib.parse import urlencode, quote, urlsplit, urlunsplit, urljoin

import requests

from .config import ALLOWED_HOSTS, APP_ENTRY, APP_ORIGIN
from .errors import ProtocolError, ProtectionError, OutcomeUnknown


def encode_form_data(parameters: dict) -> bytes:
    value = json.dumps(parameters, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return ("data=" + quote(value, safe="~()*!.'-")).encode("ascii")


def trusted_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ProtocolError("认证 URL 格式无效。") from None
    if parts.hostname not in ALLOWED_HOSTS or parts.username or parts.password:
        raise ProtocolError("请求或跳转目标超出当前应用的认证域名。")
    if parts.scheme not in {"http", "https"} or port not in {None, 80, 443}:
        raise ProtocolError("认证 URL 的协议或端口不受支持。")
    # IDM sometimes advertises HTTP in Location/goto; use HTTPS on the wire.
    return urlunsplit(("https", parts.hostname, parts.path, parts.query, ""))


class HttpClient:
    def __init__(self, *, timeout=20.0, session=None, gateway=None, token_provider=None):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout 必须是有限正数")
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.gateway = gateway
        # Reserved for the per-request ZUY2FAwZ implementation.  The current
        # client does not claim to generate that token from HAR data.
        self.token_provider = token_provider
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
        })
        if gateway is not None:
            self.session.headers.update({'User-Agent': gateway.user_agent})
        self.session.headers.update({'Accept-Language': 'zh-CN,zh;q=0.9'})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.session.close()

    def request(self, method, url, *, body=b"", headers=None, state_changing=False):
        method = method.upper()
        url = trusted_url(url)
        base_headers = dict(headers or {})
        if urlsplit(url).hostname == urlsplit(APP_ORIGIN).hostname:
            base_headers.setdefault("X-Requested-With", "com.alibaba.android.rimet")
        solved = set()
        for _ in range(20):
            try:
                response = self.session.request(method, url, data=body or None,
                    headers=base_headers, timeout=self.timeout, allow_redirects=False)
            except requests.RequestException:
                if method == "POST" and state_changing:
                    raise OutcomeUnknown("POST 连接失败，服务端可能已收到请求；请先查询状态，不要直接重复提交。") from None
                raise ProtocolError("HTTP 请求失败，请检查网络和代理。") from None
            if response.status_code == 412 and method == 'GET' and self.gateway is not None:
                if urlsplit(url).hostname == 'ehallxgdt.swu.edu.cn' and url not in solved:
                    try:
                        self.gateway.solve(response, self.session)
                    except (ValueError, OSError) as exc:
                        raise ProtectionError('无法处理本次网关挑战：' + str(exc)) from None
                    solved.add(url)
                    base_headers['Referer'] = url
                    continue
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    raise ProtocolError("重定向缺少 Location。")
                next_url = trusted_url(urljoin(url, location))
                if response.status_code == 303 or (response.status_code in {301,302} and method == "POST"):
                    method, body = "GET", b""
                    base_headers.pop("Content-Type", None)
                elif method == "POST" and urlsplit(next_url).hostname != urlsplit(url).hostname:
                    raise ProtocolError("拒绝跨域重定向带凭证的 POST。")
                url = next_url
                continue
            if response.status_code in {403, 412}:
                raise ProtectionError(f"站点返回 HTTP {response.status_code}，可能涉及会话、权限或访问防护；不能仅凭状态码判定缺少动态参数。")
            if response.status_code >= 400:
                if method == "POST" and state_changing and response.status_code >= 500:
                    raise OutcomeUnknown("POST 返回服务端错误，是否写入尚不确定，请查询状态。")
                raise ProtocolError(f"HTTP 请求失败，状态码 {response.status_code}。")
            response.encoding = "utf-8"
            return response
        raise ProtocolError("认证跳转超过 20 次，请重新登录。")

    def post_form(self, url, fields, *, state_changing=False):
        return self.request("POST", url, body=urlencode(fields).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            state_changing=state_changing)

    def post_data(self, url, parameters, *, state_changing=False):
        response = self.request("POST", url, body=encode_form_data(parameters),
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "Origin": APP_ORIGIN, "Referer": APP_ENTRY},
            state_changing=state_changing)
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ProtocolError("应用请求跳回认证页面，会话可能已失效。")
        try:
            value = response.json()
        except ValueError:
            raise ProtocolError("应用返回非 JSON 内容，可能是登录页或防护挑战页。") from None
        if not isinstance(value, dict):
            raise ProtocolError("接口返回结构不是 JSON 对象。")
        return value
