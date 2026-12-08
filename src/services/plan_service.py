"""测试计划业务逻辑：环境变量按名字合并。

同一计划中相同名字的环境变量只保留一份值，计划内所有任务共享，
因此只需填写一次。
"""

from __future__ import annotations

from dataclasses import replace

from models import EnvParam, Task, TestPlan


def plan_tasks(plan: TestPlan, all_tasks: list[Task]) -> list[Task]:
    """返回计划包含的测试任务（按名字引用 task_store 中的任务）。"""
    wanted = set(plan.task_names)
    return [t for t in all_tasks if t.name in wanted]


def plan_params(plan: TestPlan, tasks: list[Task]) -> list[EnvParam]:
    """合并出计划所需的环境变量列表（仅来自任务，不支持手工新增）。

    - 各任务的参数作为默认值，按名字去重（先出现者优先）；
    - 同名只保留一份，计划内所有任务共享该值（只用填写一次）；
    - 类型（常量/变量）由任务定义，计划内已填写的值按名字覆盖默认值。
    """
    defaults: dict[str, EnvParam] = {}
    order: list[str] = []
    for task in tasks:
        for p in task.params:
            if p.name and p.name not in defaults:
                defaults[p.name] = replace(p)
                order.append(p.name)

    bindings = {p.name: p.value for p in plan.params if p.name}
    return [
        replace(defaults[name], value=bindings.get(name, defaults[name].value))
        for name in order
    ]
