"""通知渠道持久化的测试：查重、改名传播、删除清理计划引用、加密落盘。"""

from dataclasses import replace

import pytest

from models import NotificationChannel, TestPlan
from services import notify_store, plan_store, secret_store
from services.json_store import JsonListStore


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(
        notify_store,
        "_store",
        JsonListStore(tmp_path / "notifications.json", NotificationChannel.from_dict),
    )
    monkeypatch.setattr(
        plan_store,
        "_store",
        JsonListStore(tmp_path / "plans.json", TestPlan.from_dict),
    )
    yield


def _channel(name="飞书群"):
    return NotificationChannel(name=name, webhook_url="https://hook.example/x")


def test_add_channel_rejects_duplicate_names():
    """渠道名查重：计划按名字引用渠道，重名会互相覆盖。"""
    notify_store.add_channel(_channel())
    notify_store.add_channel(_channel("另一个"))
    with pytest.raises(ValueError, match="已存在"):
        notify_store.add_channel(_channel())


def test_rename_channel_keeps_plan_reference():
    """渠道改名不影响计划引用（按稳定 id 引用）。"""
    channel = _channel()
    notify_store.add_channel(channel)
    plan_store.add_plan(TestPlan(name="P1", notify_channel_ids=[channel.id, "其他渠道"]))

    notify_store.update_channel(0, replace(channel, name="飞书群V2"))

    plan = plan_store.get_plans()[0]
    assert plan.notify_channel_ids == [channel.id, "其他渠道"]


def test_delete_channel_with_refs_removes_plan_references():
    """删除渠道被计划引用时：从计划中移除（计划保留），返回受影响计划名。"""
    channel = _channel()
    notify_store.add_channel(channel)
    plan_store.add_plan(TestPlan(name="P1", notify_channel_ids=[channel.id]))
    plan_store.add_plan(TestPlan(name="P2", notify_channel_ids=["其他渠道"]))

    assert notify_store.find_channel_references(0) == ["P1"]
    affected = notify_store.delete_channel_with_refs(0)

    assert affected == ["P1"]
    assert notify_store.get_channels() == []
    p1, p2 = plan_store.get_plans()
    assert p1.notify_channel_ids == []
    assert p2.notify_channel_ids == ["其他渠道"]


def test_webhook_not_plaintext_on_disk(tmp_path):
    """webhook 密文落盘、接口读回明文（DPAPI 可用时）。"""
    if secret_store._win32crypt() is None:
        pytest.skip("pywin32 不可用")
    notify_store.add_channel(_channel())

    raw = (tmp_path / "notifications.json").read_text(encoding="utf-8")
    assert "hook.example" not in raw  # 明文不落盘
    assert notify_store.get_channels()[0].webhook_url == "https://hook.example/x"
