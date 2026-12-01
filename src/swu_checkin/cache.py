"""会话上下文 - 在一次 action 中复用 token、学号、宿舍信息与反推结果"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CheckinContext:
    """签到会话上下文，存储一次 action 中需要复用的数据"""

    # 认证信息
    token: str | None = None

    # 学生信息
    student_id: str | None = None

    # 宿舍信息：地址 / 半径 / 接口给出的坐标（可能没有）
    dormitory_data: dict | None = None
    address: str | None = None
    radius_raw: str | None = None
    radius_meters: float | None = None
    latitude: float | None = None
    longitude: float | None = None
    # 提交用的完整地图字段（netType/cityAdCode 等），来自宿舍接口的坐标列
    location_profile: dict = field(default_factory=dict)

    # 反推结果
    solved_latitude: float | None = None
    solved_longitude: float | None = None
    is_area: bool = False
    verify_tip: str = ""
    probes: int = 0

    # 签到任务信息
    transition: dict | None = None

    def is_authenticated(self) -> bool:
        """是否已认证"""
        return bool(self.token)

    def has_dormitory_info(self) -> bool:
        """是否已拿到签到地址和半径"""
        return bool(self.address) and self.radius_meters is not None

    def has_student_id(self) -> bool:
        """是否已获取学号"""
        return bool(self.student_id)

    def has_transition(self) -> bool:
        """是否已获取签到任务"""
        return self.transition is not None

    def has_solved_coordinates(self) -> bool:
        """是否已反推出落在签到范围内的坐标"""
        return self.is_area and self.solved_latitude is not None and self.solved_longitude is not None

    def start_coordinates(self) -> tuple[float, float] | None:
        """反推起点：接口给了坐标就用它，否则交给程序默认起点。"""
        if self.latitude is not None and self.longitude is not None:
            return self.latitude, self.longitude
        return None

    def map_profile(self) -> dict:
        """verify 与提交都用这份地图字段。"""
        profile = dict(self.location_profile)
        profile["address"] = self.address
        profile["latitude"] = self.latitude
        profile["longitude"] = self.longitude
        return profile

    def as_dict(self) -> dict[str, Any]:
        """可序列化快照，便于缓存或日志（不含 token）。"""
        return {
            "student_id": self.student_id,
            "address": self.address,
            "radius": self.radius_raw,
            "radius_meters": self.radius_meters,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "solved_latitude": self.solved_latitude,
            "solved_longitude": self.solved_longitude,
            "is_area": self.is_area,
            "verify_tip": self.verify_tip,
            "probes": self.probes,
        }
