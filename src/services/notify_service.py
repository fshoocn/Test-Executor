"""通知服务：执行结果 → 模板上下文 → 渲染 → 分发到计划勾选的渠道。

模板上下文（可在渠道模板中用 ``{{ }}`` / ``{% if %}`` / ``{% for %}`` 访问）::

    run_id            本次计划执行的唯一毫秒时间戳（13 位 epoch 毫秒）
    notify_type       start（测试开始）、task（单任务）或 summary（计划汇总）
    status            执行状态值：passed / failed / stopped / skipped / ...
    status_text       执行状态中文：通过 / 失败 / ...
    plan_name         测试计划名
    started_at        开始时间（ISO 格式）
    finished_at       结束时间（ISO 格式）
    duration          总耗时（秒）
    total             用例总数
    passed            通过用例数
    failed            失败用例数
    passed_tasks      通过任务数
    failed_tasks      失败任务数
    task_count        任务总数
    tasks             任务列表，每项含 name/status/status_text/passed/failed/
                      total/duration/message，可 {% for t in tasks %} 遍历

发送失败不会中断测试执行，错误通过 ``log`` 回调输出到运行日志。
计划未勾选任何通知渠道时（默认），执行完成后不发送通知。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from models import PlanRun, RunStatus, TaskResult
from services import app_log, notifiers, notify_store, template_engine

logger = app_log.get_logger(__name__)

__all__ = [
    "build_context",
    "build_start_context",
    "build_task_context",
    "notify_run",
    "notify_start",
    "notify_task",
    "render_template",
    "sample_context",
    "sample_start_context",
    "sample_task_context",
]

# 状态中文映射（与测试页展示口径一致）
STATUS_TEXT = {
    RunStatus.PENDING: "待执行",
    RunStatus.RUNNING: "执行中",
    RunStatus.PASSED: "通过",
    RunStatus.FAILED: "失败",
    RunStatus.STOPPED: "已停止",
    RunStatus.SKIPPED: "已跳过",
}


def _task_context(t: TaskResult) -> dict:
    return {
        "name": t.name,
        "status": t.status.value,
        "status_text": STATUS_TEXT.get(t.status, t.status.value),
        "total": t.total,
        "passed": t.passed,
        "failed": t.failed,
        "duration": t.duration,
        "message": t.message,
        "report_path": t.report_path,
        "log_dir": t.log_dir,
    }


def build_context(run: PlanRun) -> dict:
    """把一次计划运行记录转成模板变量表。"""
    tasks = [_task_context(t) for t in run.tasks]
    total = sum(t.total for t in run.tasks)
    passed = sum(t.passed for t in run.tasks)
    failed = sum(t.failed for t in run.tasks)
    return {
        "notify_type": "summary",
        "run_id": run.run_id,
        "status": run.status.value,
        "status_text": STATUS_TEXT.get(run.status, run.status.value),
        "plan_name": run.plan_name,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration": round(
            sum(t.duration for t in run.tasks), 1
        ),
        "total": total,
        "passed": passed,
        "failed": failed,
        "passed_tasks": sum(1 for t in run.tasks if t.status == RunStatus.PASSED),
        "failed_tasks": sum(1 for t in run.tasks if t.status == RunStatus.FAILED),
        "task_count": len(run.tasks),
        "tasks": tasks,
    }


def build_start_context(run: PlanRun) -> dict:
    """把计划开始时的运行记录转成测试开始通知模板变量表。"""
    tasks = [_task_context(t) for t in run.tasks]
    return {
        "notify_type": "start",
        "run_id": run.run_id,
        "status": "running",
        "status_text": "开始执行",
        "plan_name": run.plan_name,
        "started_at": run.started_at,
        "finished_at": "",
        "duration": 0,
        "total": 0,
        "passed": 0,
        "failed": 0,
        "passed_tasks": 0,
        "failed_tasks": 0,
        "task_count": len(run.tasks),
        "tasks": tasks,
    }


def build_task_context(run: PlanRun, task: TaskResult) -> dict:
    """把单个任务结果转成逐任务通知模板变量表。"""
    task_data = _task_context(task)
    return {
        "notify_type": "task",
        "run_id": run.run_id,
        "status": task.status.value,
        "status_text": STATUS_TEXT.get(task.status, task.status.value),
        "plan_name": run.plan_name,
        "task_name": task.name,
        "name": task.name,
        "started_at": run.started_at,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "duration": task.duration,
        "total": task.total,
        "passed": task.passed,
        "failed": task.failed,
        "passed_tasks": 1 if task.status == RunStatus.PASSED else 0,
        "failed_tasks": 1 if task.status == RunStatus.FAILED else 0,
        "task_count": 1,
        "tasks": [task_data],
        "task": task_data,
        "message": task.message,
        "report_path": task.report_path,
        "log_dir": task.log_dir,
    }


def render_template(template: str, context: dict) -> str:
    """按模板渲染通知文本（``{{ }}`` 插值 + ``{% if %}`` / ``{% for %}``）。"""
    return template_engine.render(template, context)


def sample_context() -> dict:
    """示例模板变量表：供通知页预览模板 / 测试发送使用。"""
    sample = PlanRun(
        plan_name="示例计划",
        started_at="2026-12-09 10:00:00",
        finished_at="2026-12-09 10:05:30",
        status=RunStatus.FAILED,
        tasks=[
            TaskResult(
                name="冒烟任务A", status=RunStatus.PASSED,
                total=10, passed=10, failed=0, duration=120.0,
                message="通过 10 / 失败 0 / 参与用例 10",
            ),
            TaskResult(
                name="冒烟任务B", status=RunStatus.FAILED,
                total=8, passed=6, failed=2, duration=95.5,
                message="通过 6 / 失败 2 / 参与用例 8；失败明细: case_login(Verdict FAIL)",
            ),
        ],
    )
    context = build_context(sample)
    context["finished_at"] = sample.finished_at
    return context


def sample_start_context() -> dict:
    """测试开始模板的示例变量表。"""
    sample = PlanRun(
        plan_name="示例计划",
        started_at="2026-12-09 10:00:00",
        status=RunStatus.RUNNING,
        tasks=[
            TaskResult(name="冒烟任务A", status=RunStatus.PENDING),
            TaskResult(name="冒烟任务B", status=RunStatus.PENDING),
        ],
    )
    return build_start_context(sample)


def sample_task_context() -> dict:
    """逐任务模板的示例变量表。"""
    sample = sample_context()
    task = sample["tasks"][1]
    return {
        "notify_type": "task",
        "run_id": sample["run_id"],
        "status": task["status"],
        "status_text": task["status_text"],
        "plan_name": sample["plan_name"],
        "task_name": task["name"],
        "name": task["name"],
        "started_at": sample["started_at"],
        "finished_at": "2026-12-09 10:03:15",
        "duration": task["duration"],
        "total": task["total"],
        "passed": task["passed"],
        "failed": task["failed"],
        "passed_tasks": 0,
        "failed_tasks": 1,
        "task_count": 1,
        "tasks": [task],
        "task": task,
        "message": task["message"],
    }


def notify_start(
    run: PlanRun,
    channel_names: list[str] | None = None,
    template: str = "",
    log: Callable[[str], None] | None = None,
) -> int:
    """测试计划开始前向计划勾选的渠道发送通知。"""
    def _log(line: str) -> None:
        if log:
            log(f"[NOTIFY] {line}")

    wanted = [name for name in (channel_names or []) if name]
    if not wanted:
        _log("计划未勾选通知渠道，跳过测试开始通知")
        return 0

    by_name = {channel.name: channel for channel in notify_store.get_channels()}
    channels = []
    for name in wanted:
        channel = by_name.get(name)
        if channel is None:
            _log(f"计划勾选的通知渠道「{name}」不存在，跳过测试开始通知")
            continue
        if not channel.enabled:
            _log(f"通知渠道「{name}」已停用，跳过测试开始通知")
            continue
        channels.append(channel)
    if not channels:
        return 0

    context = build_start_context(run)
    sent = 0
    for channel in channels:
        name = channel.name or channel.channel_type
        try:
            text = render_template(template, context)
            notifiers.create_notifier(channel).send(channel, text)
        except (template_engine.TemplateError, notifiers.NotifyError) as ex:
            _log(f"渠道「{name}」测试开始通知发送失败: {ex}")
            continue
        except Exception as ex:
            logger.exception("测试开始通知渠道 %s 发送异常", name)
            _log(
                f"渠道「{name}」测试开始通知发送异常:"
                f" {type(ex).__name__}: {ex}"
            )
            continue
        sent += 1
        _log(f"渠道「{name}」测试开始通知发送成功")
    return sent


def notify_run(
    run: PlanRun,
    channel_names: list[str] | None = None,
    template: str = "",
    log: Callable[[str], None] | None = None,
) -> int:
    """计划运行结束后按计划勾选的渠道发送通知，返回成功发送的渠道数。

    :param channel_names: 计划勾选的通知渠道名（可多选）；为空则不发送。
    :param template: 测试计划配置的汇总模板。
    逐渠道容错：单个渠道失败只记日志，不影响其它渠道与测试流程。
    """
    def _log(line: str) -> None:
        if log:
            log(f"[NOTIFY] {line}")

    wanted = [n for n in (channel_names or []) if n]
    if not wanted:
        _log("计划未勾选通知渠道，跳过通知")
        return 0

    by_name = {c.name: c for c in notify_store.get_channels()}
    channels = []
    for name in wanted:
        channel = by_name.get(name)
        if channel is None:
            _log(f"计划勾选的通知渠道「{name}」不存在，跳过")
            continue
        if not channel.enabled:
            _log(f"通知渠道「{name}」已停用，跳过")
            continue
        channels.append(channel)
    if not channels:
        return 0

    context = build_context(run)
    if not context.get("finished_at"):
        context["finished_at"] = datetime.now().isoformat(timespec="seconds")

    sent = 0
    for channel in channels:
        name = channel.name or channel.channel_type
        try:
            text = render_template(template, context)
            notifiers.create_notifier(channel).send(channel, text)
        except (template_engine.TemplateError, notifiers.NotifyError) as ex:
            _log(f"渠道「{name}」发送失败: {ex}")
            continue
        except Exception as ex:  # 通知链路任何异常都不允许中断测试
            logger.exception("通知渠道 %s 发送异常", name)
            _log(f"渠道「{name}」发送异常: {type(ex).__name__}: {ex}")
            continue
        sent += 1
        _log(f"渠道「{name}」发送成功")
    return sent


def notify_task(
    run: PlanRun,
    task_result: TaskResult,
    channel_names: list[str] | None = None,
    template: str = "",
    log: Callable[[str], None] | None = None,
) -> int:
    """测试任务结束后向计划勾选的渠道发送逐任务通知。"""
    def _log(line: str) -> None:
        if log:
            log(f"[NOTIFY] {line}")

    wanted = [name for name in (channel_names or []) if name]
    if not wanted:
        _log("计划未勾选通知渠道，跳过任务通知")
        return 0

    by_name = {channel.name: channel for channel in notify_store.get_channels()}
    channels = []
    for name in wanted:
        channel = by_name.get(name)
        if channel is None:
            _log(f"计划勾选的通知渠道「{name}」不存在，跳过任务通知")
            continue
        if not channel.enabled:
            _log(f"通知渠道「{name}」已停用，跳过任务通知")
            continue
        channels.append(channel)
    if not channels:
        return 0

    context = build_task_context(run, task_result)
    sent = 0
    for channel in channels:
        name = channel.name or channel.channel_type
        try:
            text = render_template(template, context)
            notifiers.create_notifier(channel).send(channel, text)
        except (template_engine.TemplateError, notifiers.NotifyError) as ex:
            _log(f"任务「{task_result.name}」渠道「{name}」发送失败: {ex}")
            continue
        except Exception as ex:
            logger.exception("任务通知渠道 %s 发送异常", name)
            _log(
                f"任务「{task_result.name}」渠道「{name}」发送异常:"
                f" {type(ex).__name__}: {ex}"
            )
            continue
        sent += 1
        _log(f"任务「{task_result.name}」渠道「{name}」发送成功")
    return sent
