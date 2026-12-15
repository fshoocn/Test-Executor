"""测试计划业务逻辑：执行参数按来源+名字合并。

批量值参数（``plan.params``）是用户选择的共享参数：同名只填一次，计划内
所有任务共享该值；列表成员可增删——移出批量值的参数视为各任务已单独
设置（单任务参数区默认填入各自默认值）。各任务默认值一致的参数默认加入
批量值；默认值不一致的不自动加入，由各任务单独设置或使用默认值。

取值优先级：单任务覆盖 > 计划批量值（留空沿用默认值） > 任务默认值。
任务按稳定 id 引用，改名不影响计划。
"""

from __future__ import annotations

from dataclasses import replace

from models import ParamKind, ParamSource, Task, TaskParam, TestPlan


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


def is_shared_default(tasks: list[Task], key: tuple[str, str]) -> bool:
    """参数是否默认共享：各任务默认值一致（或均未设置）→ 默认加入批量值。"""
    return len(default_value_groups(tasks, key)) <= 1


def shared_default(tasks: list[Task], key: tuple[str, str]) -> str:
    """各任务该参数的共同默认值（不一致或无值时为 ``""``）。"""
    groups = default_value_groups(tasks, key)
    return next(iter(groups)) if len(groups) == 1 else ""


def default_summary(tasks: list[Task], key: tuple[str, str]) -> str:
    """某参数的任务默认值摘要：一致 → “任务默认值：X”；不一致 → 逐任务列出。"""
    groups = default_value_groups(tasks, key)
    if not groups:
        return "任务默认值：-"
    if len(groups) == 1:
        return f"任务默认值：{next(iter(groups))}"
    parts = [f"{name}={value}" for value, names in groups.items() for name in names]
    return "各任务默认值不一致：" + "、".join(parts)


def _initial_batch_value(default: TaskParam, shared: str = "") -> str:
    """新加入批量值时该行的初始值。

    - 各任务值一致时直接预填该值（含开关：共同 true → 勾选，共同 false → 不勾选），
      打开计划就能看到当前共享的值；
    - 开关在批量值中始终是显式两态（勾选/不勾选）：各任务无共同值（如默认
      不一致或均未设置）时按不勾选处理，避免显示与执行取值不一致；
    - 其余情况留空，表示沿用各任务默认值。
    """
    is_flag = default.source == ParamSource.OPTION and default.kind == ParamKind.FLAG
    if is_flag:
        return "true" if shared.strip().lower() == "true" else "false"
    return shared


def batch_params(plan: TestPlan, tasks: list[Task]) -> list[TaskParam]:
    """计划的批量值参数列表（用户选择的共享参数，含未填写值的行）。

    - 列表成员即“批量值参数”：同名只填一次，计划内共享；
    - 清理孤儿行（参数已不在所选任务中）；
    - 各任务默认值一致（或均未设置）的参数自动加入批量值（默认共享），
      并以其共同默认值预填，打开计划即可看到当前共享的值；
      默认值不一致的参数不自动加入，由各任务单独设置（单任务参数区默认
      填入各自默认值）；
    - 已移出批量值的参数以单任务覆盖记录（默认填入各任务默认值），
      不会被自动重新加入；
    - 开关在批量值中始终为显式两态（移出批量值即回到任务默认值）。
    """
    defaults = task_defaults(tasks)
    demoted = {pid for values in plan.overrides.values() for pid in values}
    stored = {p.key: p.value for p in plan.params if p.name}
    rows = []
    for key, default in defaults.items():
        value = stored[key] if key in stored else ""
        if not value:
            value = _initial_batch_value(default, shared_default(tasks, key))
        if key in stored or (
            param_id(default) not in demoted and is_shared_default(tasks, key)
        ):
            rows.append(replace(default, value=value))  # 形式跟随任务，值来自计划
    return rows


def param_id(p: TaskParam) -> str:
    """参数标识（"来源:名字"）：批量值成员判断与单任务覆盖共用。"""
    return f"{p.source.value}:{p.name}"


def remove_batch_param(
    params: list[TaskParam],
    overrides: dict[str, dict[str, str]],
    key: tuple[str, str],
    tasks: list[Task],
) -> tuple[list[TaskParam], dict[str, dict[str, str]]]:
    """把参数移出批量值：视为各任务已单独设置，默认填入各自的默认值。"""
    new_params = [p for p in params if p.key != key]
    new_overrides = {tid: dict(vals) for tid, vals in overrides.items()}
    for task in tasks:
        for p in task.params:
            if p.name and p.key == key:
                new_overrides.setdefault(task.id, {})[param_id(p)] = p.value
    return new_params, new_overrides


def add_batch_param(
    params: list[TaskParam],
    overrides: dict[str, dict[str, str]],
    key: tuple[str, str],
    tasks: list[Task],
) -> tuple[list[TaskParam], dict[str, dict[str, str]]]:
    """把参数加入批量值：清除各任务的单独设置，统一沿用批量值。"""
    template = task_defaults(tasks).get(key)
    if template is None or any(p.key == key for p in params):
        return params, overrides
    new_overrides = {
        tid: {pid: v for pid, v in vals.items() if pid != param_id(template)}
        for tid, vals in overrides.items()
    }
    return [*params, replace(template, value=_initial_batch_value(template, shared_default(tasks, key)))], new_overrides


def task_run_params(plan: TestPlan, task: Task) -> list[TaskParam]:
    """单个任务实际执行的参数，按优先级取值：

    单任务覆盖 > 计划批量值（留空沿用默认值） > 任务默认值。
    不在批量值中的参数由各任务单独设置（单任务参数区，默认即任务默认值）。
    """
    batch = {p.key: p.value for p in plan.params if p.name}
    overrides = plan.overrides.get(task.id, {})
    result = []
    for key, default in task_defaults([task]).items():
        override = overrides.get(param_id(default), "")
        if override != "":
            value = override
        elif key in batch:
            value = batch[key] or default.value
        else:
            value = default.value
        result.append(replace(default, value=value))
    return result
