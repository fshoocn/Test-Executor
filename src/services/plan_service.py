"""测试计划业务逻辑：执行参数按来源+名字合并。

同一计划中相同参数（同来源同名字）只保留一份，计划内所有任务共享，
因此只需填写一次：

- 各任务默认值一致时默认共享（批量值预填该默认值，改一处即全体生效）；
- 某任务默认值与其它任务不同时，该任务沿用自身默认值（批量值不会直接
  覆盖差异任务的参数），其默认值留空后才沿用批量值；单任务覆盖始终最高。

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


def default_value_groups(tasks: list[Task], key: tuple[str, str]) -> dict[str, list[str]]:
    """某参数在各任务的非空默认值分组：值 → 任务名列表（按任务顺序）。"""
    groups: dict[str, list[str]] = {}
    for task in tasks:
        for p in task.params:
            if p.name and p.key == key and p.value != "":
                groups.setdefault(p.value, []).append(task.name)
    return groups


def common_default(tasks: list[Task], key: tuple[str, str]) -> str | None:
    """所有任务默认值一致时返回该值（默认共享），否则 None。"""
    groups = default_value_groups(tasks, key)
    return next(iter(groups)) if len(groups) == 1 else None


def own_default_wins(tasks: list[Task], key: tuple[str, str], value: str) -> bool:
    """默认值不一致时，计划内唯一的差异默认值优先于批量值（不被直接覆盖）。

    任务默认值留空后不再优先：留空表示沿用批量值。
    """
    if not value:
        return False
    groups = default_value_groups(tasks, key)
    return len(groups) > 1 and len(groups.get(value, [])) == 1


def default_summary(tasks: list[Task], key: tuple[str, str]) -> str:
    """某参数的任务默认值摘要：一致 → “任务默认值：X”；不一致 → 逐任务列出。"""
    groups = default_value_groups(tasks, key)
    if not groups:
        return "任务默认值：-"
    if len(groups) == 1:
        return f"任务默认值：{next(iter(groups))}"
    parts = [f"{name}={value}" for value, names in groups.items() for name in names]
    return "各任务默认值不一致：" + "、".join(parts)


def plan_params(plan: TestPlan, tasks: list[Task]) -> list[TaskParam]:
    """合并出计划所需的参数列表（仅来自任务，不支持手工新增）。

    - 各任务的参数作为默认值，按来源+名字去重（先出现者优先）；
    - 各任务默认值一致时默认共享：批量值预填该默认值；
    - 默认值不一致时批量值留空（差异任务沿用自身默认值，任务默认值留空
      时才沿用批量值），避免批量值直接覆盖差异任务的参数；
    - 计划内已填写的值作为批量值。
    """
    defaults = task_defaults(tasks)
    bindings = {p.key: p.value for p in plan.params if p.name and p.value != ""}
    rows = []
    for key, default in defaults.items():
        value = bindings[key] if key in bindings else (common_default(tasks, key) or "")
        rows.append(replace(default, value=value))
    return rows


def param_id(p: TaskParam) -> str:
    """单任务覆盖使用的参数标识（"来源:名字"）。"""
    return f"{p.source.value}:{p.name}"


def task_run_params(
    plan: TestPlan, task: Task, plan_task_list: list[Task]
) -> list[TaskParam]:
    """单个任务实际执行的参数，按优先级取值：

    单任务覆盖 > 任务自身默认值（默认值不一致时的差异任务） > 计划批量值 > 任务默认值。
    任务默认值留空时沿用批量值。
    """
    shared = {p.key: p.value for p in plan.params if p.name and p.value != ""}
    overrides = plan.overrides.get(task.id, {})
    result = []
    for key, default in task_defaults([task]).items():
        override = overrides.get(param_id(default), "")
        if override != "":
            value = override
        elif own_default_wins(plan_task_list, key, default.value):
            value = default.value
        else:
            value = shared.get(key, default.value)
        result.append(replace(default, value=value))
    return result
