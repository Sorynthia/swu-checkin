import json
import os
import time
from datetime import datetime
from getpass import getpass

import requests

from swu_checkin.cache import CheckinContext
from swu_checkin.get_info import get_dormitory, get_student_id, get_token, get_transition_today
from swu_checkin.location import (
    DEFAULT_CHECKIN_ORIGIN,
    SwudkVerifyError,
    parse_radius_meters,
    solve_checkin_coordinates,
    verify_checkin_location,
)

STATUS_MESSAGES = {
    0: "今日无签到记录",
    1: "签到成功",
    2: "已签到",
    3: "登录失败",
    4: "网络错误或数据异常",
    5: "请假期间无需签到",
    6: "无法反推到签到范围内",
}

# 终态不重试：成功 / 已签到 / 请假
# 其余（无记录、登录失败、网络异常）可能是抖动，打满次数才算失败
RETRYABLE_STATUS = {0, 3, 4}
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_DELAY = 8

SUBMIT_URL = "https://of.swu.edu.cn/gateway/fighter-baida/api/form-instance/save"
DEFAULT_CHECKIN_WINDOW = ["21:00", "23:30"]


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _check_vacation_enabled(ctx: CheckinContext, timeout: int) -> bool:
    """检查是否在请假期间"""
    headers = {"fighter-auth-token": ctx.token}
    url = "https://of.swu.edu.cn/gateway/fighter-baida/api/xsqjxj/listSelfLeaveData?pageNum=1&pageSize=10"

    try:
        response = requests.get(url=url, headers=headers, timeout=timeout)
        records = response.json().get("data", {}).get("records", [])

        if not records:
            return False

        latest = records[0]
        if latest.get("lcztmc") != "已同意":
            return False

        now = datetime.now()
        start = datetime.strptime(latest["kssj"], "%Y-%m-%d %H:%M")
        end = datetime.strptime(latest["jssj"], "%Y-%m-%d %H:%M")

        return start <= now <= end
    except (requests.exceptions.RequestException, KeyError, ValueError):
        return False


def _coerce_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # 过滤 NaN


def _parse_dormitory_columns(column_list: list) -> tuple[str | None, str | None, dict, dict]:
    """按 prop 解析宿舍接口的 columnList。

    返回 (签到地址, 签到半径原文, 接口给出的坐标, 坐标所在列的其余地图字段)。

    columnList 的列数和顺序都不固定：常见是 ``qsqddd`` 地址 + ``qdbj`` 半径两列，坐标列
    （``qddz`` 或其他 prop）有就带上，没有就交给反推从默认起点找。
    """
    address: str | None = None
    radius_raw: str | None = None
    coordinates: dict[str, float] = {}
    location_profile: dict = {}

    for item in column_list:
        if not isinstance(item, dict):
            continue
        prop = str(item.get("prop") or "")
        value = str(item.get("value") or "").strip()
        if prop == "qsqddd" and value:
            address = value
        elif prop == "qdbj" and value:
            radius_raw = value

        latitude = _coerce_float(item.get("latitude"))
        longitude = _coerce_float(item.get("longitude"))
        if latitude is not None and longitude is not None and not coordinates:
            coordinates = {"latitude": latitude, "longitude": longitude}
            location_profile = {
                key: item[key]
                for key in (
                    "netType",
                    "operatorType",
                    "imei",
                    "provider",
                    "isFromMock",
                    "isGpsEnabled",
                    "isWifiEnabled",
                    "isMobileEnabled",
                    "isOffset",
                    "cityAdCode",
                    "districtAdCode",
                )
                if item.get(key) is not None
            }

    # 没有 prop 标记时按线上列顺序兜底：[坐标, 地址, 半径]。
    if address is None or radius_raw is None:
        plain = [item for item in column_list if isinstance(item, dict)]
        if address is None and len(plain) >= 2:
            fallback_address = str(plain[1].get("value") or "").strip()
            address = fallback_address or None
        if radius_raw is None and len(plain) >= 3:
            fallback_radius = str(plain[2].get("value") or "").strip()
            radius_raw = fallback_radius or None

    return address, radius_raw, coordinates, location_profile


def load_checkin_info(ctx: CheckinContext, timeout: int) -> None:
    """登录后先把学号、签到地址、半径、接口坐标都取齐，再谈反推和签到。"""
    if not ctx.has_student_id():
        ctx.student_id = get_student_id(ctx.token, timeout)

    if ctx.has_dormitory_info():
        return

    dormitory_data = get_dormitory(ctx.token, timeout)
    column_list = dormitory_data.get("data", {}).get("columnList", [])
    address, radius_raw, coordinates, location_profile = _parse_dormitory_columns(column_list)
    if not address:
        raise ValueError("宿舍接口未返回签到地址")
    radius_meters = parse_radius_meters(radius_raw)
    if radius_meters is None:
        raise ValueError("宿舍接口未返回有效签到半径")

    ctx.dormitory_data = dormitory_data
    ctx.address = address
    ctx.radius_raw = radius_raw
    ctx.radius_meters = radius_meters
    ctx.location_profile = location_profile
    if coordinates:
        ctx.latitude = coordinates["latitude"]
        ctx.longitude = coordinates["longitude"]


def locate_checkin_coordinates(ctx: CheckinContext, timeout: int) -> None:
    """从默认经纬度（或接口坐标）开始反推，直到 verify 判定落在签到范围内。"""
    start = ctx.start_coordinates() or DEFAULT_CHECKIN_ORIGIN

    def verify(latitude: float, longitude: float):
        return verify_checkin_location(
            ctx.token,
            ctx.address or "",
            {**ctx.location_profile, "latitude": latitude, "longitude": longitude},
            timeout,
        )

    result = solve_checkin_coordinates(
        verify,
        start[0],
        start[1],
        ctx.radius_meters,
        fallback_origin=DEFAULT_CHECKIN_ORIGIN,
    )
    ctx.solved_latitude = result.latitude
    ctx.solved_longitude = result.longitude
    ctx.is_area = result.is_area
    ctx.verify_tip = result.tip
    ctx.probes = result.probes


def _submit_checkin(ctx: CheckinContext, timeout: int) -> int:
    """用反推出来的坐标提交签到；坐标没通过验证时不允许提交。"""
    if not ctx.has_solved_coordinates():
        return 6

    try:
        form_id = ctx.transition["formId"]
        record_id = ctx.transition["id"]

        if not ctx.has_student_id():
            ctx.student_id = get_student_id(ctx.token, timeout)
        if not ctx.has_dormitory_info():
            raise ValueError("宿舍信息未取到")

        headers = {
            "fighter-auth-token": ctx.token,
            "Content-Type": "application/json;charset=UTF-8",
        }
        params = {"formId": form_id, "isSubmitProcess": False}

        payload = {
            "id": record_id,
            "formId": form_id,
            "tsrq": time.strftime("%Y-%m-%d"),
            "xh": ctx.student_id,
            "qdsj": DEFAULT_CHECKIN_WINDOW,
            "qsqddd": ctx.address,
            "qdbj": ctx.radius_raw,
            "qddz": {
                "latitude": ctx.solved_latitude,
                "longitude": ctx.solved_longitude,
                "address": ctx.address,
                "netType": ctx.location_profile.get("netType") or "wifi",
                "operatorType": ctx.location_profile.get("operatorType") or "unknown",
                "imei": ctx.location_profile.get("imei") or "imei",
                "time": int(time.time() * 1000),
                "provider": ctx.location_profile.get("provider") or "lbs",
                "isFromMock": bool(ctx.location_profile.get("isFromMock")),
                "isGpsEnabled": bool(ctx.location_profile.get("isGpsEnabled", True)),
                "isWifiEnabled": bool(ctx.location_profile.get("isWifiEnabled", True)),
                "isMobileEnabled": bool(ctx.location_profile.get("isMobileEnabled")),
                "isOffset": bool(ctx.location_profile.get("isOffset", True)),
                "cityAdCode": ctx.location_profile.get("cityAdCode") or "023",
                "districtAdCode": ctx.location_profile.get("districtAdCode") or "500109",
                "isArea": True,
                "tip": ctx.verify_tip,
            },
        }

        response = requests.post(
            SUBMIT_URL,
            headers=headers,
            params=params,
            data=json.dumps(payload),
            timeout=timeout,
        )
        response.raise_for_status()
        return 1

    except requests.exceptions.RequestException:
        return 4
    except (KeyError, ValueError, TypeError):
        return 4


def run_check_in(username: str, password: str, timeout: int = 10) -> int:
    """
    执行一次宿舍签到：登录 -> 取信息 -> 反推经纬度 -> 到范围后提交。

    返回值:
        0: 今日无签到记录
        1: 签到成功
        2: 已签到
        3: 登录失败
        4: 网络错误或数据异常
        5: 请假期间无需签到
        6: 无法反推到签到范围内
    """
    try:
        # 创建会话上下文，避免一次 action 中重复调用
        ctx = CheckinContext()

        # 步骤1: 登录获取 token（只调用一次）
        ctx.token = get_token(username, password, timeout)
        if not ctx.token:
            return 3

        # 步骤2: 检查请假状态（只调用一次）
        if _check_vacation_enabled(ctx, timeout):
            return 5

        # 步骤3: 获取今日签到任务（只调用一次，存入上下文）
        ctx.transition = get_transition_today(ctx.token, timeout)
        if not ctx.transition:
            return 0

        # 步骤4: 检查是否已签到
        if ctx.transition.get("qdzt") == "已签到":
            return 2

        # 步骤5: 登录后先取学号、签到地址、半径、接口坐标
        load_checkin_info(ctx, timeout)

        # 步骤6: 从默认经纬度开始反推，直到 verify 判定在范围内
        locate_checkin_coordinates(ctx, timeout)
        if not ctx.has_solved_coordinates():
            return 6

        # 步骤7: 坐标到范围后再提交签到
        return _submit_checkin(ctx, timeout)

    except SwudkVerifyError:
        return 4
    except (KeyboardInterrupt, SystemExit):
        raise
    except (requests.exceptions.RequestException, KeyError, ValueError, TypeError, json.JSONDecodeError):
        return 4
    except Exception:
        return 4


def check_in_with_retry(
    username: str,
    password: str,
    timeout: int = 10,
    max_attempts: int | None = None,
    retry_delay: int | None = None,
) -> int:
    """
    执行签到，瞬时失败自动重试。

    可通过环境变量覆盖：
        SWUDK_MAX_ATTEMPTS  总尝试次数，默认 3
        SWUDK_RETRY_DELAY   首次重试等待秒数，之后指数退避，默认 8
    """
    attempts = max_attempts or _env_int("SWUDK_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)
    delay = retry_delay or _env_int("SWUDK_RETRY_DELAY", DEFAULT_RETRY_DELAY)
    last_result = 4

    for attempt in range(1, attempts + 1):
        last_result = run_check_in(username, password, timeout)
        if last_result not in RETRYABLE_STATUS or attempt >= attempts:
            return last_result

        wait = delay * (2 ** (attempt - 1))
        reason = STATUS_MESSAGES.get(last_result, "未知状态")
        print(f"第 {attempt}/{attempts} 次失败（{reason}），{wait} 秒后重试")
        time.sleep(wait)

    return last_result


def main() -> int:
    username = os.getenv("SWUDK_USERNAME") or input("校园网账号：").strip()
    password = os.getenv("SWUDK_PASSWORD") or getpass("校园网密码：")
    result = check_in_with_retry(username, password, 10)
    print(f"[{result}] {STATUS_MESSAGES.get(result, '未知状态')}")
    return 0 if result in {1, 2} else 1


# 兼容旧名字：from swu_checkin.check_in import check_in 仍然可用。
# 包层面 swu_checkin.check_in 现在是模块本体，不再被同名函数覆盖。
check_in = run_check_in


if __name__ == "__main__":
    raise SystemExit(main())
