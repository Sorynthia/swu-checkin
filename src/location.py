"""按 verify 接口返回的距离反推落在签到范围内的经纬度。

verify 接口是黑盒：上报一组地图数据，返回 ``isArea`` 和提示文本，提示里带与签到点
的距离（米）。本模块把它当距离 oracle：

1. 先验证起点坐标，在范围内就直接采用；
2. 不在范围内时切到程序内置起点（签到中心不随人变，起点固定可复用）；
3. 以锚点为原点，向正东、正北各测一次距离，凑够三点后做线性化多边定位；
4. 解出的圆心不通过时，再沿两条对角线补测两点，把全部测距样本一起丢进最小二乘
   重解——单点测距被取整时，多点拟合能把误差摊薄；
5. 每轮的新测距都按锚点偏移累积进样本集，距离没有改善就提前停；
6. tip 里解析不出距离时退化成八方向盲搜。

最终结论一律来自最后一次 verify 响应：没通过就是没通过，调用方据此拒绝签到。
"""

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

VERIFY_URL = "https://of.swu.edu.cn/gateway/fighter-baida/api/cqlc/verify"
VERIFY_BUSINESS_KEY = "d7402bfaebf411f1b5760242ac130002"

METERS_PER_DEGREE_LATITUDE = 111_320.0
MAX_SOLVE_RADIUS_METERS = 5000.0
DEFAULT_MAX_ROUNDS = 2
DEFAULT_MARGIN_RATIO = 0.35
MIN_PROBE_STEP_METERS = 15.0
MAX_PROBE_STEP_METERS = 3000.0
BLIND_PROBE_STEP_METERS = 60.0
COORDINATE_DECIMALS = 7
MAX_VERIFY_PROBES = 24

# 程序内置的兜底坐标：找不到可用坐标时先落到这里，再由 verify 反推进签到范围。
DEFAULT_CHECKIN_LATITUDE = 29.816706
DEFAULT_CHECKIN_LONGITUDE = 106.418752
DEFAULT_CHECKIN_ORIGIN = (DEFAULT_CHECKIN_LATITUDE, DEFAULT_CHECKIN_LONGITUDE)

# 「超出签到范围 35 米」「距离签到中心 835.2 米」这类提示里的数字。
_MEASURE_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(公里|千米|km|KM|Km|米|m|M)?")
_EXCESS_PATTERN = re.compile(r"(?:超出|超过)[^\d]{0,6}?(\d+(?:\.\d+)?)\s*(公里|千米|km|KM|Km|米|m|M)?")
_DISTANCE_PATTERN = re.compile(r"(?:距离|相距|偏离)[^\d]{0,10}?(\d+(?:\.\d+)?)\s*(公里|千米|km|KM|Km|米|m|M)?")
_KILOMETER_UNITS = frozenset({"公里", "千米", "km", "KM", "Km"})

VerifyCallback = Callable[[float, float], "CheckinLocationVerification"]


@dataclass(frozen=True)
class CheckinLocationVerification:
    is_area: bool
    tip: str
    # 与签到点（或签到范围边界）的距离，单位米；接口未给出可解析距离时为 None。
    distance_meters: float | None = None
    # "distance" 表示到签到点的直线距离，"excess" 表示超出签到范围的米数。
    distance_kind: str | None = None


@dataclass(frozen=True)
class LocationSolveResult:
    latitude: float
    longitude: float
    verification: CheckinLocationVerification
    rounds: int = 0
    probes: int = 0
    adjusted: bool = False

    @property
    def is_area(self) -> bool:
        return self.verification.is_area

    @property
    def tip(self) -> str:
        return self.verification.tip


class SwudkVerifyError(ValueError):
    """verify 接口返回了失败或无法解析的响应。"""


def _measure_value(match: re.Match[str]) -> float:
    value = float(match.group(1))
    if match.group(2) in _KILOMETER_UNITS:
        value *= 1000
    return value


def parse_verify_distance(tip: object) -> tuple[str | None, float | None]:
    """从 tip 里解析距离，返回 (语义, 米数)。"""
    text = str(tip or "").strip()
    if not text:
        return None, None

    excess = _EXCESS_PATTERN.search(text)
    if excess is not None:
        return "excess", _measure_value(excess)

    distance = _DISTANCE_PATTERN.search(text)
    if distance is not None:
        return "distance", _measure_value(distance)

    measure = _MEASURE_PATTERN.search(text)
    if measure is not None:
        return None, _measure_value(measure)
    return None, None


def parse_radius_meters(value: object) -> float | None:
    """把签到半径解析成米，支持 "500米"、"0.5公里"、500。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        meters = float(value)
    else:
        match = _MEASURE_PATTERN.search(str(value).strip())
        if match is None:
            return None
        meters = _measure_value(match)
    if not math.isfinite(meters) or meters <= 0:
        return None
    return meters


def build_location_map_data(location: str, profile: dict) -> dict:
    """构造 verify 的地图数据，字段顺序和默认值与线上客户端一致。"""
    try:
        latitude = float(profile.get("latitude"))
        longitude = float(profile.get("longitude"))
    except (TypeError, ValueError) as exc:
        raise ValueError("签到地址缺少有效经纬度，无法验证") from exc
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError("签到地址经纬度无效，无法验证")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("签到地址经纬度超出有效范围，无法验证")

    return {
        "errorCode": 0,
        "errorMessage": "",
        "locationType": profile.get("locationType", 5),
        "accuracy": profile.get("accuracy", 30),
        "latitude": latitude,
        "longitude": longitude,
        "province": profile.get("province", ""),
        "city": profile.get("city", ""),
        "district": profile.get("district", ""),
        "road": profile.get("road", ""),
        "address": location,
        "netType": profile.get("netType", "wifi"),
        "operatorType": profile.get("operatorType", "unknown"),
        "imei": profile.get("imei", "imei"),
        "time": int(time.time() * 1000),
        "provider": profile.get("provider", "lbs"),
        "isFromMock": bool(profile.get("isFromMock", False)),
        "isGpsEnabled": bool(profile.get("isGpsEnabled", True)),
        "isWifiEnabled": bool(profile.get("isWifiEnabled", True)),
        "isMobileEnabled": bool(profile.get("isMobileEnabled", True)),
        "isOffset": bool(profile.get("isOffset", True)),
        "cityAdCode": profile.get("cityAdCode", "023"),
        "districtAdCode": profile.get("districtAdCode", "500109"),
    }


def verify_checkin_location(
    token: str,
    location: str,
    profile: dict,
    timeout: int = 10,
    session: requests.Session | None = None,
) -> CheckinLocationVerification:
    """调 verify 接口验证一组坐标是否落在签到范围内。"""
    token = str(token or "").strip()
    location = str(location or "").strip()
    if not token:
        raise SwudkVerifyError("认证 token 为空")
    if not location:
        raise SwudkVerifyError("签到地址为空，无法验证")

    map_data = build_location_map_data(location, profile)
    active = session or requests
    response = active.post(
        VERIFY_URL,
        params={"businessKey": VERIFY_BUSINESS_KEY},
        headers={
            "fighter-auth-token": token,
            "Content-Type": "application/json;charset=UTF-8",
        },
        json={"mapData": map_data},
        timeout=timeout,
    )
    if response.status_code in {401, 403}:
        raise SwudkVerifyError(f"认证 token 已失效：HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise SwudkVerifyError(f"签到地址验证接口返回了无法解析的数据：HTTP {response.status_code}") from exc
    if not isinstance(payload, dict):
        raise SwudkVerifyError("签到地址验证接口返回了非 JSON 对象")

    code = payload.get("code", payload.get("status"))
    if code is not None and str(code).strip().lower() not in {"0", "200", "success", "ok", "true"}:
        message = str(payload.get("msg") or payload.get("message") or "未知错误")
        raise SwudkVerifyError(f"签到地址验证失败：code={code}，{message}")

    data = payload.get("data")
    is_area = data.get("isArea") if isinstance(data, dict) else None
    if not isinstance(is_area, bool):
        raise SwudkVerifyError("签到地址验证接口响应缺少 data.isArea")

    tip = str(data.get("tip") or "签到地址验证完成").strip()
    distance_kind, distance_meters = parse_verify_distance(tip)
    return CheckinLocationVerification(
        is_area=is_area,
        tip=tip,
        distance_meters=distance_meters,
        distance_kind=distance_kind,
    )


def _normalize_coordinates(latitude: object, longitude: object) -> tuple[float, float]:
    try:
        lat = float(latitude)  # type: ignore[arg-type]
        lon = float(longitude)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError("签到地址缺少有效经纬度，无法验证") from exc
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("签到地址经纬度无效，无法验证")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("签到地址经纬度超出有效范围，无法验证")
    return lat, lon


def offset_coordinates(
    latitude: float,
    longitude: float,
    east_meters: float = 0.0,
    north_meters: float = 0.0,
) -> tuple[float, float]:
    """按东/北方向的米数偏移经纬度（局部平面近似，校园尺度足够）。"""
    lat = latitude + north_meters / METERS_PER_DEGREE_LATITUDE
    longitude_scale = METERS_PER_DEGREE_LATITUDE * max(math.cos(math.radians(latitude)), 1e-6)
    lon = longitude + east_meters / longitude_scale
    return _normalize_coordinates(round(lat, COORDINATE_DECIMALS), round(lon, COORDINATE_DECIMALS))


def _bearing_offsets(meters: float, bearing_degrees: float) -> tuple[float, float]:
    radians = math.radians(bearing_degrees)
    return meters * math.sin(radians), meters * math.cos(radians)


def _effective_distance(
    verification: CheckinLocationVerification,
    radius: float | None,
) -> float | None:
    """把 tip 距离统一换算成「到签到点的距离」。"""
    meters = verification.distance_meters
    if meters is None:
        return None
    if verification.distance_kind == "excess":
        return meters + radius if radius and radius > 1 else meters
    return meters


def _unreachable_center(
    verification: CheckinLocationVerification,
    radius: float | None,
) -> bool:
    """已经站在签到中心却仍被判不在范围内：再移动也没用。"""
    if verification.is_area:
        return False
    distance = _effective_distance(verification, radius)
    return distance is not None and distance <= 1.0


def _probe_directions(
    measurements: list[tuple[float, float, float]],
    step: float,
) -> list[tuple[float, float]]:
    """已有第二个样本时沿其垂直方向探一次就够解算，否则补正东/正北两点。"""
    if len(measurements) >= 2:
        east, north, _ = measurements[1]
        length = math.hypot(east, north)
        if length >= max(step * 0.1, 10.0):
            return [(-north / length * step, east / length * step)]
    return [(step, 0.0), (0.0, step)]


def _target_distance(radius: float | None, distance: float) -> float:
    """反推目标：尽量靠近圆心，保证一定落在范围内。"""
    if radius and radius > 1:
        return max(radius * DEFAULT_MARGIN_RATIO, 1.0)
    return max(min(distance * 0.3, 20.0), 1.0)


def _probe_step(distance: float, radius: float | None, target: float) -> float:
    """探测步长要明显大于待修正距离，否则三点定位会放大测距误差。"""
    needed = abs(distance - target)
    reference = radius if radius and radius > 1 else max(distance, 30.0)
    return min(max(needed, reference * 0.4, MIN_PROBE_STEP_METERS), MAX_PROBE_STEP_METERS)


def _least_squares_center(
    distance_origin: float,
    samples: list[tuple[float, float, float]],
) -> tuple[float, float] | None:
    """线性化多边定位：N 个测距点做最小二乘，返回圆心相对原点的 (东, 北) 偏移米数。"""
    if not samples or not math.isfinite(distance_origin):
        return None

    sxx = sxy = syy = sxb = syb = 0.0
    for east, north, distance in samples:
        if not (math.isfinite(east) and math.isfinite(north) and math.isfinite(distance)):
            return None
        weighted = east * east + north * north + distance_origin * distance_origin - distance * distance
        sxx += 4.0 * east * east
        sxy += 4.0 * east * north
        syy += 4.0 * north * north
        sxb += 2.0 * east * weighted
        syb += 2.0 * north * weighted

    determinant = sxx * syy - sxy * sxy
    scale = max(abs(sxx), abs(syy), 1.0)
    if not math.isfinite(determinant) or abs(determinant) <= 1e-12 * scale * scale:
        return None

    east = (syy * sxb - sxy * syb) / determinant
    north = (sxx * syb - sxy * sxb) / determinant
    if not (math.isfinite(east) and math.isfinite(north)):
        return None
    if math.hypot(east, north) > MAX_SOLVE_RADIUS_METERS:
        return None
    return east, north


def _relative_offsets(
    anchor_latitude: float,
    anchor_longitude: float,
    latitude: float,
    longitude: float,
) -> tuple[float, float]:
    """把绝对坐标换算成相对锚点的 (东, 北) 偏移米数。"""
    north = (latitude - anchor_latitude) * METERS_PER_DEGREE_LATITUDE
    east_scale = METERS_PER_DEGREE_LATITUDE * max(math.cos(math.radians(anchor_latitude)), 1e-6)
    east = (longitude - anchor_longitude) * east_scale
    return east, north


def _solve_from_measurements(
    measurements: list[tuple[float, float, float]],
) -> tuple[float, float] | None:
    """用累积的测距样本解圆心；样本第一项必须是锚点自身的 (0, 0, 距离)。"""
    if len(measurements) < 3 or measurements[0][:2] != (0.0, 0.0):
        return None
    return _least_squares_center(measurements[0][2], measurements[1:])


def _gradient_step(
    latitude: float,
    longitude: float,
    distance_origin: float,
    distance_east: float | None,
    distance_north: float | None,
    step: float,
    target: float,
) -> tuple[float, float] | None:
    """三点定位失败时，用测距差分估计梯度方向往圆心走。"""
    slope_east = (distance_east - distance_origin) / step if distance_east is not None else 0.0
    slope_north = (distance_north - distance_origin) / step if distance_north is not None else 0.0
    norm = math.hypot(slope_east, slope_north)
    if norm < 1e-9:
        return None
    travel = min(max(distance_origin - target, 1.0), 500.0)
    return offset_coordinates(
        latitude,
        longitude,
        -slope_east / norm * travel,
        -slope_north / norm * travel,
    )


def _blind_probe(
    verify: VerifyCallback,
    latitude: float,
    longitude: float,
    radius: float | None,
) -> tuple[tuple[float, float, CheckinLocationVerification] | None, int]:
    """拿不到距离时，按八个方位盲试一圈。"""
    step = radius * 0.6 if radius and radius > 1 else BLIND_PROBE_STEP_METERS
    probes = 0
    for bearing in range(0, 360, 45):
        east, north = _bearing_offsets(step, bearing)
        candidate_latitude, candidate_longitude = offset_coordinates(latitude, longitude, east, north)
        verification = verify(candidate_latitude, candidate_longitude)
        probes += 1
        if verification.is_area:
            return (candidate_latitude, candidate_longitude, verification), probes
    return None, probes


def solve_checkin_coordinates(
    verify: VerifyCallback,
    latitude: float,
    longitude: float,
    radius: float | None = None,
    *,
    fallback_origin: tuple[float, float] | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    max_probes: int = MAX_VERIFY_PROBES,
) -> LocationSolveResult:
    """返回一组通过 verify 的坐标；始终无法通过时返回距离最近的尝试与最后一次验证结果。

    请求次数（最少优先）：
    1. 起始坐标在范围内 -> 1 次；
    2. 起始坐标不在范围、程序默认起点在范围内 -> 2 次；
    3. 都不在范围 -> 默认起点加正东/正北两次探测做三点定位，再确认一次 -> 4 次；
    4. 定位点仍不通过时才进入下一轮，且距离没有改善就提前结束。
    """
    origin_latitude, origin_longitude = _normalize_coordinates(latitude, longitude)
    rounds = 0
    probes = 0

    verification = verify(origin_latitude, origin_longitude)
    probes += 1
    if verification.is_area:
        return LocationSolveResult(origin_latitude, origin_longitude, verification, probes=probes)
    if _unreachable_center(verification, radius):
        return LocationSolveResult(origin_latitude, origin_longitude, verification, probes=probes)

    anchor_latitude, anchor_longitude = origin_latitude, origin_longitude
    anchor_verification = verification
    origin_verification = verification

    if fallback_origin is not None:
        fallback_latitude, fallback_longitude = _normalize_coordinates(*fallback_origin)
        if (fallback_latitude, fallback_longitude) != (origin_latitude, origin_longitude):
            fallback_verification = verify(fallback_latitude, fallback_longitude)
            probes += 1
            if fallback_verification.is_area:
                return LocationSolveResult(
                    fallback_latitude,
                    fallback_longitude,
                    fallback_verification,
                    probes=probes,
                    adjusted=True,
                )
            anchor_latitude, anchor_longitude = fallback_latitude, fallback_longitude
            anchor_verification = fallback_verification

    base_latitude, base_longitude = anchor_latitude, anchor_longitude
    verification = anchor_verification
    best_latitude, best_longitude = anchor_latitude, anchor_longitude
    best_verification = anchor_verification
    best_distance = _effective_distance(anchor_verification, radius)

    measurements: list[tuple[float, float, float]] = []
    if best_distance is not None:
        measurements.append((0.0, 0.0, best_distance))
        origin_distance = _effective_distance(origin_verification, radius)
        if origin_distance is not None and (anchor_latitude, anchor_longitude) != (
            origin_latitude,
            origin_longitude,
        ):
            measurements.append(
                (
                    *_relative_offsets(anchor_latitude, anchor_longitude, origin_latitude, origin_longitude),
                    origin_distance,
                )
            )

    def measure(candidate_latitude: float, candidate_longitude: float) -> CheckinLocationVerification:
        nonlocal probes
        if probes >= max_probes:
            raise SwudkVerifyError(f"反推签到坐标次数超过上限（{max_probes} 次）")
        result = verify(candidate_latitude, candidate_longitude)
        probes += 1
        distance = _effective_distance(result, radius)
        if distance is not None:
            east, north = _relative_offsets(anchor_latitude, anchor_longitude, candidate_latitude, candidate_longitude)
            measurements.append((east, north, distance))
        return result

    for _ in range(max(1, max_rounds)):
        rounds += 1
        distance = _effective_distance(verification, radius)
        target = _target_distance(radius, distance) if distance is not None else None
        candidate: tuple[float, float] | None = None
        step = 0.0

        if distance is not None and target is not None:
            step = _probe_step(distance, radius, target)
            distance_east: float | None = None
            distance_north: float | None = None
            for east_offset, north_offset in _probe_directions(measurements, step):
                probe_latitude, probe_longitude = offset_coordinates(
                    base_latitude, base_longitude, east_offset, north_offset
                )
                probe_verification = measure(probe_latitude, probe_longitude)
                if probe_verification.is_area:
                    return LocationSolveResult(
                        probe_latitude, probe_longitude, probe_verification, rounds, probes, True
                    )
                probe_distance = _effective_distance(probe_verification, radius)
                if north_offset == 0.0:
                    distance_east = probe_distance
                elif east_offset == 0.0:
                    distance_north = probe_distance

            center = _solve_from_measurements(measurements)
            if center is None:
                candidate = _gradient_step(
                    base_latitude,
                    base_longitude,
                    distance,
                    distance_east,
                    distance_north,
                    step,
                    target,
                )
            else:
                candidate = offset_coordinates(anchor_latitude, anchor_longitude, center[0], center[1])

        if candidate is None:
            found, extra_probes = _blind_probe(verify, base_latitude, base_longitude, radius)
            probes += extra_probes
            if found is not None:
                found_latitude, found_longitude, found_verification = found
                return LocationSolveResult(found_latitude, found_longitude, found_verification, rounds, probes, True)
            break

        candidate_latitude, candidate_longitude = _normalize_coordinates(*candidate)
        verification = measure(candidate_latitude, candidate_longitude)
        if verification.is_area:
            return LocationSolveResult(candidate_latitude, candidate_longitude, verification, rounds, probes, True)

        # 三点解偏出范围（半径小、测距被取整）：沿两条对角线再补测两点，用全部样本重解。
        if rounds == 1 and step > 0:
            diagonal = step / math.sqrt(2.0)
            for east_offset, north_offset in ((diagonal, -diagonal), (-diagonal, diagonal)):
                probe_latitude, probe_longitude = offset_coordinates(
                    base_latitude, base_longitude, east_offset, north_offset
                )
                probe_verification = measure(probe_latitude, probe_longitude)
                if probe_verification.is_area:
                    return LocationSolveResult(
                        probe_latitude, probe_longitude, probe_verification, rounds, probes, True
                    )

            refined_center = _solve_from_measurements(measurements)
            if refined_center is not None:
                refined_latitude, refined_longitude = offset_coordinates(
                    anchor_latitude, anchor_longitude, refined_center[0], refined_center[1]
                )
                if (refined_latitude, refined_longitude) != (candidate_latitude, candidate_longitude):
                    refined = measure(refined_latitude, refined_longitude)
                    if refined.is_area:
                        return LocationSolveResult(refined_latitude, refined_longitude, refined, rounds, probes, True)
                    candidate_latitude, candidate_longitude = refined_latitude, refined_longitude
                    verification = refined

        base_latitude, base_longitude = candidate_latitude, candidate_longitude
        if _unreachable_center(verification, radius):
            break
        candidate_distance = _effective_distance(verification, radius)
        if candidate_distance is None:
            best_latitude, best_longitude, best_verification = base_latitude, base_longitude, verification
            best_distance = None
            continue
        if best_distance is None or candidate_distance < best_distance:
            best_latitude, best_longitude, best_verification = base_latitude, base_longitude, verification
            best_distance = candidate_distance
            continue
        # 距离没有改善就不再消耗 verify 次数。
        break

    return LocationSolveResult(
        best_latitude,
        best_longitude,
        best_verification,
        rounds=rounds,
        probes=probes,
        adjusted=(best_latitude, best_longitude) != (origin_latitude, origin_longitude),
    )


__all__ = [
    "CheckinLocationVerification",
    "LocationSolveResult",
    "SwudkVerifyError",
    "DEFAULT_CHECKIN_LATITUDE",
    "DEFAULT_CHECKIN_LONGITUDE",
    "DEFAULT_CHECKIN_ORIGIN",
    "VERIFY_BUSINESS_KEY",
    "VERIFY_URL",
    "build_location_map_data",
    "offset_coordinates",
    "parse_radius_meters",
    "parse_verify_distance",
    "solve_checkin_coordinates",
    "verify_checkin_location",
]
