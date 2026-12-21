"""任务实体序列化与持久化的测试：查重、改名传播、删除清理计划引用。"""

from dataclasses import replace

import pytest

from models import CaseMode, FailureAction, ParamKind, ParamSource, Task, TaskParam, TestPlan
from services.common.json_store import JsonListStore
from services.plans import plan_store
from services.tasks import task_store


def _sample_task() -> Task:
    return Task(
        name="登录冒烟",
        description="登录相关用例",
        script_name="smoke",
        script_path="tests/smoke",
        case_keys=["test_a.py/test_one", "test_a.py/TestCls/test_two"],
        params=[
            TaskParam(name="BASE_URL", value="http://127.0.0.1"),
            TaskParam(
                name="--car-model",
                source=ParamSource.OPTION,
                value="N801AM",
                choices=["N801A", "N801AM"],
            ),
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true"),
        ],
        timeout_s=600,
    )


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(
        task_store,
        "_store",
        JsonListStore(tmp_path / "tasks.json", Task.from_dict),
    )
    monkeypatch.setattr(
        plan_store,
        "_store",
        JsonListStore(tmp_path / "plans.json", TestPlan.from_dict),
    )


def test_task_round_trip():
    task = _sample_task()
    assert Task.from_dict(task.to_dict()) == task


def test_case_mode_round_trip():
    task = Task(
        name="t",
        case_mode=CaseMode.ALL,
        case_keys=[],
    )
    assert Task.from_dict(task.to_dict()).case_mode == CaseMode.ALL
    selected = Task.from_dict(
        {"name": "t", "case_mode": "selected", "case_keys": ["a/b/c"]}
    )
    assert selected.case_mode == CaseMode.SELECTED
    assert selected.case_keys == ["a/b/c"]


def test_tasks_with_same_script_keep_independent_case_keys(tmp_path, monkeypatch):
    """同一脚本下的不同任务，其已选用例列表互相独立，编辑一个不影响另一个。"""
    _fresh(tmp_path, monkeypatch)
    task_a = Task(
        name="A",
        script_id="script-1",
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/a"],
    )
    task_b = Task(
        name="B",
        script_id="script-1",
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/b"],
    )
    task_store.add_task(task_a)
    task_store.add_task(task_b)

    task_store.update_task(0, replace(task_a, case_keys=["t.py/a", "t.py/a2"]))

    assert task_store.get_tasks()[0].case_keys == ["t.py/a", "t.py/a2"]
    assert task_store.get_tasks()[1].case_keys == ["t.py/b"]


def test_legacy_task_without_timeout_is_unlimited():
    """旧版存档/留空的 timeout_s：不限制（0），不是默认限时。"""
    task = Task.from_dict({"name": "old"})
    assert task.timeout_s is None
    assert task.effective_timeout_s == 0
    assert Task.from_dict({"name": "t", "timeout_s": 0}).effective_timeout_s == 0
    assert Task.from_dict({"name": "t", "timeout_s": 300}).effective_timeout_s == 300


def test_legacy_param_kind_falls_back_to_default():
    """旧版存档的 constant/variable 形式不再识别，回退为键值环境变量（不抛异常）。"""
    param = TaskParam.from_dict({"name": "A", "kind": "variable", "value": "1"})
    assert param.source == ParamSource.ENV
    assert param.kind == ParamKind.VALUE


def test_task_store_persists_across_reload(tmp_path, monkeypatch):
    _fresh(tmp_path, monkeypatch)
    task = _sample_task()
    task_store.add_task(task)
    task_store.update_task(0, task)
    assert [t.name for t in task_store.get_tasks()] == ["登录冒烟"]

    # 模拟应用重启：全新实例应从磁盘恢复
    _fresh(tmp_path, monkeypatch)
    assert task_store.get_tasks() == [task]

    task_store.delete_task(0)
    _fresh(tmp_path, monkeypatch)
    assert task_store.get_tasks() == []


def test_add_task_rejects_duplicate_names(tmp_path, monkeypatch):
    """任务名查重：计划按名字引用任务，重名会互相覆盖执行对象。"""
    _fresh(tmp_path, monkeypatch)
    task_store.add_task(_sample_task())
    task_store.add_task(replace(_sample_task(), name="登录冒烟B"))

    with pytest.raises(ValueError, match="已存在"):
        task_store.add_task(replace(_sample_task(), name="登录冒烟"))
    with pytest.raises(ValueError, match="已存在"):
        task_store.update_task(1, replace(_sample_task(), name="登录冒烟"))
    task_store.update_task(1, replace(_sample_task(), name="登录冒烟B"))  # 改回自身不算重名
    assert len(task_store.get_tasks()) == 2


def test_rename_task_keeps_plan_references(tmp_path, monkeypatch):
    """任务改名不影响计划引用（按稳定 id 引用）。"""
    _fresh(tmp_path, monkeypatch)
    task = _sample_task()
    task_store.add_task(task)
    plan_store.add_plan(TestPlan(
        name="P1",
        task_ids=[task.id, "other-id"],
        task_failure={task.id: FailureAction.STOP},
        overrides={task.id: {"env:BASE_URL": "http://x"}},
    ))

    task_store.update_task(0, replace(task, name="登录冒烟V2"))

    plan = plan_store.get_plans()[0]
    assert plan.task_ids == [task.id, "other-id"]
    assert task.id in plan.task_failure
    assert task.id in plan.overrides


def test_delete_task_with_refs_removes_plan_references(tmp_path, monkeypatch):
    """删除任务被计划引用时：从计划中移除该任务（计划保留），返回受影响计划名。"""
    _fresh(tmp_path, monkeypatch)
    task = _sample_task()
    task_store.add_task(task)
    plan_store.add_plan(TestPlan(
        name="P1",
        task_ids=[task.id],
        task_failure={task.id: FailureAction.STOP},
        overrides={task.id: {"env:BASE_URL": "http://x"}},
    ))
    plan_store.add_plan(TestPlan(name="P2", task_ids=["other-id"]))

    assert task_store.find_task_references(0) == ["P1"]
    affected = task_store.delete_task_with_refs(0)

    assert affected == ["P1"]
    assert task_store.get_tasks() == []
    p1, p2 = plan_store.get_plans()
    assert p1.task_ids == [] and p1.task_failure == {} and p1.overrides == {}
    assert p2.task_ids == ["other-id"]  # 未引用的计划不受影响
