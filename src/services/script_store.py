"""脚本数据持久化：解析结果存盘，供各页面共享使用。

所有页面都通过本模块读写脚本数据（:func:`get_scripts` 等），
修改会自动保存到 JSON 文件，应用重启后自动恢复。
任务按稳定 id 引用脚本，脚本改名/改路径时同步更新任务中的冗余展示字段。
"""

from __future__ import annotations

from dataclasses import replace

from models import Script, Task, TestPlan
from services import paths, plan_store, task_store
from services.json_store import JsonListStore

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


def add_script(script: Script) -> None:
    """追加一个脚本并保存。"""
    _store.add(script)


def save_imported_script(script: Script) -> int:
    """保存导入结果；同一路径已有脚本时更新用例树与 pytest 选项、保留用户编辑的元数据。"""
    if script.path is not None:
        index = _store.find_index(lambda s: s.path == script.path)
        if index is not None:
            existing = _store.get(index)
            _store.update(
                index, replace(existing, cases=script.cases, options=script.options)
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
