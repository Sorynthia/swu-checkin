import pytest
import requests

from src.models import Site
from src.storage import Store, account_digest


def _site(site_id="S1", name="中心", lon=106.2, lat=29.8, radius=500.0):
    return Site(site_id, name, lon, lat, radius)


def test_session_cookie_round_trip_is_account_scoped(tmp_path):
    store = Store(tmp_path)
    session = requests.Session()
    session.cookies.set("sid", "abc", domain="ehallxgdt.swu.edu.cn", path="/", secure=True)
    session.cookies.set("outside", "ignored", domain="example.com", path="/")
    store.save_session("student", session)

    restored = requests.Session()
    assert store.load_session("student", restored) is True
    assert restored.cookies.get("sid") == "abc"
    assert restored.cookies.get("outside") is None
    assert store.load_session("someone-else", requests.Session()) is False
    assert account_digest("student") != account_digest("someone-else")


def test_address_lifecycle_and_server_coordinate_refresh(tmp_path):
    store = Store(tmp_path)
    original = _site()
    store.sync_server_sites("alice", [original])
    addresses = store.list_addresses("alice")
    assert len(addresses) == 1
    assert addresses[0].name == "中心"
    assert addresses[0].is_default is True

    custom = store.add_address("alice", original, "宿舍")
    store.rename_address("alice", addresses[0].id, "教学楼")
    names = [item.name for item in store.list_addresses("alice")]
    assert names == ["教学楼", "宿舍"]

    refreshed = _site(name="新的中心名称", lon=106.3, lat=29.9, radius=800.0)
    store.sync_server_sites("alice", [refreshed])
    after = store.list_addresses("alice")
    assert [item.name for item in after] == ["教学楼", "宿舍"]
    assert all(item.longitude == pytest.approx(106.3) for item in after)
    assert all(item.latitude == pytest.approx(29.9) for item in after)
    assert all(item.radius_m == pytest.approx(800.0) for item in after)

    store.delete_address("alice", custom.id)
    assert [item.name for item in store.list_addresses("alice")] == ["教学楼"]
    assert store.list_addresses("bob") == []

    store.restore_defaults("alice", [refreshed])
    restored = store.list_addresses("alice")
    assert len(restored) == 1
    assert restored[0].name == "新的中心名称"
    assert restored[0].is_default is True


def test_address_operations_are_isolated_between_accounts(tmp_path):
    store = Store(tmp_path)
    site = _site()
    store.add_address("alice", site, "Alice 的地址")
    store.add_address("bob", site, "Bob 的地址")
    alice = store.list_addresses("alice")
    bob = store.list_addresses("bob")
    assert [item.name for item in alice] == ["Alice 的地址"]
    assert [item.name for item in bob] == ["Bob 的地址"]

    with pytest.raises(ValueError):
        store.rename_address("alice", bob[0].id, "越权修改")
    with pytest.raises(ValueError):
        store.delete_address("alice", bob[0].id)
    assert [item.name for item in store.list_addresses("bob")] == ["Bob 的地址"]


def test_blank_address_names_are_rejected(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(ValueError):
        store.add_address("alice", _site(), "   ")
    store.sync_server_sites("alice", [_site()])
    address = store.list_addresses("alice")[0]
    with pytest.raises(ValueError):
        store.rename_address("alice", address.id, " ")
