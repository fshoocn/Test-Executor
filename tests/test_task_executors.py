"""pytest 执行器的超时与取消测试（真实子进程；挂起用例必须可被终止）。"""

import time
from pathlib import Path

import pytest

from models import Task
from services import paths, python_runtime, run_control, task_executors


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(python_runtime, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(run_control, "is_cancelled", lambda: False)
    yield


def _sleepy_folder(tmp_path) -> Path:
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "test_sleep.py").write_text(
        "import time\n\ndef test_hangs():\n    time.sleep(60)\n",
        encoding="utf-8",
    )
    return folder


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
    res = task_executors.PytestExecutor().run(task, [], lambda l: None)

    assert not res.ok and "取消" in res.message
