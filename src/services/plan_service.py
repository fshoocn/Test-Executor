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
    """某参数在各任务的默认值分组：值 → 任务名列表（按任务顺序）。

    空值也计入分组：``""`` 与 ``"x"`` 属于不同取值，不视为“一致”。
    """
    groups: dict[str, list[str]] = {}
    for task in tasks:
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
    """已移出批量值的参数：显式记录 + 兼容旧存档（被单任务覆盖过的参数）。"""
    overridden = {pid for values in plan.overrides.values() for pid in values}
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
