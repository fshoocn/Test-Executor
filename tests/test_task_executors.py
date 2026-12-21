"""pytest 执行器的超时与取消测试（真实子进程；挂起用例必须可被终止）。"""

import time
from datetime import datetime
from pathlib import Path

import pytest

from models import (
    CaseMode,
    CaseSet,
    ExecResult,
    ParamKind,
    ParamSource,
    Script,
    SingleCase,
    Task,
    TaskParam,
)
from services.canoe import canoe_runner
from services.common import paths, python_runtime
from services.common.json_store import JsonListStore
from services.run import run_control
from services.scripts import script_store
from services.tasks import task_executors


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(python_runtime, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(run_control, "is_cancelled", lambda: False)
    monkeypatch.setattr(task_executors, "_is_admin", lambda: True)  # 测试走直接执行路径，不触发 UAC
    yield


def _sleepy_folder(tmp_path) -> Path:
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "test_sleep.py").write_text(
        "import time\n\ndef test_hangs():\n    time.sleep(60)\n",
        encoding="utf-8",
    )
    return folder


def test_empty_script_path_is_rejected(tmp_path):
    """空脚本路径不得被当作当前目录执行（Path('').is_dir() 为 True）。"""
    executor = task_executors.PytestExecutor()
    task = Task(name="t", script_path="")
    assert executor.supports(task) is False
    res = executor.run(task, [], lambda _line: None)
    assert not res.ok and "未关联脚本路径" in res.message


def test_pytest_selected_mode_without_cases_fails(tmp_path):
    """筛选模式未选任何用例时不得退化为执行全部用例。"""
    folder = tmp_path / "empty_selected"
    folder.mkdir()
    (folder / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    task = Task(
        name="t",
        script_path=str(folder),
        case_mode=CaseMode.SELECTED,
    )
    res = task_executors.PytestExecutor().run(task, [], lambda _line: None)

    assert not res.ok
    assert "未选择任何用例" in res.message


def test_canoe_all_mode_expands_all_current_script_cases(tmp_path, monkeypatch):
    """CANoe 全部用例模式按脚本当前用例展开后交给执行器。"""
    script = Script(
        name="cfg",
        path=tmp_path / "x.cfg",
        cases=[
            CaseSet(
                title="Mod",
                cases=[SingleCase(name="c1"), SingleCase(name="c2")],
            )
        ],
    )
    monkeypatch.setattr(
        script_store,
        "_store",
        JsonListStore(tmp_path / "scripts.json", Script.from_dict),
    )
    script_store.add_script(script)
    captured = {}

    def fake_run(task, params, log):
        captured["task"] = task
        return ExecResult(ok=True, passed=2, total=2)

    monkeypatch.setattr(canoe_runner, "run_canoe_task", fake_run)
    task = Task(
        name="t",
        script_id=script.id,
        script_path=str(script.path),
        case_mode=CaseMode.ALL,
    )
    res = task_executors.CanoeExecutor().run(task, [], lambda _line: None)

    assert res.ok
    assert captured["task"].case_mode == CaseMode.SELECTED
    assert captured["task"].case_keys == ["Mod/c1", "Mod/c2"]


def test_pytest_timeout_terminates_hung_test(tmp_path):
    """超时后强制终止 pytest 并判失败（不再永久阻塞执行线程）。"""
    folder = _sleepy_folder(tmp_path)
    task = Task(name="t", script_path=str(folder), timeout_s=1)
    logs: list[str] = []
    started = time.monotonic()
    res = task_executors.PytestExecutor().run(task, [], logs.append)

    assert not res.ok and "超时" in res.message
    assert time.monotonic() - started < 45  # 不等满 60s 的挂起用例


def test_pytest_cancel_terminates_running_test(tmp_path, monkeypatch):
    """取消后终止 pytest 子进程，任务标记取消。"""
    monkeypatch.setattr(run_control, "is_cancelled", lambda: True)
    folder = _sleepy_folder(tmp_path)
    task = Task(name="t", script_path=str(folder), timeout_s=0)
    res = task_executors.PytestExecutor().run(task, [], lambda _line: None)

    assert not res.ok and "取消" in res.message


def test_pytest_all_skipped_is_not_ok(tmp_path):
    """全部跳过（如缺少管理员权限）不得判为通过：无用例实际执行即失败。"""
    folder = tmp_path / "skip_scripts"
    folder.mkdir()
    (folder / "test_skip.py").write_text(
        "import pytest\n\n@pytest.mark.skip(reason='need admin')\ndef test_a():\n    pass\n",
        encoding="utf-8",
    )
    task = Task(name="t", script_path=str(folder), timeout_s=60)
    res = task_executors.PytestExecutor().run(task, [], lambda _line: None)

    assert not res.ok
    assert "跳过" in res.message


def test_pytest_junit_parser_collects_failed_case_names(tmp_path):
    """JUnit XML 应提取失败用例名，供任务和汇总通知使用。"""
    xml_path = tmp_path / "junit.xml"
    xml_path.write_text(
        """<testsuites>
  <testsuite name="pytest" tests="3" failures="2" errors="0" skipped="1">
    <testcase classname="tests.test_demo" name="test_ok" time="0"/>
    <testcase classname="tests.test_demo" name="test_fail_a" time="0"><failure message="bad"/></testcase>
    <testcase classname="tests.test_demo" name="test_fail_b" time="0"><error message="bad"/></testcase>
  </testsuite>
</testsuites>""",
        encoding="utf-8",
    )

    total, passed, failed, skipped, failed_names = (
        task_executors.PytestExecutor()._parse_junit(xml_path)
    )

    assert (total, passed, failed, skipped) == (3, 0, 2, 1)
    assert failed_names == [
        "tests.test_demo::test_fail_a",
        "tests.test_demo::test_fail_b",
    ]


def test_pytest_junit_details_include_per_case_statuses(tmp_path):
    """JUnit 解析同时给出每条用例状态，供计划按指定用例判定。"""
    xml_path = tmp_path / "junit.xml"
    xml_path.write_text(
        """<testsuites>
  <testsuite name="pytest" tests="3" failures="1" errors="0" skipped="1">
    <testcase classname="tests.test_demo" name="test_ok" time="0"/>
    <testcase classname="tests.test_demo" name="test_fail" time="0"><failure message="bad"/></testcase>
    <testcase classname="tests.test_demo" name="test_skip" time="0"><skipped/></testcase>
  </testsuite>
</testsuites>""",
        encoding="utf-8",
    )

    total, passed, failed, skipped, failed_names, case_results = (
        task_executors.PytestExecutor()._parse_junit_details(xml_path)
    )

    assert (total, passed, failed, skipped) == (3, 1, 1, 1)
    assert failed_names == ["tests.test_demo::test_fail"]
    assert case_results == {
        "tests.test_demo::test_ok": "passed",
        "tests.test_demo::test_fail": "failed",
        "tests.test_demo::test_skip": "skipped",
    }


def test_pytest_html_report_path_is_extracted(tmp_path):
    """--html 生成的 HTML 路径应作为用户测试报告暴露。"""
    folder = tmp_path / "html_scripts"
    folder.mkdir()
    report_path = task_executors.PytestExecutor()._html_report_path(
        [r"--html=Reports\{key}_{datetime}.html"],
        folder,
    )

    assert report_path == str(folder / r"Reports\{key}_{datetime}.html")


def test_pytest_html_option_expands_datetime_and_creates_directory(tmp_path):
    """--html 支持任务名/时间变量，并在执行前创建相对报告目录。"""
    folder = tmp_path / "html_scripts"
    folder.mkdir()
    task = Task(name="Key", script_path=str(folder))
    params = [
        TaskParam(
            name="--html",
            source=ParamSource.OPTION,
            kind=ParamKind.VALUE,
            value=r"Reports\{key}_{datetime}.html",
        )
    ]
    run_at = datetime(2026, 12, 10, 10, 20, 11)
    args = task_executors.PytestExecutor()._option_args(
        params,
        lambda line: None,
        folder=folder,
        run_at=run_at,
        task=task,
    )

    assert args == [r"--html=Reports\Key_20261210_102011.html"]
    assert (folder / "Reports").is_dir()


def test_pytest_mixed_pass_and_skip_is_ok(tmp_path):
    """有实际通过的用例 + 允许的跳过（如 --nolog 类检查）时正常通过。"""
    folder = tmp_path / "mixed_scripts"
    folder.mkdir()
    (folder / "test_mixed.py").write_text(
        "import pytest\n\n"
        "def test_ok():\n    pass\n\n"
        "@pytest.mark.skip(reason='by design')\ndef test_skipped():\n    pass\n",
        encoding="utf-8",
    )
    task = Task(name="t", script_path=str(folder), timeout_s=60)
    res = task_executors.PytestExecutor().run(task, [], lambda _line: None)

    assert res.ok and res.passed == 1
