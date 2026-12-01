"""反推与签到流程的单元测试（标准库 unittest，无需额外依赖）。"""

import json
import math
import unittest
from unittest.mock import patch

from swu_checkin.cache import CheckinContext
from swu_checkin.location import (
    DEFAULT_CHECKIN_ORIGIN,
    CheckinLocationVerification,
    offset_coordinates,
    parse_radius_meters,
    parse_verify_distance,
    solve_checkin_coordinates,
)

CENTER = (29.816706, 106.418752)
RADIUS_METERS = 200.0
METERS_PER_DEGREE_LATITUDE = 111_320.0


def distance_meters(origin: tuple[float, float], point: tuple[float, float]) -> float:
    north = (point[0] - origin[0]) * METERS_PER_DEGREE_LATITUDE
    east_scale = METERS_PER_DEGREE_LATITUDE * math.cos(math.radians(origin[0]))
    east = (point[1] - origin[1]) * east_scale
    return math.hypot(east, north)


def make_verify(center=CENTER, radius=RADIUS_METERS, with_distance=True):
    """构造一个按圆形范围判定的 verify 桩。"""

    def verify(latitude: float, longitude: float) -> CheckinLocationVerification:
        distance = distance_meters(center, (latitude, longitude))
        if distance <= radius:
            return CheckinLocationVerification(True, "当前在签到范围内")
        if not with_distance:
            return CheckinLocationVerification(False, "当前不在签到范围内")
        return CheckinLocationVerification(
            False,
            f"当前不在签到范围内，距离签到中心{distance:.1f}米，超出签到半径",
            distance,
            "distance",
        )

    return verify


class ParseTests(unittest.TestCase):
    def test_parse_radius_variants(self):
        self.assertEqual(parse_radius_meters("500米"), 500.0)
        self.assertEqual(parse_radius_meters("0.5公里"), 500.0)
        self.assertEqual(parse_radius_meters("2000"), 2000.0)
        self.assertEqual(parse_radius_meters(100), 100.0)
        self.assertIsNone(parse_radius_meters("米"))
        self.assertIsNone(parse_radius_meters("0"))
        self.assertIsNone(parse_radius_meters(None))

    def test_parse_verify_distance_prefers_excess(self):
        self.assertEqual(
            parse_verify_distance("当前不在签到范围内，距离签到中心835.2米，超出签到半径35米"),
            ("excess", 35.0),
        )
        self.assertEqual(parse_verify_distance("距离签到中心 120 米"), ("distance", 120.0))
        self.assertEqual(parse_verify_distance("当前在签到范围内"), (None, None))

    def test_offset_coordinates_moves_in_expected_direction(self):
        latitude, longitude = offset_coordinates(*CENTER, 0.0, 100.0)
        self.assertGreater(latitude, CENTER[0])
        self.assertAlmostEqual(longitude, CENTER[1], places=7)
        self.assertAlmostEqual(distance_meters(CENTER, (latitude, longitude)), 100.0, delta=1.0)


class SolverTests(unittest.TestCase):
    def test_inside_area_uses_one_probe(self):
        result = solve_checkin_coordinates(make_verify(), *CENTER, RADIUS_METERS)
        self.assertTrue(result.is_area)
        self.assertEqual(result.probes, 1)
        self.assertFalse(result.adjusted)

    def test_reverse_from_far_away_reaches_area(self):
        start = offset_coordinates(*CENTER, 900.0, -700.0)
        result = solve_checkin_coordinates(
            make_verify(), start[0], start[1], RADIUS_METERS, fallback_origin=DEFAULT_CHECKIN_ORIGIN
        )
        self.assertTrue(result.is_area)
        self.assertTrue(result.adjusted)
        self.assertLessEqual(distance_meters(CENTER, (result.latitude, result.longitude)), RADIUS_METERS)
        self.assertLess(result.probes, 20)

    def test_blind_probe_when_tip_has_no_distance(self):
        start = offset_coordinates(*CENTER, 500.0, 0.0)
        result = solve_checkin_coordinates(
            make_verify(with_distance=False),
            start[0],
            start[1],
            RADIUS_METERS,
            fallback_origin=DEFAULT_CHECKIN_ORIGIN,
        )
        self.assertTrue(result.is_area)
        self.assertLessEqual(distance_meters(CENTER, (result.latitude, result.longitude)), RADIUS_METERS)

    def test_gives_up_when_never_inside(self):
        def never(_latitude: float, _longitude: float) -> CheckinLocationVerification:
            return CheckinLocationVerification(False, "当前不在签到范围内，距离签到中心800米", 800.0, "distance")

        start = offset_coordinates(*CENTER, 3000.0, 3000.0)
        result = solve_checkin_coordinates(never, start[0], start[1], RADIUS_METERS)
        self.assertFalse(result.is_area)
        self.assertLess(result.probes, 30)


class CheckInFlowTests(unittest.TestCase):
    def setUp(self):
        # 包 __init__ 把 check_in 名字导成了函数，这里取模块本体做打桩。
        import importlib

        self.module = importlib.import_module("swu_checkin.check_in")
        self.posted: list[dict] = []
        self.dormitory_calls = 0

    def _fake_response(self, payload: dict):
        class Response:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return payload

        return Response()

    def _patch_env(self, verify_fn, submit_payload=None):
        # 模块里调用的是 verify_checkin_location(token, location, profile, timeout)，
        # 而 verify_fn 是只吃坐标的桩，这里统一包一层。
        def verify_stub(_token, _location, profile, _timeout):
            return verify_fn(profile["latitude"], profile["longitude"])

        dormitory = {
            "code": 200,
            "msg": "成功",
            "data": {
                "columnList": [
                    {"prop": "qsqddd", "value": "橘园十一舍"},
                    {"prop": "qdbj", "value": "200m"},
                ]
            },
        }

        def fake_get_dormitory(_token, _timeout):
            self.dormitory_calls += 1
            return dormitory

        def fake_post(_url, **kwargs):
            self.posted.append(json.loads(kwargs["data"]))
            return self._fake_response(submit_payload or {"code": 200, "msg": "成功"})

        return [
            patch.object(self.module, "get_token", lambda _u, _p, _t: "token"),
            patch.object(self.module, "_check_vacation_enabled", lambda _ctx, _t: False),
            patch.object(
                self.module,
                "get_transition_today",
                lambda _t, _t2: {"formId": "form-1", "id": "instance-1", "qdzt": "未签到"},
            ),
            patch.object(self.module, "get_student_id", lambda _t, _t2: "20260001"),
            patch.object(self.module, "get_dormitory", fake_get_dormitory),
            patch.object(self.module, "verify_checkin_location", verify_stub),
            patch.object(self.module.requests, "post", fake_post),
        ]

    def test_flow_locates_before_submitting(self):
        verify = make_verify()
        patches = self._patch_env(verify)
        for item in patches:
            item.start()
        try:
            result = self.module.run_check_in("user", "pass")
        finally:
            for item in patches:
                item.stop()

        self.assertEqual(result, 1)
        self.assertEqual(self.dormitory_calls, 1)  # 只取一次宿舍信息
        self.assertEqual(len(self.posted), 1)
        payload = self.posted[0]
        self.assertEqual(payload["qsqddd"], "橘园十一舍")
        self.assertEqual(payload["qdbj"], "200m")
        self.assertEqual(payload["xh"], "20260001")
        latitude = payload["qddz"]["latitude"]
        longitude = payload["qddz"]["longitude"]
        self.assertLessEqual(distance_meters(CENTER, (latitude, longitude)), RADIUS_METERS)
        self.assertTrue(payload["qddz"]["isArea"])

    def test_no_submit_when_never_reaches_area(self):
        def never(_latitude: float, _longitude: float):
            return CheckinLocationVerification(False, "当前不在签到范围内，距离签到中心900米", 900.0, "distance")

        patches = self._patch_env(never)
        for item in patches:
            item.start()
        try:
            result = self.module.run_check_in("user", "pass")
        finally:
            for item in patches:
                item.stop()

        self.assertEqual(result, 6)
        self.assertEqual(self.posted, [])

    def test_missing_radius_returns_network_error(self):
        dormitory = {
            "code": 200,
            "data": {"columnList": [{"prop": "qsqddd", "value": "橘园十一舍"}]},
        }
        patches = [
            patch.object(self.module, "get_token", lambda _u, _p, _t: "token"),
            patch.object(self.module, "_check_vacation_enabled", lambda _ctx, _t: False),
            patch.object(
                self.module,
                "get_transition_today",
                lambda _t, _t2: {"formId": "form-1", "id": "instance-1", "qdzt": "未签到"},
            ),
            patch.object(self.module, "get_student_id", lambda _t, _t2: "20260001"),
            patch.object(self.module, "get_dormitory", lambda _t, _t2: dormitory),
            patch.object(self.module.requests, "post", lambda *_a, **_k: None),
        ]
        for item in patches:
            item.start()
        try:
            result = self.module.run_check_in("user", "pass")
        finally:
            for item in patches:
                item.stop()

        self.assertEqual(result, 4)
        self.assertEqual(self.posted, [])


class ContextTests(unittest.TestCase):
    def test_context_tracks_solved_state(self):
        ctx = CheckinContext(token="t", address="橘园十一舍", radius_meters=200.0)
        self.assertFalse(ctx.has_solved_coordinates())
        ctx.solved_latitude = 29.81
        ctx.solved_longitude = 106.41
        ctx.is_area = True
        self.assertTrue(ctx.has_solved_coordinates())
        self.assertEqual(ctx.map_profile()["address"], "橘园十一舍")
        self.assertNotIn("token", ctx.as_dict())

    def test_start_coordinates_falls_back_to_default(self):
        ctx = CheckinContext()
        self.assertIsNone(ctx.start_coordinates())
        ctx.latitude = 29.8
        ctx.longitude = 106.4
        self.assertEqual(ctx.start_coordinates(), (29.8, 106.4))


if __name__ == "__main__":
    unittest.main()
