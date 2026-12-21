"""执行运行状态仓库：当前/历史运行记录、UI 订阅通知、持久化。

执行引擎（后台线程）写入，测试页订阅刷新；运行完成后存档到
``data/runs.json``，重启后仍可查看。每条日志同时镜像写入
``data/run_logs/<时间>_<计划>.log``（完整日志文件，不受界面截断影响）。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from models import PlanRun, RunStatus
from services.common import app_log, paths
from services.common.atomic_io import write_json_atomic

logger = app_log.get_logger(__name__)

DATA_DIR = paths.DATA_DIR
STORE_FILE = DATA_DIR / "runs.json"
LOG_DIR = DATA_DIR / "run_logs"

_MAX_HISTORY = 20

_lock = threading.Lock()
_runs: list[PlanRun] = []
_listeners: list = []
_loaded = False


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    if STORE_FILE.is_file():
        try:
            raw = json.loads(STORE_FILE.read_text(encoding="utf-8"))
            _runs[:] = [PlanRun.from_dict(d) for d in raw][-_MAX_HISTORY:]
        except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
            logger.exception("运行记录存档损坏，已忽略历史记录：%s", STORE_FILE)
            _runs.clear()
        _recover_interrupted_runs()


def _recover_interrupted_runs() -> None:
    """上次进程异常退出时遗留的非终态记录修正为失败，避免永久卡在“执行中”。"""
    changed = False
    for run in _runs:
        if run.status in (RunStatus.PENDING, RunStatus.RUNNING):
            run.status = RunStatus.FAILED
            if not run.finished_at:
                run.finished_at = datetime.now().isoformat(timespec="seconds")
            run.logs.append("!! 上次运行异常中断（进程退出），已标记为失败")
            changed = True
    if changed:
        _save()


def _save() -> None:
    write_json_atomic(STORE_FILE, [r.to_dict() for r in _runs[-_MAX_HISTORY:]])


_notify_timer: threading.Timer | None = None


def _notify() -> None:
    """通知 UI 刷新；合并 0.2s 内的连续变化，避免日志刷屏引发重渲染风暴。"""
    global _notify_timer
    with _lock:
        if _notify_timer is not None:
            return

        def fire() -> None:
            global _notify_timer
            with _lock:
                _notify_timer = None
            for cb in list(_listeners):
                try:
                    cb()
                except Exception:
                    logger.exception("运行状态监听器执行失败")

        timer = threading.Timer(0.2, fire)
        timer.daemon = True
        _notify_timer = timer
        timer.start()


def subscribe(callback) -> None:
    """订阅运行状态变化（UI 刷新回调，无参数）。"""
    with _lock:
        if callback not in _listeners:
            _listeners.append(callback)


def unsubscribe(callback) -> None:
    """取消订阅运行状态变化。"""
    with _lock:
        if callback in _listeners:
            _listeners.remove(callback)


def get_runs() -> list[PlanRun]:
    """历史运行记录（含当前），旧→新排序。"""
    with _lock:
        _ensure_loaded()
        return list(_runs)


def get_current() -> PlanRun | None:
    """最近一次运行（执行中或已完成）。"""
    with _lock:
        _ensure_loaded()
        return _runs[-1] if _runs else None


def is_running() -> bool:
    """是否有计划正在执行。"""
    with _lock:
        _ensure_loaded()
        return bool(_runs) and _runs[-1].status in (RunStatus.PENDING, RunStatus.RUNNING)


def begin(run: PlanRun) -> None:
    """登记运行并创建本次运行的日志文件（data/run_logs/<时间>_<计划>.log）。"""
    with _lock:
        _ensure_loaded()
        _runs.append(run)
        run.log_file = _log_file_path(run)
        Path(run.log_file).parent.mkdir(parents=True, exist_ok=True)
        Path(run.log_file).write_text("", encoding="utf-8")
        _append_line(run, f"[{datetime.now():%H:%M:%S}] 运行日志文件: {run.log_file}")
    _notify()


def append_log(run: PlanRun, line: str) -> None:
    with _lock:
        _append_line(run, line)
    _notify()


def _append_line(run: PlanRun, line: str) -> None:
    """日志同时进内存（UI 展示）与运行日志文件（持久排查）。"""
    run.logs.append(line)
    if run.log_file:
        try:
            with open(run.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            logger.exception("写入运行日志文件失败：%s", run.log_file)


def _log_file_path(run: PlanRun) -> str:
    """本次运行的日志文件路径（调用方持有 _lock）。

    同一秒内同一计划的多次运行会得到 ``_1``、``_2`` 后缀，
    保证互不覆盖截断。
    """
    stamp = run.started_at or datetime.now().isoformat(timespec="seconds")
    compact = "".join(ch for ch in stamp if ch.isdigit())[:14]
    compact = compact or datetime.now().strftime("%Y%m%d%H%M%S")
    base = f"{compact}_{paths.safe_name(run.plan_name or 'run')}"
    candidate = LOG_DIR / f"{base}.log"
    n = 1
    while candidate.exists():
        candidate = LOG_DIR / f"{base}_{n}.log"
        n += 1
    return str(candidate)


def touch(run: PlanRun) -> None:
    """任务状态变化后通知刷新。"""
    _notify()


def finish(run: PlanRun) -> None:
    with _lock:
        _save()
    _notify()
