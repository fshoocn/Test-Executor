"""任务数据持久化：任务存盘，供各页面共享使用。

所有页面都通过本模块读写任务数据（:func:`get_tasks` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。

任务名在存储层保证唯一；计划按稳定 id 引用任务，任务改名不影响引用，
删除任务时同步清理计划中的引用。
"""

from __future__ import annotations

from models import Task
from services.common import paths
from services.common.json_store import JsonListStore
from services.common.store_utils import ensure_unique_name
from services.plans import plan_store

DATA_DIR = paths.DATA_DIR
STORE_FILE = DATA_DIR / "tasks.json"

_store = JsonListStore(STORE_FILE, Task.from_dict)


def get_tasks() -> list[Task]:
    """返回全部任务（副本），首次调用时从磁盘加载。"""
    return _store.list()


def find_task_by_id(task_id: str) -> Task | None:
    """按稳定 id 查找任务。"""
    index = _store.find_index(lambda t: t.id == task_id)
    return _store.get(index) if index is not None else None


def _check_unique_name(name: str, exclude_index: int | None = None) -> None:
    ensure_unique_name(
        _store.list(),
        name,
        exclude_index,
        label="任务名",
        reason="计划按 id 引用任务",
    )


def add_task(task: Task) -> None:
    """追加一个任务并保存；任务名重复时抛 :class:`ValueError`。"""
    _check_unique_name(task.name)
    _store.add(task)


def update_task(index: int, task: Task) -> None:
    """替换指定位置的任务并保存；任务名重复时抛 :class:`ValueError`。"""
    _check_unique_name(task.name, exclude_index=index)
    _store.update(index, task)


def delete_task(index: int) -> None:
    """删除指定位置的任务并保存（不动计划引用，请用 :func:`delete_task_with_refs`）。"""
    _store.delete(index)


def find_task_references(index: int) -> list[str]:
    """返回引用指定任务的计划名列表（供删除前预览）。"""
    task_id = _store.get(index).id
    return [p.name for p in plan_store.get_plans() if task_id in p.task_ids]


def delete_task_with_refs(index: int) -> list[str]:
    """删除任务并从引用它的计划中移除该任务（保留计划本身）。

    返回受影响的计划名列表；计划中的失败策略与参数覆盖同步清理。
    """
    task_id = _store.get(index).id
    affected = plan_store.mutate_plans(lambda plan: plan.drop_task(task_id))
    _store.delete(index)
    return affected
