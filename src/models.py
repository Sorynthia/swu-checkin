from dataclasses import dataclass
import math

from .errors import ProtocolError, BusinessError


def number(value, name):
    if isinstance(value, bool):
        raise ValueError(name + " 不能是布尔值")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(name + " 必须是有限数值")
    return result


@dataclass(frozen=True)
class Position:
    longitude: float
    latitude: float
    address: str
    coordinate_system: str = "bd09"

    def __post_init__(self):
        object.__setattr__(self, "longitude", number(self.longitude, "经度"))
        object.__setattr__(self, "latitude", number(self.latitude, "纬度"))
        if not -180 <= self.longitude <= 180 or not -90 <= self.latitude <= 90:
            raise ValueError("经纬度超出有效范围")
        if not isinstance(self.address, str) or not self.address.strip():
            raise ValueError("需要当前位置的地址文本")
        if self.coordinate_system != "bd09":
            raise ValueError("签到位置必须标注为 bd09；不能将 GPS 或 GCJ02 原值混用")


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    longitude: float
    latitude: float
    radius: float


@dataclass(frozen=True)
class Attendance:
    config: dict
    sites: tuple[Site, ...]
    record: dict

    @classmethod
    def from_data(cls, data):
        try:
            if not isinstance(data, dict):
                raise ValueError("data")
            config = data.get("CONFIG_INFO", {})
            record = data.get("QD_INFO", {})
            rows = data.get("DD_LIST", [])
            if config is None:
                config = {}
            if record is None:
                record = {}
            if rows is None:
                rows = []
            if not isinstance(config, dict) or not isinstance(record, dict) or not isinstance(rows, list):
                raise ValueError("shape")
            sites = []
            # The application uses the first configured range center only.
            for row in rows[:1]:
                point = Position(row["JDZB"], row["WDZB"], "site")
                radius = number(row["YXFW"], "范围")
                if radius <= 0 or not isinstance(row["DDDM"], str) or not row["DDDM"]:
                    raise ValueError("site")
                name = row.get("QDDD")
                sites.append(Site(row["DDDM"], name if isinstance(name, str) else "", point.longitude, point.latitude, radius))
            return cls(config, tuple(sites), record)
        except (ValueError, TypeError, KeyError):
            raise ProtocolError("签到状态结构异常：检查签到范围中心经纬度、中心编号和正数 YXFW。") from None

    @property
    def already_signed(self):
        return str(self.record.get("HAS_QD", "0")) == "1"

    @property
    def in_time(self):
        return str(self.config.get("IN_TIME", "0")) == "1"

    def configured_site(self):
        """Select the first configured site."""
        if not self.sites:
            raise BusinessError("接口没有返回签到范围中心，无法生成签到坐标。")
        site = self.sites[0]
        if not site.name.strip():
            raise ProtocolError("选中的签到范围中心缺少 QDDD 名称，无法生成提交地址。")
        return site


@dataclass(frozen=True)
class CheckinResult:
    status: str
    attendance: Attendance
