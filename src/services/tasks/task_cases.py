"""任务用例集合解析与计划有效性校验。

区分两种任务模式：

- ``CaseMode.ALL``：执行脚本当前全部用例，动态跟随脚本更新；
- ``CaseMode.SELECTED``：仅执行 ``Task.case_keys`` 中勾选的用例。
"""

from __future__ import annotations

from models import CaseMode, FailureAction, Script, Task, TestPlan
from services.plans import plan_service
from services.scripts.case_filter import iter_cases


def script_case_keys(script: Script | None) -> list[str]:
    """脚本用例树摊平后的全部叶子用例 key（与任务页筛选用例的 key 格式一致）。"""
    if script is None:
        return []
    return [item.key for item in iter_cases(script.cases)]


def task_case_keys(
    task: Task,
    script: Script | None = None,
    *,
    script_keys: list[str] | None = None,
) -> list[str]:
    """任务声明的用例 key：全部模式取脚本全部用例，筛选模式取勾选列表。"""
    if task.case_mode == CaseMode.ALL:
        if script_keys is not None:
            return list(script_keys)
        return script_case_keys(script)
    return list(task.case_keys)


def task_effective_case_keys(
    task: Task,
    script: Script | None = None,
    *,
    script_keys: list[str] | None = None,
) -> list[str]:
    """任务在当前脚本中有效的用例 key（筛选模式与脚本当前用例求交）。"""
    if task.case_mode == CaseMode.ALL:
        if script_keys is not None:
            return list(script_keys)
        return script_case_keys(script)
    if script is None and script_keys is None:
        return list(task.case_keys)
    current = set(script_keys if script_keys is not None else script_case_keys(script))
    return [key for key in task.case_keys if key in current]


def task_invalid_reason(
    task: Task,
    script: Script | None = None,
    *,
    script_keys: list[str] | None = None,
) -> str | None:
    """任务不能加入/执行计划的原因；有效时返回 None。

    ``script``/``script_keys`` 均未提供时不校验脚本相关项（例如仅校验选
    选用例是否为空），由调用方按是否掌握脚本信息决定是否补充检查。
    """
    if task.case_mode == CaseMode.ALL:
        if script is None and script_keys is None:
            return None
        keys = script_keys if script_keys is not None else script_case_keys(script)
        if not keys:
            return "关联脚本当前没有用例"
        return None
    if not task.case_keys:
        return "未选择任何用例"
    if script is None and script_keys is None:
        return None
    keys_set = set(script_keys if script_keys is not None else script_case_keys(script))
    if not any(key in keys_set for key in task.case_keys):
        return "所选用例在当前脚本中均不存在"
    return None


def task_has_cases(
    task: Task,
    script: Script | None = None,
    *,
    script_keys: list[str] | None = None,
) -> bool:
    return task_invalid_reason(task, script, script_keys=script_keys) is None


def _keys_cache(script: Script | None, cache: dict[str, list[str]]) -> list[str] | None:
    if script is None:
        return None
    if script.id not in cache:
        cache[script.id] = script_case_keys(script)
    return cache[script.id]


def plan_task_invalid_issues(
    plan: TestPlan,
    all_tasks: list[Task],
    all_scripts: list[Script] | None = None,
) -> list[str]:
    """计划中现有任务的无效原因列表（不含缺失任务与判定用例配置）。"""
    tasks_by_id = {task.id: task for task in all_tasks}
    scripts_by_id = (
        {script.id: script for script in all_scripts}
        if all_scripts is not None
        else None
    )
    keys_cache: dict[str, list[str]] = {}
    issues: list[str] = []
    seen: set[str] = set()
    for task_id in plan.task_ids:
        if task_id in seen:
            continue
        seen.add(task_id)
        task = tasks_by_id.get(task_id)
        if task is None:
            continue
        if (
            scripts_by_id is not None
            and task.script_id
            and task.script_id not in scripts_by_id
        ):
            reason: str | None = "关联脚本不存在"
        else:
            script = (
                scripts_by_id.get(task.script_id)
                if scripts_by_id is not None and task.script_id
                else None
            )
            script_keys = _keys_cache(script, keys_cache)
            reason = task_invalid_reason(task, script, script_keys=script_keys)
        if reason:
            issues.append(f"任务「{task.name}」{reason}")
    return issues


def plan_run_invalid_issues(
    plan: TestPlan,
    all_tasks: list[Task],
    all_scripts: list[Script] | None = None,
) -> list[str]:
    """计划执行前的完整无效原因（任务用例 + 指定用例判定配置）。"""
    plan.sync_task_entry_ids()
    issues = plan_task_invalid_issues(plan, all_tasks, all_scripts)
    tasks_by_id = {task.id: task for task in all_tasks}
    scripts_by_id = (
        {script.id: script for script in all_scripts}
        if all_scripts is not None
        else None
    )
    keys_cache: dict[str, list[str]] = {}
    occurrences = plan_service.task_occurrence_info(plan.task_ids)
    for entry_id, task_id, occurrence in zip(
        plan.task_entry_ids, plan.task_ids, occurrences, strict=True
    ):
        if plan.failure_action(entry_id) != FailureAction.CASES:
            continue
        task = tasks_by_id.get(task_id)
        if task is None:
            continue  # 缺失任务由现有流程单独提示
        label = plan_service.entry_display_name(task.name, occurrence)
        gate = plan.task_case_gate.get(entry_id)
        if gate is None or not gate.case_keys:
            issues.append(
                f"任务「{label}」的失败处理为“按指定用例判定”，但未选择判定用例"
            )
            continue
        if scripts_by_id is None:
            continue
        if task.script_id and task.script_id not in scripts_by_id:
            continue  # 任务无效已在上方报告
        script = scripts_by_id.get(task.script_id) if task.script_id else None
        script_keys = _keys_cache(script, keys_cache)
        allowed = set(task_effective_case_keys(task, script, script_keys=script_keys))
        if allowed and not set(gate.case_keys) <= allowed:
            issues.append(f"任务「{label}」的指定用例判定包含无效用例")
    return issues
