"""通知渠道持久化：渠道配置存盘，供通知页与执行引擎共享。

数据落在 ``data/notifications.json``，修改自动保存，重启后恢复。
webhook 地址经 :mod:`services.secret_store` 加密后落盘（DPAPI），
对外接口始终是明文，旧版明文存档读取兼容、下次保存自动升级为密文。

渠道名在存储层保证唯一；计划按稳定 id 引用渠道，删除渠道时同步清理引用。
"""

from __future__ import annotations

from dataclasses import replace

from models import NotificationChannel
from services.common import paths, secret_store
from services.common.json_store import JsonListStore
from services.common.store_utils import ensure_unique_name
from services.plans import plan_store

DATA_DIR = paths.DATA_DIR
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


def find_channel_by_id(channel_id: str) -> NotificationChannel | None:
    """按稳定 id 查找通知渠道（webhook 为明文）。"""
    index = _store.find_index(lambda c: c.id == channel_id)
    return _revealed(_store.get(index)) if index is not None else None


def _check_unique_name(name: str, exclude_index: int | None = None) -> None:
    ensure_unique_name(
        _store.list(),
        name,
        exclude_index,
        label="通知渠道名",
        reason="计划按 id 引用渠道",
    )


def add_channel(channel: NotificationChannel) -> None:
    """追加一个通知渠道并保存（webhook 加密落盘）；渠道名重复时抛 :class:`ValueError`。"""
    _check_unique_name(channel.name)
    _store.add(_protected(channel))


def update_channel(index: int, channel: NotificationChannel) -> list[str]:
    """替换指定位置的通知渠道并保存（webhook 加密落盘）。

    渠道被停用时，同步从所有引用它的计划中移除该渠道配置（计划保留），
    返回受影响的计划名列表；启用/普通编辑返回空列表。
    """
    _check_unique_name(channel.name, exclude_index=index)
    _store.update(index, _protected(channel))
    if channel.enabled:
        return []
    return plan_store.mutate_plans(lambda plan: plan.drop_notify_channel(channel.id))


def delete_channel(index: int) -> list[str]:
    """删除指定位置的通知渠道并同步清理所有计划中的引用，返回受影响计划名。"""
    channel_id = _store.get(index).id
    affected = plan_store.mutate_plans(lambda plan: plan.drop_notify_channel(channel_id))
    _store.delete(index)
    return affected


def find_channel_references(index: int) -> list[str]:
    """返回引用指定渠道的计划名列表（供删除前预览）。"""
    channel_id = _store.get(index).id
    return [p.name for p in plan_store.get_plans() if channel_id in p.notify_channel_ids]


def delete_channel_with_refs(index: int) -> list[str]:
    """删除渠道并从引用它的计划中移除（保留计划本身）。

    返回受影响的计划名列表。
    """
    return delete_channel(index)
