"""计划执行器的测试：失败处理策略、缺失任务、取消、pytest 真实执行、结果模型。"""

import re
from pathlib import Path

import pytest

from models import (
    ExecResult,
    FailureAction,
    NotificationMode,
    ParamKind,
    ParamSource,
    PlanRun,
    RunStatus,
    Task,
    TaskParam,
    TaskResult,
    TestPlan,
)
from services import plan_runner, run_control, run_store, task_executors


@pytest.fixture(autouse=True)
def _direct_exec(monkeypatch):
    """真实 pytest 集成用例固定走直接执行路径，不触发 UAC 提权弹窗。"""
    monkeypatch.setattr(task_executors, "_is_admin", lambda: True)
    yield


def _fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "STORE_FILE", tmp_path / "runs.json")
    run_store._runs.clear()
    run_store._listeners.clear()
    run_store._loaded = False
    run_control.reset()


def _run_sync(plan, tasks, monkeypatch, fake):
    monkeypatch.setattr(plan_runner, "_execute_task", fake)
    by_id = {t.id: t for t in tasks}
    ordered = [by_id[tid] for tid in plan.task_ids]
    run = PlanRun(plan_name=plan.name, status=RunStatus.RUNNING,
                  tasks=[TaskResult(name=t.name) for t in ordered])
    plan_runner._execute(run, plan, ordered)
    return run


def test_result_round_trip():
    run = PlanRun(
        run_id="1734177206123",
        plan_name="P",
        started_at="2026-01-01T00:00:00",
        status=RunStatus.FAILED,
        tasks=[TaskResult(name="T1", status=RunStatus.PASSED, total=3, passed=3)],
        logs=["line1"],
    )
    assert PlanRun.from_dict(run.to_dict()) == run


def test_plan_run_gets_unique_millisecond_id():
    """每次创建 PlanRun 都分配独立的毫秒执行 ID。"""
    first = PlanRun(plan_name="P")
    second = PlanRun(plan_name="P")

    assert first.run_id != second.run_id
    assert re.fullmatch(r"\d{13}", first.run_id)
    assert re.fullmatch(r"\d{13}", second.run_id)


def test_stop_policy_skips_remaining(tmp_path, monkeypatch):
    """任务失败且策略为停止时，跳过后续任务。"""
    _fresh_store(tmp_path, monkeypatch)
    calls = []

    def fake(task, params, log):
        calls.append(task.name)
        return ExecResult(ok=task.name != "T1", passed=1, failed=0, total=1)

    tasks = [Task(name=n) for n in ("T1", "T2", "T3")]
    plan = TestPlan(
        name="P",
        task_ids=[t.id for t in tasks],
        task_failure={tasks[0].id: FailureAction.STOP},
    )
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

    tasks = [Task(name=n) for n in ("T1", "T2", "T3")]
    plan = TestPlan(
        name="P",
        task_ids=[t.id for t in tasks],
        task_failure={tasks[0].id: FailureAction.CONTINUE},
    )
    run = _run_sync(plan, tasks, monkeypatch, fake)

    assert calls == ["T1", "T2", "T3"]
    assert [t.status for t in run.tasks] == [
        RunStatus.FAILED,
        RunStatus.PASSED,
        RunStatus.PASSED,
    ]
    assert run.status == RunStatus.FAILED  # 含失败任务


def test_combined_task_and_plan_notifications(tmp_path, monkeypatch):
    """任务结束与计划结束组合：逐任务发送后，再发送汇总。"""
    _fresh_store(tmp_path, monkeypatch)

    task_notifications = []
    summary_notifications = []

    def fake_execute(task, params, log):
        return ExecResult(ok=True, passed=1, failed=0, total=1)

    def fake_task_notify(run, task_result, channel_ids=None, template=None, log=None):
        task_notifications.append(
            (task_result.name, list(channel_ids or []), template)
        )
        return 1

    def fake_summary_notify(run, channel_ids=None, log=None, template=None):
        summary_notifications.append(
            (run.plan_name, list(channel_ids or []), template)
        )
        return 1

    monkeypatch.setattr(plan_runner, "_execute_task", fake_execute)
    monkeypatch.setattr(plan_runner.notify_service, "notify_task", fake_task_notify)
    monkeypatch.setattr(plan_runner.notify_service, "notify_run", fake_summary_notify)

    tasks = [Task(name="T1"), Task(name="T2")]
    plan = TestPlan(
        name="P",
        task_ids=[t.id for t in tasks],
        notify_channel_ids=["飞书"],
        notify_modes=[
            NotificationMode.TASK_END,
            NotificationMode.PLAN_END,
        ],
        start_template="开始模板",
        plan_template="汇总模板",
        task_template="任务模板",
    )
    _run_sync(plan, tasks, monkeypatch, fake_execute)

    assert task_notifications == [
        ("T1", ["飞书"], "任务模板"),
        ("T2", ["飞书"], "任务模板"),
    ]
    assert summary_notifications == [("P", ["飞书"], "汇总模板")]


def test_plan_end_notification_does_not_send_task_notifications(tmp_path, monkeypatch):
    """仅启用计划结束通知时不调用逐任务通知。"""
    _fresh_store(tmp_path, monkeypatch)
    task_calls = []
    summary_calls = []

    def fake_execute(task, params, log):
        return ExecResult(ok=True, passed=1, failed=0, total=1)

    def fake_task_notify(*args, **kwargs):
        task_calls.append(kwargs)
        return 1

    def fake_summary_notify(run, channel_ids=None, log=None, template=None):
        summary_calls.append(template)
        return 1

    monkeypatch.setattr(plan_runner, "_execute_task", fake_execute)
    monkeypatch.setattr(plan_runner.notify_service, "notify_task", fake_task_notify)
    monkeypatch.setattr(plan_runner.notify_service, "notify_run", fake_summary_notify)

    task = Task(name="T1")
    plan = TestPlan(
        name="P",
        task_ids=[task.id],
        notify_channel_ids=["飞书"],
        notify_modes=[NotificationMode.PLAN_END],
        start_template="开始模板",
        plan_template="汇总模板",
        task_template="不会使用的任务模板",
    )
    run = _run_sync(plan, [task], monkeypatch, fake_execute)

    assert task_calls == []
    assert summary_calls == ["汇总模板"]
    assert run.status == RunStatus.PASSED


def test_plan_start_notification_is_sent_before_tasks(tmp_path, monkeypatch):
    """测试开始模式在第一个任务执行前发送一次通知。"""
    _fresh_store(tmp_path, monkeypatch)
    events = []

    def fake_execute(task, params, log):
        events.append(("task", task.name))
        return ExecResult(ok=True, passed=1, failed=0, total=1)

    def fake_start_notify(run, channel_ids=None, template=None, log=None):
        events.append(("start", run.plan_name))
        return 1

    monkeypatch.setattr(plan_runner, "_execute_task", fake_execute)
    monkeypatch.setattr(plan_runner.notify_service, "notify_start", fake_start_notify)
    monkeypatch.setattr(
        plan_runner.notify_service,
        "notify_run",
        lambda *args, **kwargs: 0,
    )

    task = Task(name="T1")
    plan = TestPlan(
        name="P",
        task_ids=[task.id],
        notify_channel_ids=["飞书"],
        notify_modes=[NotificationMode.PLAN_START],
        start_template="开始模板",
    )
    _run_sync(plan, [task], monkeypatch, fake_execute)

    assert events == [("start", "P"), ("task", "T1")]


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
    res = plan_runner._execute_task(task, [], lambda _line: None)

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
    res = plan_runner._execute_task(task, params, lambda _line: None)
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
    res = plan_runner._execute_task(Task(name="t", script_path=str(folder)), params, lambda _line: None)
    assert res.ok and res.passed == 1


def test_missing_task_marked_failed_and_applies_policy(tmp_path, monkeypatch):
    """计划引用不存在的任务：显式标记失败（不静默跳过），默认策略停止后续。"""
    _fresh_store(tmp_path, monkeypatch)
    calls = []

    def fake(task, params, log):
        calls.append(task.name)
        return ExecResult(ok=True, passed=1, failed=0, total=1)

    monkeypatch.setattr(plan_runner, "_execute_task", fake)
    t1, t2 = Task(name="T1"), Task(name="T2")
    plan = TestPlan(name="P", task_ids=[t1.id, "ghost-id", t2.id])
    run = PlanRun(
        plan_name="P", status=RunStatus.RUNNING,
        tasks=[TaskResult(name=n) for n in ("T1", "<缺失任务 ghost-id>", "T2")],
    )
    plan_runner._execute(run, plan, [t1, None, t2])

    ghost = run.tasks[1]
    assert ghost.status == RunStatus.FAILED
    assert "不存在" in ghost.message
    assert calls == ["T1"]  # 默认失败即停，T2 跳过
    assert run.tasks[2].status == RunStatus.SKIPPED
    assert run.status == RunStatus.FAILED


def test_missing_task_continue_policy_runs_remaining(tmp_path, monkeypatch):
    """缺失任务的失败处理为继续时，剩余任务照常执行。"""
    _fresh_store(tmp_path, monkeypatch)
    calls = []

    def fake(task, params, log):
        calls.append(task.name)
        return ExecResult(ok=True, passed=1, failed=0, total=1)

    monkeypatch.setattr(plan_runner, "_execute_task", fake)
    t2 = Task(name="T2")
    plan = TestPlan(
        name="P",
        task_ids=["ghost-id", t2.id],
        task_failure={"ghost-id": FailureAction.CONTINUE},
    )
    run = PlanRun(
        plan_name="P", status=RunStatus.RUNNING,
        tasks=[TaskResult(name="<缺失任务 ghost-id>"), TaskResult(name="T2")],
    )
    plan_runner._execute(run, plan, [None, t2])

    assert run.tasks[0].status == RunStatus.FAILED and "不存在" in run.tasks[0].message
    assert calls == ["T2"]
    assert run.status == RunStatus.FAILED  # 仍有失败任务


def test_cancel_marks_remaining_skipped_and_run_stopped(tmp_path, monkeypatch):
    """取消后当前任务记为已停止、剩余任务记为已取消，整体状态为已停止。"""
    _fresh_store(tmp_path, monkeypatch)

    def fake(task, params, log):
        run_control.request_cancel()  # 第一个任务执行期间用户点了停止
        return ExecResult(ok=False, message="已取消，已终止 pytest 进程")

    monkeypatch.setattr(plan_runner, "_execute_task", fake)
    tasks = [Task(name=n) for n in ("T1", "T2", "T3")]
    plan = TestPlan(name="P", task_ids=[t.id for t in tasks])
    run = PlanRun(
        plan_name="P", status=RunStatus.RUNNING,
        tasks=[TaskResult(name=t.name) for t in tasks],
    )
    plan_runner._execute(run, plan, tasks)
    run_control.reset()

    assert run.tasks[0].status == RunStatus.STOPPED  # 取消的当前任务不算失败
    assert run.tasks[1].status == RunStatus.SKIPPED and run.tasks[1].message == "已取消"
    assert run.tasks[2].status == RunStatus.SKIPPED and run.tasks[2].message == "已取消"
    assert run.status == RunStatus.STOPPED


def test_start_plan_run_refuses_concurrent_run(tmp_path, monkeypatch):
    """服务层互斥：已有计划执行中时拒绝再次发起。"""
    _fresh_store(tmp_path, monkeypatch)
    run_store._runs.append(PlanRun(plan_name="X", status=RunStatus.RUNNING))

    with pytest.raises(RuntimeError, match="已有计划正在执行"):
        plan_runner.start_plan_run(TestPlan(name="P", task_ids=[]), [])


def test_unexpected_thread_error_marks_run_failed(tmp_path, monkeypatch):
    """执行线程意外异常：运行兜底标记失败并收尾（绝不卡在“执行中”）。"""
    _fresh_store(tmp_path, monkeypatch)

    def boom(plan, task, plan_task_list):
        raise RuntimeError("boom")

    monkeypatch.setattr(plan_runner.plan_service, "task_run_params", boom)
    task = Task(name="T1")
    plan = TestPlan(name="P", task_ids=[task.id])
    run = PlanRun(plan_name="P", status=RunStatus.RUNNING, tasks=[TaskResult(name="T1")])
    plan_runner._execute(run, plan, [task])

    assert run.status == RunStatus.FAILED
    assert run.finished_at
    assert any("执行线程异常" in line for line in run.logs)
