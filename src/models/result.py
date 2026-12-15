"""执行结果实体：计划运行记录与任务执行结果。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum

_run_id_lock = threading.Lock()
_last_run_id_millis = 0


def new_run_id() -> str:
    """生成精确到毫秒的执行 ID（13 位 epoch 毫秒，碰撞时递增）。"""
    global _last_run_id_millis
    millis = time.time_ns() // 1_000_000
    with _run_id_lock:
        if millis <= _last_run_id_millis:
            millis = _last_run_id_millis + 1
        _last_run_id_millis = millis
    return str(millis)


class RunStatus(str, Enum):
    """任务/计划的执行状态。"""

    PENDING = "pending"  # 待执行
    RUNNING = "running"  # 执行中
    PASSED = "passed"  # 通过
    FAILED = "failed"  # 失败
    STOPPED = "stopped"  # 因失败处理策略停止
    SKIPPED = "skipped"  # 被跳过（前置任务失败）


@dataclass
class ExecResult:
    """任务执行器产出：成败与计数 + 测试产物路径（报告文件 / 日志文件夹）。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    ok: bool = False
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    total: int = 0
    message: str = ""
    report_path: str = ""  # 测试报告文件（多模块以；分隔）
    log_dir: str = ""  # 测试生成的日志文件夹
    log_file: str = ""  # 测试日志文件（pytest 为 output.log）
    junit_report_path: str = ""
    html_report_path: str = ""
    test_report_path: str = ""
    failed_case_names: list[str] = field(default_factory=list)  # 失败用例名
    # 单条用例结果（用例名 → passed/failed/skipped），供计划按指定用例判定使用
    case_results: dict[str, str] = field(default_factory=dict)


@dataclass
class TaskResult:
    """单个任务的执行结果。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    name: str = ""
    status: RunStatus = RunStatus.PENDING
    total: int = 0  # 用例总数
    passed: int = 0  # 通过数
    failed: int = 0  # 失败数
    skipped: int = 0  # 跳过数
    duration: float = 0.0  # 耗时（秒）
    message: str = ""
    report_path: str = ""  # 测试报告文件
    log_dir: str = ""  # 测试生成的日志文件夹
    log_file: str = ""  # 测试日志文件
    junit_report_path: str = ""
    html_report_path: str = ""
    test_report_path: str = ""
    failed_case_names: list[str] = field(default_factory=list)  # 失败用例名

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status.value,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "duration": self.duration,
            "message": self.message,
            "report_path": self.report_path,
            "log_dir": self.log_dir,
            "log_file": self.log_file,
            "junit_report_path": self.junit_report_path,
            "html_report_path": self.html_report_path,
            "test_report_path": self.test_report_path,
            "failed_case_names": list(self.failed_case_names),
        }

    @classmethod
    def from_dict(cls, data: dict) -> TaskResult:
        try:
            status = RunStatus(data.get("status", RunStatus.PENDING.value))
        except ValueError:
            status = RunStatus.PENDING
        return cls(
            name=data.get("name", ""),
            status=status,
            total=int(data.get("total", 0)),
            passed=int(data.get("passed", 0)),
            failed=int(data.get("failed", 0)),
            skipped=int(data.get("skipped", 0)),
            duration=float(data.get("duration", 0.0)),
            message=data.get("message", ""),
            report_path=data.get("report_path", ""),
            log_dir=data.get("log_dir", ""),
            log_file=data.get("log_file", ""),
            junit_report_path=data.get("junit_report_path", ""),
            html_report_path=data.get("html_report_path", ""),
            test_report_path=data.get("test_report_path", ""),
            failed_case_names=list(data.get("failed_case_names", [])),
        )


@dataclass
class PlanRun:
    """一次测试计划的运行记录。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    run_id: str = field(default_factory=new_run_id)
    plan_name: str = ""
    started_at: str = ""
    finished_at: str = ""
    status: RunStatus = RunStatus.PENDING
    tasks: list[TaskResult] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    log_file: str = ""

    @property
    def progress(self) -> tuple[int, int]:
        """（已完成, 总任务数）。"""
        done = sum(
            1
            for t in self.tasks
            if t.status
            not in (RunStatus.PENDING, RunStatus.RUNNING)
        )
        return done, len(self.tasks)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "plan_name": self.plan_name,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "status": self.status.value,
            "tasks": [t.to_dict() for t in self.tasks],
            "logs": list(self.logs),
            "log_file": self.log_file,
        }

    @classmethod
    def from_dict(cls, data: dict) -> PlanRun:
        try:
            status = RunStatus(data.get("status", RunStatus.PENDING.value))
        except ValueError:
            status = RunStatus.PENDING
        return cls(
            run_id=data.get("run_id") or new_run_id(),
            plan_name=data.get("plan_name", ""),
            started_at=data.get("started_at", ""),
            finished_at=data.get("finished_at", ""),
            status=status,
            tasks=[TaskResult.from_dict(t) for t in data.get("tasks", [])],
            logs=list(data.get("logs", [])),
            log_file=data.get("log_file", ""),
        )
