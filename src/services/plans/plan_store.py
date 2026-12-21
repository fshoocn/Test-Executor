"""测试计划数据持久化：计划存盘，供各页面共享使用。

所有页面都通过本模块读写测试计划（:func:`get_plans` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。
"""

from __future__ import annotations

from collections.abc import Callable

from models import TestPlan
from services.common import paths
from services.common.json_store import JsonListStore

DATA_DIR = paths.DATA_DIR
STORE_FILE = DATA_DIR / "plans.json"

_store = JsonListStore(STORE_FILE, TestPlan.from_dict)


def get_plans() -> list[TestPlan]:
    """返回全部测试计划（副本），首次调用时从磁盘加载。"""
    return _store.list()


def find_plan_by_id(plan_id: str) -> TestPlan | None:
    """按稳定 id 查找计划。"""
    index = _store.find_index(lambda p: p.id == plan_id)
    return _store.get(index) if index is not None else None


def add_plan(plan: TestPlan) -> None:
    """追加一个测试计划并保存。"""
    _store.add(plan)


def update_plan(index: int, plan: TestPlan) -> None:
    """替换指定位置的测试计划并保存。"""
    _store.update(index, plan)


def delete_plan(index: int) -> None:
    """删除指定位置的测试计划并保存。"""
    _store.delete(index)


def mutate_plans(mutator: Callable[[TestPlan], bool]) -> list[str]:
    """对每个计划应用 ``mutator``，返回 True 的保存并返回其名称列表。"""
    affected: list[str] = []
    for index, plan in enumerate(_store.list()):
        if mutator(plan):
            _store.update(index, plan)
            affected.append(plan.name)
    return affected
