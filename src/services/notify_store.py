"""通知渠道持久化：渠道配置存盘，供通知页与执行引擎共享。

数据落在 ``data/notifications.json``，修改自动保存，重启后恢复。
webhook 地址经 :mod:`services.secret_store` 加密后落盘（DPAPI），
对外接口始终是明文，旧版明文存档读取兼容、下次保存自动升级为密文。

渠道名在存储层保证唯一（计划按名字引用渠道）；渠道改名/删除时同步
维护计划中的引用，避免通知悄悄失效。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from models import NotificationChannel
from services import plan_store, secret_store
from services.json_store import JsonListStore

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
STORE_FILE = DATA_DIR / "notifications.json"

_store = JsonListStore(STORE_FILE, NotificationChannel.from_dict)


def _protected(channel: NotificationChannel) -> NotificationChannel:
    """存盘副本：webhook 地址加密（不修改调用方对象）。"""
    return replace(channel, webhook_url=secret_store.protect(channel.webhook_url))


def _revealed(channel: NotificationChannel) -> NotificationChannel:
    """对外副本：webhook 地址解密。"""
    return replace(channel, webhook_url=secret_store.unprotect(channel.webhook_url))


def get_channels() -> list[NotificationChannel]:
    """返回全部通知渠道（副本，webhook 为明文），首次调用时从磁盘加载。"""
    return [_revealed(c) for c in _store.list()]


def _check_unique_name(name: str, exclude_index: int | None = None) -> None:
    """渠道名查重（计划按名字引用渠道），重名抛 :class:`ValueError`。"""
    for i, c in enumerate(_store.list()):
        if i != exclude_index and c.name == name:
            raise ValueError(f"通知渠道名已存在：{name}（渠道名必须唯一，计划按名字引用渠道）")


def add_channel(channel: NotificationChannel) -> None:
    """追加一个通知渠道并保存（webhook 加密落盘）；渠道名重复时抛 :class:`ValueError`。"""
    _check_unique_name(channel.name)
    _store.add(_protected(channel))


def update_channel(index: int, channel: NotificationChannel) -> None:
    """替换指定位置的通知渠道并保存（webhook 加密落盘）。

    渠道改名时同步更新引用它的计划（notify_channels）。
    """
    _check_unique_name(channel.name, exclude_index=index)
    old_name = _store.get(index).name
    _store.update(index, _protected(channel))
    if old_name != channel.name:
        for i, plan in enumerate(plan_store.get_plans()):
            if plan.rename_notify_channel(old_name, channel.name):
                plan_store.update_plan(i, plan)


def delete_channel(index: int) -> None:
    """删除指定位置的通知渠道并保存（不动计划引用，请用 :func:`delete_channel_with_refs`）。"""
    _store.delete(index)


def find_channel_references(index: int) -> list[str]:
    """返回引用指定渠道的计划名列表（供删除前预览）。"""
    name = _store.get(index).name
    return [p.name for p in plan_store.get_plans() if name in p.notify_channels]


def delete_channel_with_refs(index: int) -> list[str]:
    """删除渠道并从引用它的计划中移除（保留计划本身）。

    返回受影响的计划名列表。
    """
    name = _store.get(index).name
    affected: list[str] = []
    for i, plan in enumerate(plan_store.get_plans()):
        if plan.drop_notify_channel(name):
            plan_store.update_plan(i, plan)
            affected.append(plan.name)
    _store.delete(index)
    return affected
