"""IDM form login -> OAuth code -> CAS ticket -> xuegong session."""
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin, urlsplit

from .config import CAS_ENTRY, APP_ENTRY, IDM_LOGIN, CAPTCHA, VERIFY_CAPTCHA
from .crypto import encrypt_credential
from .errors import AuthenticationError, CaptchaRecognitionError, ProtocolError
from .http import trusted_url


class _Forms(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.stack = []
        self.ids = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids[attrs["id"]] = attrs.get("value", "") or ""
        if tag == "form":
            form = {"attrs": attrs, "fields": {}}
            self.forms.append(form)
            self.stack.append(form)
        elif tag == "input" and self.stack and attrs.get("name") and "disabled" not in attrs:
            kind = (attrs.get("type") or "text").lower()
            if kind in {"submit", "button", "reset", "file"}:
                return
            if kind in {"checkbox", "radio"} and "checked" not in attrs:
                return
            self.stack[-1]["fields"][attrs["name"]] = attrs.get("value", "") or ""

    def handle_endtag(self, tag):
        if tag == "form" and self.stack:
            self.stack.pop()

    def login_form(self, url):
        for form in self.forms:
            if form["attrs"].get("name") == "Login":
                action = trusted_url(urljoin(url, form["attrs"].get("action") or url))
                if action != IDM_LOGIN or form["attrs"].get("method", "get").lower() != "post":
                    raise ProtocolError("登录表单的目标或方法发生变化，请重新核对页面。")
                return action, dict(form["fields"])
        raise ProtocolError("未找到 IDM Login 表单；当前响应可能是登录入口变化或访问防护页面。")


@dataclass(frozen=True)
class LoginPage:
    action: str
    fields: dict[str, str]
    random: str


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    user_name: str
    role_id: str


def parse_login_page(html: str, url: str) -> LoginPage:
    if urlsplit(trusted_url(url)).hostname != "idm.swu.edu.cn":
        raise ProtocolError("尚未进入 IDM 登录页面。")
    parser = _Forms(html)
    action, fields = parser.login_form(url)
    random = parser.ids.get("random") or parser.ids.get("codeRandom")
    required = {"IDToken1", "IDToken2", "IDToken3", "goto", "gotoOnFail",
                "SunQueryParamsString", "encoded", "validateCode", "gx_charset"}
    if not random or not required.issubset(fields) or not fields["goto"]:
        raise ProtocolError("登录页缺少 random 或必要动态表单字段。")
    return LoginPage(action, fields, random)


def build_login_form(page: LoginPage, username: str, password: str, captcha: str) -> dict[str, str]:
    if not username or not password or not captcha.strip():
        raise AuthenticationError("账号、密码和验证码不能为空。")
    fields = dict(page.fields)
    fields.update(IDToken1=encrypt_credential(username, page.random),
                  IDToken2=encrypt_credential(password, page.random),
                  IDToken3="", validateCode=captcha.strip())
    return fields


def parse_authenticated_user(response) -> AuthenticatedUser:
    if urlsplit(response.url)[:3] != urlsplit(APP_ENTRY)[:3]:
        raise AuthenticationError("登录未进入学工应用，请检查账号、密码、验证码或身份选择。")
    match = re.search(r"\bvar\s+pageMeta\s*=\s*", response.text)
    try:
        if not match:
            raise ValueError("pageMeta")
        meta, _ = json.JSONDecoder().raw_decode(response.text[match.end():])
        params = meta["params"]
        if not params.get("userId"):
            raise ValueError("userId")
        return AuthenticatedUser(str(params["userId"]), str(params.get("userName", "")), str(params.get("roleId", "")))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise AuthenticationError("应用页面缺少有效用户上下文，不能确认登录成功。") from None


class AuthClient:
    def __init__(self, http):
        self.http = http

    def _select_identity(self, response):
        if urlsplit(response.url).hostname != "idm.swu.edu.cn":
            return response
        if not re.search(r'(?:name|id)\s*=\s*[\'\"]identityDefault[\'\"]', response.text):
            return response
        match = re.search(r'(?:var|let|const)\s+defaultCodes\s*=\s*([\'\"])(.*?)\1', response.text, re.S)
        if not match:
            raise AuthenticationError("身份选择页缺少可识别的身份列表。")
        codes = [item.partition(":")[0].strip() for item in unescape(match[2]).split(";") if ":" in item]
        codes = list(dict.fromkeys(code for code in codes if code))
        if len(codes) != 1:
            raise AuthenticationError("存在多个身份，无法确认登录身份。")
        identity_code = codes[0]
        action, fields = _Forms(response.text).login_form(response.url)
        if not fields.get("goto"):
            raise ProtocolError("身份选择表单缺少动态 goto。")
        fields.update(IDToken1=identity_code, IDToken2="", IDToken3="")
        return self.http.post_form(action, fields)

    def login(self, username: str, password: str, captcha_provider) -> AuthenticatedUser:
        response = self.http.request("GET", CAS_ENTRY)
        if urlsplit(response.url)[:3] == urlsplit(APP_ENTRY)[:3]:
            return parse_authenticated_user(response)
        # A reusable session may already be authenticated and need only identity selection.
        selected = self._select_identity(response)
        if selected is not response:
            return parse_authenticated_user(selected)
        page = parse_login_page(response.text, response.url)
        captcha = self._validated_captcha(captcha_provider)
        response = self.http.post_form(page.action, build_login_form(page, username, password, captcha))
        response = self._select_identity(response)
        return parse_authenticated_user(response)

    def _validated_captcha(self, captcha_provider):
        for _ in range(3):
            picture = self.http.request("GET", CAPTCHA)
            if not picture.headers.get("Content-Type", "").lower().startswith("image/") or not picture.content:
                raise ProtocolError("验证码接口没有返回图片。")
            try:
                captcha = captcha_provider(picture.content)
            except CaptchaRecognitionError:
                continue
            if not isinstance(captcha, str) or not captcha.strip():
                continue
            captcha = captcha.strip()
            verified = self.http.post_form(VERIFY_CAPTCHA, {"validateCode": captcha})
            try:
                result = verified.json()
            except ValueError:
                raise ProtocolError("验证码校验接口返回非 JSON 内容。") from None
            if not isinstance(result, dict) or not isinstance(result.get("state"), str):
                raise ProtocolError("验证码校验接口缺少 state。")
            if result["state"] != "failed":
                return captcha
        raise AuthenticationError("验证码自动识别或校验连续失败 3 次，请稍后重新登录。")
