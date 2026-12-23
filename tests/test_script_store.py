"""脚本数据持久化与实体序列化的测试。"""

from dataclasses import replace
from pathlib import Path

import pytest

from models import (
    CaseGate,
    CaseMode,
    CaseSet,
    FailureAction,
    ParamKind,
    ParamSource,
    PytestOption,
    Script,
    SingleCase,
    Task,
    TaskParam,
    TestPlan,
    TestResult,
)
from services.common.json_store import JsonListStore
from services.plans import plan_store
from services.scripts import script_store
from services.tasks import task_store


def _sample_script() -> Script:
    return Script(
        name="测试脚本",
        description="这是一个测试脚本",
        path=Path("tests/smoke"),
        cases=[
            CaseSet(
                title="test_a.py",
                cases=[
                    SingleCase(
                        name="test_one",
                        description="第一条",
                        tags=["P0"],
                        result=TestResult.PASSED,
                    ),
                    CaseSet(
                        title="TestCls",
                        cases=[SingleCase(name="test_two")],
                    ),
                ],
            )
        ],
    )


def test_models_round_trip():
    script = _sample_script()
    restored = Script.from_dict(script.to_dict())
    assert restored == script


def test_options_round_trip_and_legacy_compat():
    """pytest 选项随脚本序列化；旧存档无 options 键回退 None（未解析）。"""
    script = Script(
        name="s",
        options=[PytestOption(name="--car-model", kind=ParamKind.VALUE, choices=["A", "B"])],
    )
    assert Script.from_dict(script.to_dict()) == script
    assert Script.from_dict(script.to_dict()).options[0].choices == ["A", "B"]

    assert Script.from_dict({"name": "old", "cases": []}).options is None  # 旧存档
    assert Script.from_dict(Script(name="e", options=[]).to_dict()).options == []  # 已解析且无选项


def test_param_template_round_trip_and_copy():
    """预设参数模板随脚本序列化；旧存档无该键回退空模板；副本相互独立。"""
    script = Script(
        name="s",
        param_template=[
            TaskParam(name="ENV_A", source=ParamSource.ENV, value="1"),
            TaskParam(name="--env", source=ParamSource.OPTION, value="test"),
        ],
    )
    restored = Script.from_dict(script.to_dict())
    assert restored.param_template == script.param_template
    assert Script.from_dict({"name": "old", "cases": []}).param_template == []

    copied = restored.param_template_copy()
    copied[0] = replace(copied[0], value="2")
    copied[1].choices.append("x")
    assert restored.param_template[0].value == "1"
    assert restored.param_template[1].choices == []


def test_store_persists_across_reload(tmp_path, monkeypatch):
    def fresh():
        monkeypatch.setattr(
            script_store,
            "_store",
            JsonListStore(tmp_path / "scripts.json", Script.from_dict),
        )

    fresh()
    script = _sample_script()
    script_store.add_script(script)
    script_store.update_script(0, script)

    # 模拟应用重启：全新实例应从磁盘恢复
    fresh()
    assert script_store.get_scripts() == [script]

    script_store.delete_script(0)
    fresh()
    assert script_store.get_scripts() == []


def test_saving_import_updates_matching_path_and_preserves_metadata(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        script_store,
        "_store",
        JsonListStore(tmp_path / "scripts.json", Script.from_dict),
    )
    existing = Script(
        name="Renamed by user",
        description="Custom description",
        path=Path("tests/smoke"),
        cases=[CaseSet(title="old", cases=[SingleCase(name="flat_case")])],
        param_template=[TaskParam(name="ENV_OLD", value="0")],
    )
    imported = Script(
        name="smoke",
        description="Imported description",
        path=existing.path,
        param_template=[TaskParam(name="ENV_NEW", value="1")],
        cases=[
            CaseSet(
                title="new",
                cases=[CaseSet(title="group", cases=[SingleCase(name="nested_case")])],
            )
        ],
    )
    script_store.add_script(existing)

    index = script_store.save_imported_script(imported)

    assert index == 0
    saved = script_store.get_scripts()[0]
    assert saved.id == existing.id
    assert (saved.name, saved.description, saved.path) == (
        existing.name,
        existing.description,
        existing.path,
    )
    assert saved.cases == imported.cases
    assert saved.param_template == imported.param_template  # 模板以导入时确认的为准


def test_make_updated_script_preserves_param_template():
    """重新解析/更新路径只刷新用例与选项，预设参数模板保持不变。"""
    script = Script(
        name="s",
        path=Path("tests/smoke"),
        cases=[CaseSet(title="old", cases=[SingleCase(name="a")])],
        param_template=[TaskParam(name="ENV_A", value="1")],
    )
    parsed = Script(
        name="s",
        path=Path("tests/smoke"),
        cases=[CaseSet(title="new", cases=[SingleCase(name="b")])],
    )
    updated = script_store.make_updated_script(script, parsed, Path("tests/smoke"))
    assert updated.param_template == script.param_template
    assert updated.cases == parsed.cases


def test_find_script_by_path(tmp_path, monkeypatch):
    monkeypatch.setattr(
        script_store,
        "_store",
        JsonListStore(tmp_path / "scripts.json", Script.from_dict),
    )
    script = Script(name="s", path=Path("tests/smoke"))
    script_store.add_script(script)
    assert script_store.find_script_by_path(Path("tests/smoke")) == script
    assert script_store.find_script_by_path("tests/other") is None
    assert script_store.find_script_by_path(None) is None


def test_saving_import_refreshes_options(tmp_path, monkeypatch):
    """重新导入同路径脚本：用例与 pytest 选项都刷新，用户编辑的元数据保留。"""
    from dataclasses import replace

    monkeypatch.setattr(
        script_store, "_store", JsonListStore(tmp_path / "scripts.json", Script.from_dict)
    )
    existing = Script(
        name="Renamed by user",
        description="Custom",
        path=Path("tests/smoke"),
        options=[PytestOption(name="--old")],
    )
    imported = replace(
        existing,
        name="smoke",
        description="Imported",
        options=[PytestOption(name="--new")],
    )
    script_store.add_script(existing)

    index = script_store.save_imported_script(imported)
    saved = script_store.get_scripts()[index]

    assert (saved.name, saved.description) == ("Renamed by user", "Custom")
    assert [o.name for o in saved.options] == ["--new"]


def test_delete_script_cascades_tasks_and_plans(tmp_path, monkeypatch):
    """删除脚本时，引用它的任务和包含这些任务的计划一并删除，无关的保留。"""
    from models import Task, TestPlan
    from services.plans import plan_store
    from services.tasks import task_store

    monkeypatch.setattr(
        script_store, "_store", JsonListStore(tmp_path / "scripts.json", Script.from_dict)
    )
    monkeypatch.setattr(
        task_store, "_store", JsonListStore(tmp_path / "tasks.json", Task.from_dict)
    )
    monkeypatch.setattr(
        plan_store, "_store", JsonListStore(tmp_path / "plans.json", TestPlan.from_dict)
    )

    script = _sample_script()  # name="smoke", path=tests/smoke
    script_store.add_script(script)
    t_ref = Task(name="T-ref", script_id=script.id, script_name="smoke", script_path=str(script.path))
    t_other = Task(name="T-other", script_name="other", script_path="x")
    task_store.add_task(t_ref)
    task_store.add_task(t_other)
    plan_store.add_plan(TestPlan(name="P-ref", task_ids=[t_ref.id, t_other.id]))
    plan_store.add_plan(TestPlan(name="P-free", task_ids=[t_other.id]))

    # 预览：引用脚本的任务 + 包含这些任务的计划
    ref_tasks, ref_plans = script_store.find_references(0)
    assert {t.name for t in ref_tasks} == {"T-ref"}
    assert {p.name for p in ref_plans} == {"P-ref"}

    n_tasks, n_plans = script_store.delete_script_with_refs(0)
    assert (n_tasks, n_plans) == (1, 1)
    assert script_store.get_scripts() == []
    assert [t.name for t in task_store.get_tasks()] == ["T-other"]
    assert [p.name for p in plan_store.get_plans()] == ["P-free"]


def test_rename_script_updates_task_references(tmp_path, monkeypatch):
    """脚本改名/改路径时同步更新引用它的任务（script_name/script_path）。"""
    from dataclasses import replace

    from models import Task, TestPlan
    from services.plans import plan_store
    from services.tasks import task_store

    monkeypatch.setattr(
        script_store, "_store", JsonListStore(tmp_path / "scripts.json", Script.from_dict)
    )
    monkeypatch.setattr(
        task_store, "_store", JsonListStore(tmp_path / "tasks.json", Task.from_dict)
    )
    monkeypatch.setattr(
        plan_store, "_store", JsonListStore(tmp_path / "plans.json", TestPlan.from_dict)
    )

    script = _sample_script()  # name="smoke", path=tests/smoke
    script_store.add_script(script)
    task_store.add_task(
        Task(name="T-ref", script_id=script.id, script_name="smoke", script_path=str(script.path))
    )
    task_store.add_task(Task(name="T-other", script_name="other", script_path="x"))

    script_store.update_script(0, replace(script, name="smoke-v2"))

    t_ref, t_other = task_store.get_tasks()
    assert (t_ref.script_name, t_ref.script_path) == ("smoke-v2", str(script.path))
    assert (t_other.script_name, t_other.script_path) == ("other", "x")  # 无关任务不受影响


def test_validate_update_path_checks_type_duplicate_and_existence(tmp_path, monkeypatch):
    monkeypatch.setattr(
        script_store, "_store", JsonListStore(tmp_path / "scripts.json", Script.from_dict)
    )
    source = tmp_path / "a"
    target = tmp_path / "b"
    other = tmp_path / "c"
    for folder in (source, target, other):
        folder.mkdir()
    cfg = tmp_path / "x.cfg"
    cfg.write_text("", encoding="utf-8")
    s1 = Script(name="a", path=source)
    s2 = Script(name="b", path=target)
    script_store.add_script(s1)
    script_store.add_script(s2)

    assert script_store.validate_update_path(s1.id, other) == other
    with pytest.raises(ValueError, match="已被脚本"):
        script_store.validate_update_path(s1.id, target)
    with pytest.raises(ValueError, match="不存在"):
        script_store.validate_update_path(s1.id, tmp_path / "missing")
    with pytest.raises(ValueError, match="类型"):
        script_store.validate_update_path(s1.id, cfg)


def _script_with_cases(name, case_names, path):
    return Script(
        name=name,
        path=path,
        cases=[
            CaseSet(
                title="t.py",
                cases=[SingleCase(name=case_name) for case_name in case_names],
            )
        ],
    )


def test_apply_script_update_removes_or_deletes_missing_tasks_and_cleans_gates(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        script_store, "_store", JsonListStore(tmp_path / "scripts.json", Script.from_dict)
    )
    monkeypatch.setattr(
        task_store, "_store", JsonListStore(tmp_path / "tasks.json", Task.from_dict)
    )
    monkeypatch.setattr(
        plan_store, "_store", JsonListStore(tmp_path / "plans.json", TestPlan.from_dict)
    )
    old_path = tmp_path / "old"
    new_path = tmp_path / "new"
    old_path.mkdir()
    new_path.mkdir()
    script = _script_with_cases("s", ["c1", "c2", "c3"], old_path)
    script_store.add_script(script)
    remove_task = Task(
        name="remove",
        script_id=script.id,
        script_name="s",
        script_path=str(old_path),
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c1", "t.py/c3"],
    )
    delete_task = Task(
        name="delete",
        script_id=script.id,
        script_name="s",
        script_path=str(old_path),
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c2"],
    )
    all_task = Task(
        name="all",
        script_id=script.id,
        script_name="s",
        script_path=str(old_path),
        case_mode=CaseMode.ALL,
    )
    other = Task(
        name="other",
        script_id="other",
        script_name="x",
        script_path="x",
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c1"],
    )
    for task in (remove_task, delete_task, all_task, other):
        task_store.add_task(task)
    plan_store.add_plan(
        TestPlan(
            name="P1",
            task_ids=[remove_task.id, delete_task.id, all_task.id],
            task_failure={remove_task.id: FailureAction.CASES},
            task_case_gate={
                remove_task.id: CaseGate(case_keys=["t.py/c1", "t.py/c3"])
            },
        )
    )
    new_script = replace(
        _script_with_cases("s", ["c1"], new_path), id=script.id
    )

    missing = script_store.find_missing_task_cases(
        script, script_store.script_case_keys(new_script)
    )
    assert {item.task.id for item in missing} == {remove_task.id, delete_task.id}
    assert all(item.task.id != all_task.id for item in missing)
    assert next(item for item in missing if item.task.id == remove_task.id).plan_names == ["P1"]

    with pytest.raises(ValueError, match="需要确认"):
        script_store.apply_script_update(0, new_script, {})

    script_store.apply_script_update(
        0,
        new_script,
        {remove_task.id: "remove", delete_task.id: "delete"},
    )

    assert script_store.get_scripts()[0].path == new_path
    tasks = {task.name: task for task in task_store.get_tasks()}
    assert set(tasks) == {"remove", "all", "other"}
    assert tasks["remove"].case_keys == ["t.py/c1"]
    assert tasks["remove"].script_path == str(new_path)
    assert tasks["all"].script_path == str(new_path)
    assert tasks["other"].case_keys == ["t.py/c1"]
    assert tasks["other"].script_id == "other"
    saved_plan = plan_store.get_plans()[0]
    assert saved_plan.task_ids == [remove_task.id, all_task.id]
    remove_entry = saved_plan.task_entry_ids[0]
    assert saved_plan.task_case_gate[remove_entry].case_keys == ["t.py/c1"]
