"""脚本数据持久化与实体序列化的测试。"""

from pathlib import Path

from models import CaseSet, ParamKind, PytestOption, Script, SingleCase, TestResult
from services import script_store
from services.json_store import JsonListStore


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
    assert [s.name for s in script_store.get_scripts()] == ["smoke"]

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
    )
    imported = Script(
        name="smoke",
        description="Imported description",
        path=existing.path,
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
    from services import plan_store, task_store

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
    from services import plan_store, task_store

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
