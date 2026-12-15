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
    NotificationMode,
    PlanRun,
    RunStatus,
    Task,
    TaskParam,
    TaskResult,
    TestPlan,
)
from services import (
    app_log,
    notify_service,
    plan_service,
    run_control,
    run_store,
    task_executors,
)

logger = app_log.get_logger(__name__)

_start_lock = threading.Lock()  # 发起计划的检查+登记必须原子（同一时刻只允许一个运行中的任务）


def start_plan_run(plan: TestPlan, all_tasks: list[Task]) -> PlanRun:
    """发起一次计划执行（后台线程），返回运行记录。

    已有计划正在执行时抛 :class:`RuntimeError`（互斥在服务层保证，
    界面入口的提示只是用户体验，不是唯一防线）。

    计划引用但已不存在的任务不静默丢弃：保留占位（None）并随执行
    标记为失败，结果中可见。
    """
    with _start_lock:
        if run_store.is_running():
            raise RuntimeError("已有计划正在执行，请等待完成后再发起")
        by_id = {t.id: t for t in all_tasks}
        ordered: list[Task | None] = [by_id.get(tid) for tid in plan.task_ids]
        run = PlanRun(
            plan_name=plan.name,
            started_at=datetime.now().isoformat(timespec="seconds"),
            status=RunStatus.RUNNING,
            tasks=[
                TaskResult(name=task.name if task is not None else f"<缺失任务 {tid}>")
                for tid, task in zip(plan.task_ids, ordered, strict=True)
            ],
        )
        run_control.reset()
        run_store.begin(run)
    threading.Thread(target=_execute, args=(run, plan, ordered), daemon=True).start()
    return run


def _execute(run: PlanRun, plan: TestPlan, ordered: list[Task | None]) -> None:
    """按顺序执行任务（供后台线程调用）。

    ``ordered`` 与 ``run.tasks`` 逐项对齐；某项为 ``None`` 表示计划引用的
    任务已不存在，标记为失败（不静默跳过）。

    任何意外异常都不会让运行卡死在“执行中”：兜底标记失败并照常
    发通知、存档（互斥依赖运行状态及时终结）。
    """
    log = app_log.task_log(lambda line: run_store.append_log(run, line))
    try:
        _execute_inner(run, plan, ordered, log)
    except Exception as ex:
        logger.exception("计划执行线程异常")
        if not run.finished_at:
            run.status = RunStatus.FAILED
            run.finished_at = datetime.now().isoformat(timespec="seconds")
        log(f"!! 计划执行线程异常: {type(ex).__name__}: {ex}")
        try:
            if plan.has_notify_mode(NotificationMode.PLAN_END):
                notify_service.notify_run(
                    run,
                    plan.notify_channel_ids,
                    template=plan.plan_template,
                    log=log,
                )
        except Exception:
            logger.exception("计划通知发送异常")
    finally:
        run_store.finish(run)


def _execute_inner(run: PlanRun, plan: TestPlan, ordered: list[Task | None], log) -> None:
    """顺序编排主体（由 :func:`_execute` 包裹异常与收尾）。"""
    plan_task_list = [t for t in ordered if t is not None]

    log(f"开始执行计划「{plan.name}」，执行ID：{run.run_id}，共 {len(ordered)} 个任务")
    if plan.has_notify_mode(NotificationMode.PLAN_START):
        try:
            notify_service.notify_start(
                run,
                plan.notify_channel_ids,
                template=plan.start_template,
                log=log,
            )
        except Exception as ex:
            logger.exception("测试开始通知发送异常")
            log(f"!! 测试开始通知发送异常: {type(ex).__name__}: {ex}")
    aborted = False
    cancelled = False
    for idx, task in enumerate(ordered):
        result = run.tasks[idx]
        if not cancelled and run_control.is_cancelled():
            cancelled = True
        if cancelled:
            result.status = RunStatus.SKIPPED
            result.message = "已取消"
            run_store.touch(run)
            continue

        if aborted:
            result.status = RunStatus.SKIPPED
            result.message = "因前置任务失败停止"
            run_store.touch(run)
            continue

        if task is None:
            result.status = RunStatus.FAILED
            result.message = "任务不存在（可能已被删除）"
            log(f"!! 计划引用的任务 [{result.name}] 不存在（可能已被删除），标记为失败")
            run_store.touch(run)
            if plan.failure_action(plan.task_ids[idx]) == FailureAction.STOP:
                aborted = True
                log(f"任务 [{result.name}] 失败且策略为“停止后续测试”，跳过剩余任务")
            continue

        action = plan.failure_action(task.id)
        result.status = RunStatus.RUNNING
        run_store.touch(run)
        log(
            f"—— 任务 [{task.name}] 开始"
            f"（失败处理：{'停止后续测试' if action == FailureAction.STOP else '继续后续测试'}）"
        )

        params = plan_service.task_run_params(plan, task, plan_task_list)
        started = time.time()
        try:
            res = _execute_task(task, params, log)
        except Exception as ex:  # 任务执行异常不中断整个计划流程
            logger.exception("任务 [%s] 执行异常", task.name)
            res = ExecResult(ok=False, message=f"{type(ex).__name__}: {ex}")
            log(f"任务执行异常：{res.message}")

        result.duration = round(time.time() - started, 1)
        result.passed, result.failed, result.skipped, result.total = (
            res.passed,
            res.failed,
            res.skipped,
            res.total,
        )
        result.message = res.message
        result.report_path = res.report_path
        result.log_dir = res.log_dir
        result.log_file = res.log_file
        result.junit_report_path = res.junit_report_path
        result.html_report_path = res.html_report_path
        result.test_report_path = res.test_report_path
        result.failed_case_names = list(res.failed_case_names)
        if res.ok:
            result.status = RunStatus.PASSED
        elif run_control.is_cancelled():
            result.status = RunStatus.STOPPED  # 用户主动取消：不算失败
        else:
            result.status = RunStatus.FAILED
        status_text = {RunStatus.PASSED: "通过", RunStatus.STOPPED: "已停止"}.get(result.status, "失败")
        log(
            f"—— 任务 [{task.name}] 结束：{status_text}"
            f"（用例 通过{res.passed} / 失败{res.failed} / 共{res.total}，耗时 {result.duration}s）"
        )
        if res.report_path:
            log(f"测试报告: {res.report_path}")
        if res.log_dir:
            log(f"测试日志目录: {res.log_dir}")

        if plan.has_notify_mode(NotificationMode.TASK_END):
            try:
                notify_service.notify_task(
                    run,
                    result,
                    channel_ids=plan.notify_channel_ids,
                    template=plan.task_template,
                    log=log,
                )
            except Exception as ex:
                logger.exception("测试任务通知发送异常")
                log(f"!! 任务通知发送异常: {type(ex).__name__}: {ex}")

        if run_control.is_cancelled():
            cancelled = True
            log(f"任务 [{task.name}] 被用户取消，跳过剩余任务")
        elif not res.ok and action == FailureAction.STOP:
            aborted = True
            log(f"任务 [{task.name}] 失败且策略为“停止后续测试”，跳过剩余任务")

    statuses = [t.status for t in run.tasks]
    if cancelled or run_control.is_cancelled():
        run.status = RunStatus.STOPPED
    elif RunStatus.FAILED in statuses:
        run.status = RunStatus.FAILED
    elif aborted or RunStatus.SKIPPED in statuses:
        run.status = RunStatus.STOPPED
    else:
        run.status = RunStatus.PASSED
    run.finished_at = datetime.now().isoformat(timespec="seconds")
    if cancelled or run_control.is_cancelled():
        log(f"计划「{plan.name}」已被用户取消")
    else:
        log(f"计划「{plan.name}」执行完毕：{'通过' if run.status == RunStatus.PASSED else run.status.value}")
    # 执行结束后按计划勾选的通知渠道推送结果（失败只记日志，不影响执行流程）
    if plan.has_notify_mode(NotificationMode.PLAN_END):
        try:
            notify_service.notify_run(
                run,
                plan.notify_channel_ids,
                template=plan.plan_template,
                log=log,
            )
        except Exception as ex:
            logger.exception("计划通知发送异常")
            log(f"!! 通知发送异常: {type(ex).__name__}: {ex}")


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
