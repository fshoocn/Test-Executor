"""脚本数据持久化：解析结果存盘，供各页面共享使用。

所有页面都通过本模块读写脚本数据（:func:`get_scripts` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。
任务按稳定 id 引用脚本，脚本改名/改路径时同步更新任务中的冗余展示字段。
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from models import CaseMode, Script, Task, TestPlan
from services.common import paths
from services.common.json_store import JsonListStore
from services.plans import plan_store
from services.scripts import script_importers
from services.tasks import task_store

DATA_DIR = paths.DATA_DIR
STORE_FILE = DATA_DIR / "scripts.json"

_store = JsonListStore(STORE_FILE, Script.from_dict)


def get_scripts() -> list[Script]:
    """返回全部脚本（副本），首次调用时从磁盘加载。"""
    return _store.list()


def find_script_by_id(script_id: str) -> Script | None:
    """按稳定 id 查找脚本。"""
    index = _store.find_index(lambda s: s.id == script_id)
    return _store.get(index) if index is not None else None


def find_script_by_path(path: Path | str | None) -> Script | None:
    """按路径查找脚本（用于重新导入时沿用已有脚本的预设参数模板）。"""
    if not path:
        return None
    target = Path(path)
    return next(
        (s for s in get_scripts() if s.path is not None and _same_path(s.path, target)),
        None,
    )


def add_script(script: Script) -> None:
    """追加一个脚本并保存。"""
    _store.add(script)


def save_imported_script(script: Script) -> int:
    """保存导入结果；同一路径已有脚本时更新用例树、pytest 选项与预设参数模板
    （模板来自导入时确认的配置），保留用户编辑的元数据（名字/描述）。"""
    if script.path is not None:
        index = _store.find_index(lambda s: s.path == script.path)
        if index is not None:
            existing = _store.get(index)
            _store.update(
                index,
                replace(
                    existing,
                    cases=script.cases,
                    options=script.options,
                    param_template=script.param_template,
                ),
            )
            return index
    _store.add(script)
    return len(_store.list()) - 1


def update_script(index: int, script: Script) -> None:
    """替换指定位置的脚本并保存。

    脚本改名/路径变化时同步更新引用它的任务（script_name/script_path），
    避免任务表单因引用失配而不回显。
    """
    old = _store.get(index)
    _store.update(index, script)
    if (old.name, str(old.path or "")) != (script.name, str(script.path or "")):
        new_path = str(script.path) if script.path is not None else ""
        for i, task in enumerate(task_store.get_tasks()):
            if _task_uses_script(task, old):
                task_store.update_task(
                    i, replace(task, script_name=script.name, script_path=new_path)
                )


def delete_script(index: int) -> None:
    """删除指定位置的脚本并保存。"""
    _store.delete(index)


def _task_uses_script(task: Task, script: Script) -> bool:
    """任务是否引用该脚本（按稳定 id 匹配）。"""
    return task.script_id == script.id


def find_references(index: int) -> tuple[list[Task], list[TestPlan]]:
    """找出引用指定脚本的任务，以及包含这些任务的计划（供删除前预览）。"""
    script = _store.get(index)
    tasks = [t for t in task_store.get_tasks() if _task_uses_script(t, script)]
    task_ids = {t.id for t in tasks}
    plans = [p for p in plan_store.get_plans() if task_ids & set(p.task_ids)]
    return tasks, plans


def delete_script_with_refs(index: int) -> tuple[int, int]:
    """删除脚本并级联删除引用它的任务、以及包含这些任务的计划。

    返回（删除任务数, 删除计划数）。先删计划再删任务最后删脚本，
    均按索引从大到小删除，避免索引错位。
    """
    tasks, plans = find_references(index)
    task_ids = {t.id for t in tasks}
    plan_list = plan_store.get_plans()
    for i in sorted(
        (i for i, p in enumerate(plan_list) if set(p.task_ids) & task_ids),
        reverse=True,
    ):
        plan_store.delete_plan(i)
    task_list = task_store.get_tasks()
    for i in sorted(
        (i for i, t in enumerate(task_list) if t.id in task_ids),
        reverse=True,
    ):
        task_store.delete_task(i)
    _store.delete(index)
    return len(tasks), len(plans)


@dataclass(frozen=True)
class ScriptCaseDiff:
    """脚本重新解析前后的用例差异。"""

    old_count: int
    new_count: int
    added_keys: list[str]
    removed_keys: list[str]


@dataclass
class TaskMissingCases:
    """引用了脚本、且勾选了已不存在用例的任务。"""

    task: Task
    missing_keys: list[str]
    plan_names: list[str]


def script_case_keys(script: Script) -> list[str]:
    """脚本用例树摊平后的全部叶子用例 key。"""
    from services.scripts.case_filter import iter_cases

    return [item.key for item in iter_cases(script.cases)]


def diff_script_cases(old_script: Script, new_script: Script) -> ScriptCaseDiff:
    old_keys = script_case_keys(old_script)
    new_keys = script_case_keys(new_script)
    old_set, new_set = set(old_keys), set(new_keys)
    return ScriptCaseDiff(
        old_count=len(old_keys),
        new_count=len(new_keys),
        added_keys=[key for key in dict.fromkeys(new_keys) if key not in old_set],
        removed_keys=[key for key in dict.fromkeys(old_keys) if key not in new_set],
    )


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(
        os.path.abspath(str(b))
    )


def validate_update_path(script_id: str, new_path: Path | str) -> Path:
    """校验更新脚本路径：必须存在、同类型、且未被其它脚本占用。"""
    script = find_script_by_id(script_id)
    if script is None:
        raise ValueError("脚本不存在")
    path = Path(new_path)
    if not path.exists():
        raise ValueError(f"路径不存在：{path}")
    old_importer = script_importers.importer_for_path(script.path)
    new_importer = script_importers.importer_for_path(path)
    if new_importer.kind != old_importer.kind:
        raise ValueError(f"只能更新为 {old_importer.label} 类型的脚本路径")
    if new_importer.pick == "folder":
        if not path.is_dir():
            raise ValueError(f"请选择文件夹：{path}")
    else:
        if not path.is_file():
            raise ValueError(f"请选择文件：{path}")
        suffix = path.suffix.lower().removeprefix(".")
        if new_importer.extensions and suffix not in new_importer.extensions:
            raise ValueError(
                f"文件类型必须为 {'/'.join(new_importer.extensions)}：{path}"
            )
    for other in get_scripts():
        if other.id == script_id:
            continue
        if other.path is not None and _same_path(other.path, path):
            raise ValueError(
                f"路径已被脚本「{other.name or '未命名脚本'}」使用：{path}"
            )
    return path


def make_updated_script(
    script: Script, parsed: Script, new_path: Path | None = None
) -> Script:
    """合并解析结果：保留脚本 id/名字/描述，更新路径、用例与选项。"""
    target_path = Path(new_path) if new_path is not None else script.path
    options = parsed.options if parsed.options is not None else script.options
    return replace(script, path=target_path, cases=parsed.cases, options=options)


def _plan_names_by_task() -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for plan in plan_store.get_plans():
        for task_id in dict.fromkeys(plan.task_ids):
            names.setdefault(task_id, []).append(plan.name)
    return names


def _missing_for_tasks(
    tasks: list[Task],
    script_id: str,
    new_case_keys: Iterable[str],
    plan_names: dict[str, list[str]],
) -> list[TaskMissingCases]:
    new_set = set(new_case_keys)
    result: list[TaskMissingCases] = []
    for task in tasks:
        if task.script_id != script_id or task.case_mode != CaseMode.SELECTED:
            continue
        missing = list(
            dict.fromkeys(key for key in task.case_keys if key not in new_set)
        )
        if missing:
            result.append(
                TaskMissingCases(
                    task=task,
                    missing_keys=missing,
                    plan_names=list(plan_names.get(task.id, [])),
                )
            )
    return result


def find_missing_task_cases(
    script: Script, new_case_keys: Iterable[str]
) -> list[TaskMissingCases]:
    """查找引用了该脚本、且勾选了缺少用例的筛选模式任务。"""
    task_list = task_store.get_tasks()
    plan_names = _plan_names_by_task()
    return _missing_for_tasks(task_list, script.id, new_case_keys, plan_names)


def apply_script_update(
    index: int,
    updated_script: Script,
    task_actions: dict[str, str] | None = None,
) -> None:
    """应用重新解析/更新路径结果。

    ``task_actions`` 为 {task_id: "remove"|"delete"}，用于确认勾选了缺少
    用例的任务是移除缺少用例还是删除任务。受影响任务未给出处理方式时
    抛 ``ValueError``，不会写入任何变更。
    """
    old_script = _store.get(index)
    if old_script.id != updated_script.id:
        raise ValueError("脚本标识不一致，无法更新")
    new_case_keys = script_case_keys(updated_script)
    new_key_set = set(new_case_keys)
    actions = dict(task_actions or {})
    all_tasks = task_store.get_tasks()
    affected = _missing_for_tasks(
        all_tasks, old_script.id, new_case_keys, _plan_names_by_task()
    )
    affected_ids = {item.task.id for item in affected}
    for item in affected:
        if actions.get(item.task.id) not in ("remove", "delete"):
            raise ValueError(
                f"任务「{item.task.name}」存在缺少用例，需要确认处理方式"
            )
    missing_by_task = {
        item.task.id: set(item.missing_keys) for item in affected
    }
    new_path_str = str(updated_script.path) if updated_script.path is not None else ""
    delete_indices: list[int] = []
    for i, task in enumerate(all_tasks):
        if task.script_id != old_script.id:
            continue
        action = actions.get(task.id)
        if task.id in affected_ids and action == "delete":
            delete_indices.append(i)
            continue
        changes: dict = {}
        if task.script_name != updated_script.name:
            changes["script_name"] = updated_script.name
        if task.script_path != new_path_str:
            changes["script_path"] = new_path_str
        if task.id in affected_ids and action == "remove":
            missing = missing_by_task[task.id]
            filtered = [key for key in task.case_keys if key not in missing]
            if filtered != task.case_keys:
                changes["case_keys"] = filtered
        if changes:
            task_store.update_task(i, replace(task, **changes))
    for i in sorted(delete_indices, reverse=True):
        task_store.delete_task_with_refs(i)

    deleted_ids = {
        all_tasks[i].id for i in delete_indices
    }
    kept_script_task_ids = {
        task.id
        for task in all_tasks
        if task.script_id == old_script.id and task.id not in deleted_ids
    }

    def _cleanup_plan_gates(plan: TestPlan) -> bool:
        if not kept_script_task_ids:
            return False
        plan.sync_task_entry_ids()
        changed = False
        for entry_id, task_id in zip(
            plan.task_entry_ids, plan.task_ids, strict=True
        ):
            if task_id not in kept_script_task_ids:
                continue
            gate = plan.task_case_gate.get(entry_id)
            if gate is None:
                continue
            filtered = [key for key in gate.case_keys if key in new_key_set]
            if filtered != gate.case_keys:
                plan.task_case_gate[entry_id] = replace(gate, case_keys=filtered)
                changed = True
        if changed:
            plan.task_case_gate = plan.normalized_task_case_gate()
        return changed

    if kept_script_task_ids:
        plan_store.mutate_plans(_cleanup_plan_gates)
    _store.update(index, updated_script)
