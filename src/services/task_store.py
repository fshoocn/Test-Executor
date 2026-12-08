"""任务数据持久化：任务存盘，供各页面共享使用。

所有页面都通过本模块读写任务数据（:func:`get_tasks` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。
"""

from __future__ import annotations

from pathlib import Path

from models import Task
from services.json_store import JsonListStore

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
STORE_FILE = DATA_DIR / "tasks.json"

_store = JsonListStore(STORE_FILE, Task.from_dict)


def get_tasks() -> list[Task]:
    """返回全部任务（副本），首次调用时从磁盘加载。"""
    return _store.list()


def add_task(task: Task) -> None:
    """追加一个任务并保存。"""
    _store.add(task)


def update_task(index: int, task: Task) -> None:
    """替换指定位置的任务并保存。"""
    _store.update(index, task)


def delete_task(index: int) -> None:
    """删除指定位置的任务并保存。"""
    _store.delete(index)
