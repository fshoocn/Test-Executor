"""任务数据持久化：任务存盘，供各页面共享使用。

所有页面都通过本模块读写任务数据（:func:`get_tasks` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。

任务名在存储层保证唯一（计划按名字引用任务，重名会互相覆盖）；
任务改名/删除时同步维护计划中的引用，避免计划悄悄失效。
"""

from __future__ import annotations

from pathlib import Path

from models import Task
from services import plan_store
from services.json_store import JsonListStore

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
STORE_FILE = DATA_DIR / "tasks.json"

_store = JsonListStore(STORE_FILE, Task.from_dict)


def get_tasks() -> list[Task]:
    """返回全部任务（副本），首次调用时从磁盘加载。"""
    return _store.list()


def _check_unique_name(name: str, exclude_index: int | None = None) -> None:
    """任务名查重（计划按名字引用任务），重名抛 :class:`ValueError`。"""
    for i, t in enumerate(_store.list()):
        if i != exclude_index and t.name == name:
            raise ValueError(f"任务名已存在：{name}（任务名必须唯一，计划按名字引用任务）")


def add_task(task: Task) -> None:
    """追加一个任务并保存；任务名重复时抛 :class:`ValueError`。"""
    _check_unique_name(task.name)
    _store.add(task)


def update_task(index: int, task: Task) -> None:
    """替换指定位置的任务并保存；任务名重复时抛 :class:`ValueError`。

    任务改名时同步更新引用它的计划（task_names/失败策略/参数覆盖）。
    """
    _check_unique_name(task.name, exclude_index=index)
    old_name = _store.get(index).name
    _store.update(index, task)
    if old_name != task.name:
        for i, plan in enumerate(plan_store.get_plans()):
            if plan.rename_task(old_name, task.name):
                plan_store.update_plan(i, plan)


def delete_task(index: int) -> None:
    """删除指定位置的任务并保存（不动计划引用，请用 :func:`delete_task_with_refs`）。"""
    _store.delete(index)


def find_task_references(index: int) -> list[str]:
    """返回引用指定任务的计划名列表（供删除前预览）。"""
    name = _store.get(index).name
    return [p.name for p in plan_store.get_plans() if name in p.task_names]


def delete_task_with_refs(index: int) -> list[str]:
    """删除任务并从引用它的计划中移除该任务（保留计划本身）。

    返回受影响的计划名列表；计划中的失败策略与参数覆盖同步清理。
    """
    name = _store.get(index).name
    affected: list[str] = []
    for i, plan in enumerate(plan_store.get_plans()):
        if plan.drop_task(name):
            plan_store.update_plan(i, plan)
            affected.append(plan.name)
    _store.delete(index)
    return affected
