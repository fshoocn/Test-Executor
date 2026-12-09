"""测试计划执行编排：按任务顺序执行、失败策略、结果与日志汇总。

任务的具体执行由 :mod:`services.task_executors` 中注册的执行器完成
（pytest / CANoe / 后续扩展类型），本模块只负责编排。
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from models import (
    ExecResult,
    FailureAction,
    PlanRun,
    RunStatus,
    Task,
    TaskParam,
    TaskResult,
    TestPlan,
)
from services import app_log, notify_service, plan_service, run_store, task_executors

logger = app_log.get_logger(__name__)


def start_plan_run(plan: TestPlan, all_tasks: list[Task]) -> PlanRun:
    """发起一次计划执行（后台线程），返回运行记录。"""
    by_name = {t.name: t for t in all_tasks}
    ordered = [by_name[n] for n in plan.task_names if n in by_name]
    run = PlanRun(
        plan_name=plan.name,
        started_at=datetime.now().isoformat(timespec="seconds"),
        status=RunStatus.RUNNING,
        tasks=[TaskResult(name=t.name) for t in ordered],
    )
    run_store.begin(run)
    threading.Thread(target=_execute, args=(run, plan, ordered), daemon=True).start()
    return run


def _execute(run: PlanRun, plan: TestPlan, ordered: list[Task]) -> None:
    """按顺序执行任务（供后台线程调用）。"""

    log = app_log.task_log(lambda line: run_store.append_log(run, line))

    log(f"开始执行计划「{plan.name}」，共 {len(ordered)} 个任务")
    aborted = False
    for idx, task in enumerate(ordered):
        result = run.tasks[idx]
        if aborted:
            result.status = RunStatus.SKIPPED
            result.message = "因前置任务失败停止"
            run_store.touch(run)
            continue

        action = plan.failure_action(task.name)
        result.status = RunStatus.RUNNING
        run_store.touch(run)
        log(
            f"—— 任务 [{task.name}] 开始"
            f"（失败处理：{'停止后续测试' if action == FailureAction.STOP else '继续后续测试'}）"
        )

        params = plan_service.task_run_params(plan, task)
        started = time.time()
        try:
            res = _execute_task(task, params, log)
        except Exception as ex:  # 任务执行异常不中断整个计划流程
            logger.exception("任务 [%s] 执行异常", task.name)
            res = ExecResult(ok=False, message=f"{type(ex).__name__}: {ex}")
            log(f"任务执行异常：{res.message}")

        result.duration = round(time.time() - started, 1)
        result.passed, result.failed, result.total = res.passed, res.failed, res.total
        result.message = res.message
        result.report_path = res.report_path
        result.log_dir = res.log_dir
        result.status = RunStatus.PASSED if res.ok else RunStatus.FAILED
        log(
            f"—— 任务 [{task.name}] 结束：{'通过' if res.ok else '失败'}"
            f"（用例 通过{res.passed} / 失败{res.failed} / 共{res.total}，耗时 {result.duration}s）"
        )
        if res.report_path:
            log(f"测试报告: {res.report_path}")
        if res.log_dir:
            log(f"测试日志目录: {res.log_dir}")

        if not res.ok and action == FailureAction.STOP:
            aborted = True
            log(f"任务 [{task.name}] 失败且策略为“停止后续测试”，跳过剩余任务")

    statuses = [t.status for t in run.tasks]
    if RunStatus.FAILED in statuses:
        run.status = RunStatus.FAILED
    elif aborted or RunStatus.SKIPPED in statuses:
        run.status = RunStatus.STOPPED
    else:
        run.status = RunStatus.PASSED
    run.finished_at = datetime.now().isoformat(timespec="seconds")
    log(f"计划「{plan.name}」执行完毕：{'通过' if run.status == RunStatus.PASSED else run.status.value}")
    # 执行结束后按计划勾选的通知渠道推送结果（失败只记日志，不影响执行流程）
    try:
        notify_service.notify_run(run, plan.notify_channels, log)
    except Exception as ex:
        logger.exception("计划通知发送异常")
        log(f"!! 通知发送异常: {type(ex).__name__}: {ex}")
    run_store.finish(run)


def _execute_task(
    task: Task, params: list[TaskParam], log
) -> ExecResult:
    """执行单个任务（按注册的执行器分派）。

    返回 ExecResult（成败/计数/说明 + 报告与日志产物路径）。
    """
    executor = task_executors.find_executor(task)
    if executor is None:
        message = f"没有可用的执行器（脚本: {task.script_path}）"
        log(f"!! {message}")
        return ExecResult(ok=False, message=message)
    return executor.run(task, params, log)
