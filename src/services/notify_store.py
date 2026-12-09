"""通知渠道持久化：渠道配置存盘，供通知页与执行引擎共享。

数据落在 ``data/notifications.json``，修改自动保存，重启后恢复。
"""

from __future__ import annotations

from pathlib import Path

from models import NotificationChannel
from services.json_store import JsonListStore

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
STORE_FILE = DATA_DIR / "notifications.json"

_store = JsonListStore(STORE_FILE, NotificationChannel.from_dict)


def get_channels() -> list[NotificationChannel]:
    """返回全部通知渠道（副本），首次调用时从磁盘加载。"""
    return _store.list()


def add_channel(channel: NotificationChannel) -> None:
    """追加一个通知渠道并保存。"""
    _store.add(channel)


def update_channel(index: int, channel: NotificationChannel) -> None:
    """替换指定位置的通知渠道并保存。"""
    _store.update(index, channel)


def delete_channel(index: int) -> None:
    """删除指定位置的通知渠道并保存。"""
    _store.delete(index)
