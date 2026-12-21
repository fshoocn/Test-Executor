"""运行日志落盘测试：日志除进 UI / runs.json 外，还镜像到 run_logs/*.log 文件。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from models import PlanRun
from services.run import run_store


def _fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(run_store, "STORE_FILE", tmp_path / "runs.json")
    monkeypatch.setattr(run_store, "LOG_DIR", tmp_path / "run_logs")
    with run_store._lock:
        run_store._runs.clear()
        run_store._loaded = True


def test_run_log_file_written_and_persisted(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    run = PlanRun(plan_name="P1", started_at="2026-12-08T10:00:00")
    run_store.begin(run)
    run_store.append_log(run, "hello line test log")
    run_store.finish(run)

    p = Path(run.log_file)
    assert p.is_file() and "P1" in p.name
    text = p.read_text(encoding="utf-8")
    assert "hello line test log" in text
    assert "run log file" in text.lower() or "\u8fd0\u884c\u65e5\u5fd7\u6587\u4ef6" in text
    # runs.json 持久化带 log_file，重启后也知道日志在哪
    assert "log_file" in run_store.STORE_FILE.read_text(encoding="utf-8")


def test_plan_run_log_file_roundtrip():
    run = PlanRun(
        run_id="1734177206124",
        plan_name="P",
        log_file="a/b.log",
    )
    clone = PlanRun.from_dict(run.to_dict())
    assert clone.log_file == "a/b.log"
    assert clone.run_id == run.run_id


def test_interrupted_runs_are_recovered_on_load(monkeypatch, tmp_path):
    """上次进程异常退出遗留的 PENDING/RUNNING 记录在加载时修正为失败。"""
    import json

    from models import RunStatus

    store = tmp_path / "runs.json"
    store.write_text(
        json.dumps([
            PlanRun(plan_name="P1", status=RunStatus.RUNNING).to_dict(),
            PlanRun(plan_name="P2", status=RunStatus.PASSED).to_dict(),
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(run_store, "STORE_FILE", store)
    monkeypatch.setattr(run_store, "LOG_DIR", tmp_path / "run_logs")
    with run_store._lock:
        run_store._runs.clear()
        run_store._loaded = False

    runs = run_store.get_runs()
    assert [r.status for r in runs] == [RunStatus.FAILED, RunStatus.PASSED]
    assert runs[0].finished_at
    assert any("异常中断" in line for line in runs[0].logs)
    saved = json.loads(store.read_text(encoding="utf-8"))
    assert saved[0]["status"] == RunStatus.FAILED.value


def test_unsubscribe_removes_listener():
    calls = []
    run_store.subscribe(calls.append)
    run_store.unsubscribe(calls.append)
    assert calls.append not in run_store._listeners


def test_run_log_file_unique_within_same_second(monkeypatch, tmp_path):
    """同一秒内同计划的两次运行不得共用（互相截断）日志文件。"""
    _fresh(monkeypatch, tmp_path)
    r1 = PlanRun(plan_name="P1", started_at="2026-12-08T10:00:00")
    r2 = PlanRun(plan_name="P1", started_at="2026-12-08T10:00:00")
    run_store.begin(r1)
    run_store.begin(r2)

    assert r1.log_file != r2.log_file
    assert Path(r1.log_file).is_file() and Path(r2.log_file).is_file()
