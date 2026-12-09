"""测试计划业务逻辑：执行参数按来源+名字合并。

同一计划中相同参数（同来源同名字）只保留一份值，计划内所有任务共享，
因此只需填写一次；计划中填写的值覆盖任务中的默认值。
"""

from __future__ import annotations

from dataclasses import replace

from models import Task, TaskParam, TestPlan


def plan_tasks(plan: TestPlan, all_tasks: list[Task]) -> list[Task]:
    """返回计划包含的测试任务（按名字引用 task_store 中的任务）。"""
    wanted = set(plan.task_names)
    return [t for t in all_tasks if t.name in wanted]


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
    overrides = plan.overrides.get(task.name, {})
    result = []
    for key, default in task_defaults([task]).items():
        value = shared.get(key, default.value)
        override = overrides.get(f"{key[0]}:{key[1]}", "")
        if override != "":
            value = override
        result.append(replace(default, value=value))
    return result
