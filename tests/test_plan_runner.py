"""计划执行器的测试：失败处理策略、pytest 真实执行、结果模型。"""

from pathlib import Path

from models import (
    ExecResult,
    FailureAction,
    ParamKind,
    ParamSource,
    PlanRun,
    RunStatus,
    Task,
    TaskParam,
    TaskResult,
    TestPlan,
)
from services import plan_runner, run_store


def _fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "STORE_FILE", tmp_path / "runs.json")
    run_store._runs.clear()
    run_store._listeners.clear()
    run_store._loaded = False


def _run_sync(plan, tasks, monkeypatch, fake):
    monkeypatch.setattr(plan_runner, "_execute_task", fake)
    by_name = {t.name: t for t in tasks}
    ordered = [by_name[n] for n in plan.task_names]
    run = PlanRun(plan_name=plan.name, status=RunStatus.RUNNING,
                  tasks=[TaskResult(name=t.name) for t in ordered])
    plan_runner._execute(run, plan, ordered)
    return run


def test_result_round_trip():
    run = PlanRun(
        plan_name="P",
        started_at="2026-01-01T00:00:00",
        status=RunStatus.FAILED,
        tasks=[TaskResult(name="T1", status=RunStatus.PASSED, total=3, passed=3)],
        logs=["line1"],
    )
    assert PlanRun.from_dict(run.to_dict()) == run


def test_stop_policy_skips_remaining(tmp_path, monkeypatch):
    """任务失败且策略为停止时，跳过后续任务。"""
    _fresh_store(tmp_path, monkeypatch)
    calls = []

    def fake(task, params, log):
        calls.append(task.name)
        return ExecResult(ok=task.name != "T1", passed=1, failed=0, total=1)

    plan = TestPlan(
        name="P",
        task_names=["T1", "T2", "T3"],
        task_failure={"T1": FailureAction.STOP},
    )
    tasks = [Task(name=n) for n in ("T1", "T2", "T3")]
    run = _run_sync(plan, tasks, monkeypatch, fake)

    assert calls == ["T1"]
    assert run.tasks[1].status == RunStatus.SKIPPED
    assert run.tasks[2].status == RunStatus.SKIPPED
    assert run.status == RunStatus.FAILED


def test_continue_policy_runs_all(tmp_path, monkeypatch):
    """任务失败但策略为继续时，后续任务照常执行。"""
    _fresh_store(tmp_path, monkeypatch)
    calls = []

    def fake(task, params, log):
        calls.append(task.name)
        return ExecResult(ok=task.name != "T1", passed=1, failed=0, total=1)

    plan = TestPlan(
        name="P",
        task_names=["T1", "T2", "T3"],
        task_failure={"T1": FailureAction.CONTINUE},
    )
    tasks = [Task(name=n) for n in ("T1", "T2", "T3")]
    run = _run_sync(plan, tasks, monkeypatch, fake)

    assert calls == ["T1", "T2", "T3"]
    assert [t.status for t in run.tasks] == [
        RunStatus.FAILED,
        RunStatus.PASSED,
        RunStatus.PASSED,
    ]
    assert run.status == RunStatus.FAILED  # 含失败任务


def _make_pytest_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "test_ok.py").write_text("def test_pass():\n    assert True\n", encoding="utf-8")
    (folder / "test_bad.py").write_text("def test_fail():\n    assert False\n", encoding="utf-8")
    return folder


def test_pytest_task_execution(tmp_path, monkeypatch):
    """pytest 任务真实执行：子进程运行并从 JUnit XML 收集结果，产物留档。"""
    from services import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    folder = _make_pytest_folder(tmp_path)
    logs = []
    task = Task(name="t", script_path=str(folder))  # 未筛选 → 执行全部
    res = plan_runner._execute_task(task, [], logs.append)

    assert not res.ok
    assert (res.total, res.passed, res.failed) == (2, 1, 1)
    assert any("pytest" in line for line in logs)
    assert any("执行命令" in line and "-m pytest" in line for line in logs)
    # 产物：junit 报告 + 输出日志
    assert res.report_path.endswith("junit.xml") and Path(res.report_path).is_file()
    assert (Path(res.log_dir) / "output.log").is_file()


def test_pytest_selected_cases_only(tmp_path, monkeypatch):
    """只执行筛选用例（映射为 pytest node id）。"""
    from services import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    folder = _make_pytest_folder(tmp_path)
    task = Task(name="t", script_path=str(folder), case_keys=["test_ok.py/test_pass"])
    res = plan_runner._execute_task(task, [], lambda l: None)

    assert res.ok
    assert (res.total, res.passed, res.failed) == (1, 1, 0)


def test_pytest_env_params_injected(tmp_path, monkeypatch):
    """计划内填写的环境变量注入 pytest 进程。"""
    from services import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    folder = tmp_path / "env_scripts"
    folder.mkdir()
    (folder / "test_env.py").write_text(
        "import os\n\ndef test_env():\n    assert os.environ['SMOKE_FLAG'] == 'on'\n",
        encoding="utf-8",
    )
    task = Task(name="t", script_path=str(folder))
    params = [TaskParam(name="SMOKE_FLAG", value="on")]
    res = plan_runner._execute_task(task, params, lambda l: None)
    assert res.ok and res.passed == 1


def test_pytest_options_passed_to_command_line(tmp_path, monkeypatch):
    """pytest 选项：开关为 true 时追加 --name，键值非空时追加 --name=value，false 不传。"""
    from services import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    folder = tmp_path / "opt_scripts"
    folder.mkdir()
    (folder / "conftest.py").write_text(
        "def pytest_addoption(parser):\n"
        "    parser.addoption('--on', action='store_true', default=False)\n"
        "    parser.addoption('--off', action='store_true', default=False)\n"
        "    parser.addoption('--mode', default='slow')\n",
        encoding="utf-8",
    )
    (folder / "test_opt.py").write_text(
        "def test_opt(pytestconfig):\n"
        "    assert pytestconfig.getoption('--on') is True\n"
        "    assert pytestconfig.getoption('--off') is False\n"
        "    assert pytestconfig.getoption('--mode') == 'fast'\n",
        encoding="utf-8",
    )
    params = [
        TaskParam(name="--on", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true"),
        TaskParam(name="--off", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="false"),
        TaskParam(name="--mode", source=ParamSource.OPTION, value="fast"),
    ]
    res = plan_runner._execute_task(Task(name="t", script_path=str(folder)), params, lambda l: None)
    assert res.ok and res.passed == 1
