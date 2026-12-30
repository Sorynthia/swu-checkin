from decimal import Decimal, InvalidOperation

from .config import APP_ID, APP_NAME, PUBLIC_API, QUERY_CHECKIN, ADD_CHECKIN
from .errors import BusinessError, ProtocolError, OutcomeUnknown, XuegongError
from .models import Attendance, CheckinResult, Position


def require_success(result):
    if not isinstance(result, dict):
        raise ProtocolError("接口返回值必须是 JSON 对象。")
    if result.get("code") != "0":
        # Do not dump arbitrary server messages, which may contain credentials.
        raise BusinessError("接口业务状态失败，请在网页确认会话、权限与当前签到条件。")
    return result


def _select_role(roles, role_selector):
    if not isinstance(roles, list):
        raise ProtocolError("应用角色列表格式异常。")
    if not roles:
        raise BusinessError("当前账号没有应用角色。")

    candidates = {}
    for role in roles:
        if not isinstance(role, dict):
            continue
        role_id = role.get("ROLEID")
        if isinstance(role_id, str):
            role_id = role_id.strip()
        if not role_id or isinstance(role_id, bool) or not isinstance(role_id, (str, int)):
            continue
        # Keep the server's ID type for setAppRole and prefer a non-empty label.
        key = str(role_id)
        name = role.get("ROLENAME")
        original_id, label = candidates.setdefault(key, (role_id, ""))
        if not label and isinstance(name, str):
            candidates[key] = (original_id, name.strip())

    if not candidates:
        raise ProtocolError("应用角色列表中没有有效的角色 ID。")
    choices = tuple(candidates.values())
    if len(choices) == 1:
        return choices[0][0]
    if role_selector is None:
        raise BusinessError("当前账号有多个应用角色，请手动选择签到角色。")
    selected = role_selector(choices)
    for role_id, _ in choices:
        if selected == role_id:
            return role_id
    raise BusinessError("所选角色不在当前账号的应用角色列表中。")


class CheckinClient:
    def __init__(self, http, *, expected_user_id=None):
        self.http = http
        self.expected_user_id = expected_user_id

    def initialize(self, *, role_selector=None):
        roles = require_success(self.http.post_data(PUBLIC_API + "getUserRoles.do", {"APPID": APP_ID})).get("data")
        selected = _select_role(roles, role_selector)
        require_success(self.http.post_data(PUBLIC_API + "setAppRole.do", {
            "APPID": APP_ID, "APPNAME": APP_NAME, "ROLEID": selected,
        }))
        menus = require_success(self.http.post_data(PUBLIC_API + "getMenuInfo.do", {"APPNAME": APP_NAME})).get("data")
        if not isinstance(menus, list) or not any(isinstance(m,dict) and m.get("GNBS") == APP_NAME + "_jrqd" for m in menus):
            raise BusinessError("当前角色没有今日签到菜单，请确认角色权限或重新选择其他角色。")
        return selected

    def get_info(self):
        value = require_success(self.http.post_data(QUERY_CHECKIN, {}))
        attendance = Attendance.from_data(value.get("data"))
        record_user = attendance.record.get("XSBH")
        if self.expected_user_id and record_user and str(record_user) != str(self.expected_user_id):
            raise ProtocolError("返回记录与登录账号不一致，已停止操作。")
        return attendance

    def check_in(self, *, address=None, before=None):
        """Use a saved name while taking coordinates from the live server site."""
        before = self.get_info() if before is None else before
        if before.already_signed:
            return CheckinResult("already_signed", before)
        if not before.in_time:
            raise BusinessError("当前不在服务端返回的签到时间窗口内。")
        if address is not None:
            if not getattr(address, 'name', '').strip():
                raise ValueError("签到地址名称不能为空")
            selected = next((item for item in before.sites if item.id == address.site_id), None)
            if selected is None:
                raise BusinessError("保存地址关联的签到范围中心已不在服务器列表中，请恢复默认地址。")
            site = selected
            address_name = address.name.strip()
        else:
            site = before.configured_site()
            address_name = site.name
        position = Position(site.longitude, site.latitude, address_name)
        payload = {"DDDM": site.id, "QDDZ": position.address, "JDZB": position.longitude, "WDZB": position.latitude}
        # Never automatically retry a state-changing request.
        try:
            submitted = self.http.post_data(ADD_CHECKIN, payload, state_changing=True)
        except XuegongError:
            raise OutcomeUnknown("提交未获得有效业务响应，是否写入尚不确定；请先查询状态，勿重复提交。") from None
        require_success(submitted)
        try:
            after = self.get_info()
            record = after.record
            matches = after.already_signed and record.get("DDDM") == site.id and record.get("QDDZ") == position.address
            matches = matches and Decimal(str(record.get("JDZB"))) == Decimal(str(position.longitude))
            matches = matches and Decimal(str(record.get("WDZB"))) == Decimal(str(position.latitude))
        except (XuegongError, InvalidOperation, ValueError, TypeError):
            raise OutcomeUnknown("提交返回成功，但记录回查失败；请先查询状态，勿重复提交。") from None
        if not matches:
            raise OutcomeUnknown("提交返回成功，但回查记录与提交不一致；请在网页核对，勿重复提交。")
        return CheckinResult("signed", after)
