"""测试计划业务逻辑：执行参数按来源+名字合并。

批量值参数（``plan.params``）是用户选择的共享参数：同名只填一次，计划内
所有任务共享该值；列表成员可增删——移出批量值的参数视为各任务已单独
设置（单任务参数区默认填入各自默认值）。各任务默认值一致的参数默认加入
批量值；默认值不一致的不自动加入，由各任务单独设置或使用默认值。

取值优先级：本次执行覆盖 > 计划批量值（留空沿用默认值） > 任务默认值。
任务按稳定 id 引用，改名不影响计划；同一任务可多次加入计划，每次执行使用
独立的执行实例 id（``plan.task_entry_ids``）关联失败处理、判定用例与参数覆盖。
"""

from __future__ import annotations

from dataclasses import replace

from models import ParamKind, ParamSource, Task, TaskParam, TestPlan
from models.ids import new_id


def plan_entries(
    plan: TestPlan, all_tasks: list[Task]
) -> list[tuple[str, Task | None]]:
    """按执行顺序返回（执行实例 id, 任务）；任务缺失时任务为 None。"""
    plan.sync_task_entry_ids()
    by_id = {task.id: task for task in all_tasks}
    return [
        (entry_id, by_id.get(task_id))
        for task_id, entry_id in zip(plan.task_ids, plan.task_entry_ids, strict=True)
    ]


def plan_tasks(plan: TestPlan, all_tasks: list[Task]) -> list[Task]:
    """按计划中的执行顺序返回任务（同一任务多次添加时重复出现）。"""
    return [task for _, task in plan_entries(plan, all_tasks) if task is not None]


def task_occurrence_info(task_ids: list[str]) -> list[tuple[int, int]]:
    """按执行顺序返回每项的（同任务第几次, 同任务总次数），均从 1 开始。"""
    totals: dict[str, int] = {}
    for task_id in task_ids:
        totals[task_id] = totals.get(task_id, 0) + 1
    seen: dict[str, int] = {}
    result: list[tuple[int, int]] = []
    for task_id in task_ids:
        seen[task_id] = seen.get(task_id, 0) + 1
        result.append((seen[task_id], totals[task_id]))
    return result


def entry_display_name(name: str, occurrence: tuple[int, int]) -> str:
    """同一任务多次执行时在名称后标注第几次执行，便于区分各次执行。"""
    index, total = occurrence
    if total <= 1:
        return name
    return f"{name}（第 {index} 次执行）"


def add_task_entry(plan: TestPlan, task_id: str) -> tuple[TestPlan, str]:
    """追加一次任务执行（同一任务可多次添加），返回（新计划, 本次执行实例 id）。"""
    plan.sync_task_entry_ids()
    entry_id = new_id()
    while entry_id in plan.task_entry_ids:
        entry_id = new_id()
    return (
        replace(
            plan,
            task_ids=[*plan.task_ids, task_id],
            task_entry_ids=[*plan.task_entry_ids, entry_id],
        ),
        entry_id,
    )


def remove_task_entry(plan: TestPlan, entry_id: str) -> TestPlan:
    """移除某一次任务执行及其单独设置，返回新计划（实例不存在时原样返回）。"""
    plan.sync_task_entry_ids()
    if entry_id not in plan.task_entry_ids:
        return plan
    task_ids = list(plan.task_ids)
    entry_ids = list(plan.task_entry_ids)
    index = entry_ids.index(entry_id)
    task_ids.pop(index)
    entry_ids.pop(index)
    overrides = dict(plan.overrides)
    overrides.pop(entry_id, None)
    task_failure = dict(plan.task_failure)
    task_failure.pop(entry_id, None)
    task_case_gate = dict(plan.task_case_gate)
    task_case_gate.pop(entry_id, None)
    result = replace(
        plan,
        task_ids=task_ids,
        task_entry_ids=entry_ids,
        task_failure=task_failure,
        task_case_gate=task_case_gate,
        overrides=overrides,
    )
    result.task_failure = result.normalized_task_failure()
    result.task_case_gate = result.normalized_task_case_gate()
    return result


def reorder_task_entries(plan: TestPlan, entry_ids: list[str]) -> TestPlan:
    """按给定的执行实例 id 顺序重排任务（实例集合不一致时原样返回）。"""
    plan.sync_task_entry_ids()
    if (
        len(entry_ids) != len(plan.task_entry_ids)
        or set(entry_ids) != set(plan.task_entry_ids)
    ):
        return plan
    if list(entry_ids) == plan.task_entry_ids:
        return plan
    task_by_entry = dict(zip(plan.task_entry_ids, plan.task_ids, strict=True))
    return replace(
        plan,
        task_ids=[task_by_entry[entry_id] for entry_id in entry_ids],
        task_entry_ids=list(entry_ids),
    )


def move_task_by_offset(task_ids: list[str], task_id: str, offset: int) -> list[str]:
    """把执行项上移或下移一个位置，越界时保持原顺序（传入执行实例 id 列表）。"""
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
    """拖拽排序：把 source 放到 target 当前位置（用于卡片间拖放，传入执行实例 id）。"""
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
    """某参数在各任务的默认值分组：值 → 任务名列表（按任务顺序）。

    同一任务多次加入计划时只统计一次。空值也计入分组：``""`` 与 ``"x"``
    属于不同取值，不视为“一致”。
    """
    groups: dict[str, list[str]] = {}
    seen_tasks: set[str] = set()
    for task in tasks:
        if task.id in seen_tasks:
            continue
        seen_tasks.add(task.id)
        for p in task.params:
            if p.name and p.key == key:
                groups.setdefault(p.value, []).append(task.name)
    return groups


def is_shared_default(tasks: list[Task], key: tuple[str, str]) -> bool:
    """参数是否默认共享：各任务默认值一致（含均为空）→ 默认加入批量值。"""
    return len(default_value_groups(tasks, key)) <= 1


def shared_default(tasks: list[Task], key: tuple[str, str]) -> str:
    """各任务该参数的共同默认值（不一致或无值时返回 ``""``）。"""
    groups = default_value_groups(tasks, key)
    return next(iter(groups)) if len(groups) == 1 else ""


def default_summary(tasks: list[Task], key: tuple[str, str]) -> str:
    """某参数的任务默认值摘要：一致 → “任务默认值：X”；不一致 → 逐任务列出。"""
    groups = default_value_groups(tasks, key)
    if not groups:
        return "任务默认值：-"
    if len(groups) == 1:
        return f"任务默认值：{next(iter(groups)) or '-'}"
    parts = [f"{name}={value or '空'}" for value, names in groups.items() for name in names]
    return "各任务默认值不一致：" + "、".join(parts)


def _is_flag(p: TaskParam) -> bool:
    return p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG


def _initial_batch_value(default: TaskParam, shared: str = "") -> str:
    """新加入批量值时该行的初始值。

    - 各任务值一致时直接预填该值（含开关：共同 true → 勾选，共同 false → 不勾选），
      打开计划就能看到当前共享的值；
    - 开关在批量值中始终是显式两态（勾选/不勾选）：各任务无共同值（如默认
      不一致或均未设置）时按不勾选处理，避免显示与执行取值不一致；
    - 其余情况留空，表示沿用各任务默认值。
    """
    if _is_flag(default):
        return "true" if shared.strip().lower() == "true" else "false"
    return shared


def _removed_param_ids(plan: TestPlan) -> set[str]:
    """已移出批量值的参数：显式记录 + 兼容旧存档（被单次执行覆盖过的参数）。"""
    valid_entries = set(plan.task_entry_ids)
    overridden = {
        pid
        for entry_id, values in plan.overrides.items()
        if entry_id in valid_entries
        for pid in values
    }
    return set(plan.removed_param_ids) | overridden


def batch_params(
    plan: TestPlan, tasks: list[Task], previous_tasks: list[Task] | None = None
) -> list[TaskParam]:
    """计划的批量值参数列表（用户选择的共享参数，含未填写值的行）。

    - 列表成员即“批量值参数”：同名只填一次，计划内共享；
    - 清理孤儿行（参数已不在所选任务中）；
    - 已保存的批量值行保留其值（用户清空即保持留空，表示沿用任务默认值，
      不会被重新预填）；开关始终为显式两态；
    - 各任务默认值一致（含均为空）的参数自动加入批量值并预填共同默认值；
      默认值不一致的不自动加入，由各任务单独设置（单任务参数区默认填入
      各自默认值）；
    - 已移出批量值的参数（``removed_param_ids``）不会被自动重新加入；
    - 传入 ``previous_tasks``（勾选任务变化前的任务集合）时，原先自动共享
      （值即当时的共同默认值）的参数若因任务变化而默认值不一致，会自动
      退出批量值，改为各任务单独设置；用户显式填写过的值始终保留。
    """
    plan.sync_task_entry_ids()
    defaults = task_defaults(tasks)
    removed = _removed_param_ids(plan)
    stored = {p.key: p.value for p in plan.params if p.name}
    rows = []
    for key, default in defaults.items():
        if key in stored:
            value = stored[key]
            if _auto_demoted(previous_tasks, tasks, key, value):
                continue
            if value == "" and _is_flag(default):
                value = _initial_batch_value(default, shared_default(tasks, key))
            rows.append(replace(default, value=value))  # 形式跟随任务，值来自计划
        elif param_id(default) not in removed and is_shared_default(tasks, key):
            rows.append(
                replace(
                    default,
                    value=_initial_batch_value(default, shared_default(tasks, key)),
                )
            )
    return rows


def _auto_demoted(
    previous_tasks: list[Task] | None,
    tasks: list[Task],
    key: tuple[str, str],
    value: str,
) -> bool:
    """原先自动共享的参数是否应随任务变化退出批量值。

    条件是：变化前各任务默认值一致、变化后不一致，且该行的值就是变化前
    预填的共同默认值（即用户没有显式改过）——此时应改为各任务单独设置，
    避免静默用旧值覆盖新加入任务的默认值。
    """
    if not previous_tasks:
        return False
    if not is_shared_default(previous_tasks, key):
        return False
    return not is_shared_default(tasks, key) and value == shared_default(
        previous_tasks, key
    )


def param_id(p: TaskParam) -> str:
    """参数标识（"来源:名字"）：批量值成员判断与单任务覆盖共用。"""
    return f"{p.source.value}:{p.name}"


def remove_batch_param(plan: TestPlan, key: tuple[str, str]) -> TestPlan:
    """把参数移出批量值：由各任务单独设置（默认即任务默认值），不再自动加回。

    各任务已有的单独覆盖保持不变，不会被重置为默认值。
    """
    params = [p for p in plan.params if p.key != key]
    pid = f"{key[0]}:{key[1]}"
    removed = list(dict.fromkeys([*plan.removed_param_ids, pid]))
    return replace(plan, params=params, removed_param_ids=removed)


def add_batch_param(plan: TestPlan, key: tuple[str, str], tasks: list[Task]) -> TestPlan:
    """把参数加入批量值：清除各任务的单独设置，统一沿用批量值。"""
    template = task_defaults(tasks).get(key)
    if template is None or any(p.key == key for p in plan.params):
        return plan
    pid = param_id(template)
    overrides = {
        tid: {k: v for k, v in vals.items() if k != pid}
        for tid, vals in plan.overrides.items()
    }
    params = [
        *plan.params,
        replace(template, value=_initial_batch_value(template, shared_default(tasks, key))),
    ]
    removed = [r for r in plan.removed_param_ids if r != pid]
    return replace(plan, params=params, overrides=overrides, removed_param_ids=removed)


def _first_entry_id(plan: TestPlan, task_id: str) -> str:
    """任务在计划中第一次执行的实例 id；不存在时回退任务 id。"""
    plan.sync_task_entry_ids()
    for tid, entry_id in zip(plan.task_ids, plan.task_entry_ids, strict=True):
        if tid == task_id:
            return entry_id
    return task_id


def task_run_params(
    plan: TestPlan, task: Task, entry_id: str | None = None
) -> list[TaskParam]:
    """某次任务执行实际使用的参数，按优先级取值：

    本次执行覆盖 > 计划批量值（留空沿用默认值） > 任务默认值。
    不在批量值中的参数由各任务单独设置（单次执行参数区，默认即任务默认值）。
    不指定 ``entry_id`` 时使用该任务在计划中的第一次执行。
    """
    entry_key = entry_id if entry_id is not None else _first_entry_id(plan, task.id)
    batch = {p.key: p.value for p in plan.params if p.name}
    overrides = plan.overrides.get(entry_key, {})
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
