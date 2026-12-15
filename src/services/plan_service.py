"""测试计划业务逻辑：执行参数按来源+名字合并。

同一计划中相同参数（同来源同名字）只保留一份值，计划内所有任务共享，
因此只需填写一次；计划中填写的值覆盖任务中的默认值。
任务按稳定 id 引用，改名不影响计划。
"""

from __future__ import annotations

from dataclasses import replace

from models import Task, TaskParam, TestPlan


def plan_tasks(plan: TestPlan, all_tasks: list[Task]) -> list[Task]:
    """按计划中的执行顺序返回任务，不按任务列表的存储顺序。"""
    by_id = {task.id: task for task in all_tasks}
    return [by_id[tid] for tid in plan.task_ids if tid in by_id]


def move_task_by_offset(task_ids: list[str], task_id: str, offset: int) -> list[str]:
    """把任务在计划中上移或下移一个位置，越界时保持原顺序。"""
    ids = list(task_ids)
    try:
        index = ids.index(task_id)
    except ValueError:
        return ids
    target = index + offset
    if target < 0 or target >= len(ids):
        return ids
    ids.pop(index)
    ids.insert(target, task_id)
    return ids


def move_task_to_target(task_ids: list[str], source: str, target: str) -> list[str]:
    """拖拽排序：把 source 放到 target 当前位置（用于卡片间拖放）。"""
    ids = list(task_ids)
    if source not in ids or target not in ids or source == target:
        return ids
    ids.remove(source)
    target_index = ids.index(target)
    ids.insert(target_index, source)
    return ids


def task_defaults(tasks: list[Task]) -> dict[tuple[str, str], TaskParam]:
    """各任务参数的默认值，按 key 去重（先出现者优先）。"""
    defaults: dict[tuple[str, str], TaskParam] = {}
    for task in tasks:
        for p in task.params:
            if p.name and p.key not in defaults:
                defaults[p.key] = replace(p)
    return defaults


def plan_params(plan: TestPlan, tasks: list[Task]) -> list[TaskParam]:
    """合并出计划所需的参数列表（仅来自任务，不支持手工新增）。

    - 各任务的参数作为默认值，按来源+名字去重（先出现者优先）；
    - 同名参数只保留一份，计划内所有任务共享该值（只用填写一次）；
    - 计划内已填写的值覆盖任务中的默认值。
    """
    defaults = task_defaults(tasks)
    bindings = {p.key: p.value for p in plan.params if p.name}
    return [
        replace(default, value=bindings.get(key, default.value))
        for key, default in defaults.items()
    ]


def param_id(p: TaskParam) -> str:
    """单任务覆盖使用的参数标识（"来源:名字"）。"""
    return f"{p.source.value}:{p.name}"


def task_run_params(plan: TestPlan, task: Task) -> list[TaskParam]:
    """单个任务实际执行的参数，按优先级取值：单任务覆盖 > 计划批量值 > 任务默认值。"""
    shared = {p.key: p.value for p in plan.params if p.name}
    overrides = plan.overrides.get(task.id, {})
    result = []
    for key, default in task_defaults([task]).items():
        value = shared.get(key, default.value)
        override = overrides.get(f"{key[0]}:{key[1]}", "")
        if override != "":
            value = override
        result.append(replace(default, value=value))
    return result
