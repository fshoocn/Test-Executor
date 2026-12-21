"""CANoe 任务执行器：完全对齐参考脚本 DA804_APP_UWB_NBU_Smoke_Test.py 的执行流程。

测试模块名与勾选用例直接取自任务的用例 key（``模块名/…/用例名``，
首段=测试模块名 module_name，末段=CANoe 用例名），不做任何 CANoe 扫描。

每个测试模块一轮（与参考 run() 逐行对齐）::

    open(cfg) -> start_measurement() -> [注入计划环境变量]
    -> execute_test_module(module_name, enable_test_cases=[勾选用例])
    -> get_test_module_result(module_name)   # 必须在 stop_measurement 之前
    -> stop_measurement() -> sleep(5) -> 下一模块

结果统计与参考 get_summary() 一致：NotAvailable=跳过(未勾选)、
Passed=通过、其它=失败；勾选用例在结果中缺失只告警不算失败；
任务成功 = 无失败且有通过（跳过不算）。

默认绝不触碰用户的 CANoe 会话：任务开始前若发现正在运行的 CANoe，
直接中止任务并提示用户先关闭（不强制退出、不丢弃未保存修改、不修改
任何已打开的工程）。本程序自行打开的实例在任务结束时退出，且通过
``set_configuration_modified(False)`` + ``auto_save=False`` 保证不把
任何改动写回 .cfg 工程文件。

执行过程中响应取消（测试页“停止执行”）与任务超时（Task.timeout_s），
在测试模块之间检查并提前结束。

全链路以 ``[CANOE]`` 打点；py_canoe 自身日志与会话日志写到
``data/canoe_logs/<任务名>/``（锚定代码目录 data/，不随启动 CWD 漂移）。
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from models import ExecResult, TestResult
from services.common import app_log, paths
from services.run import run_control

logger = app_log.get_logger(__name__)

Log = Callable[[str], None]

LOG_TAG = "[CANOE]"

STOP_INTERVAL_S = 5  # 参考脚本：stop_measurement 后等待 5s 再进入下一模块

COM_TIMEOUT_S = 30  # open/start/stop/quit 超时：显式给 30s，不依赖库默认值（部署版仅 5s）

# verdict 枚举（与参考脚本一致）
NOT_AVAILABLE = 0
PASSED = 1


def run_canoe_task(task, params, plan_log) -> ExecResult:
    """执行 CANoe 任务（TaskExecutor 协议）。

    返回 ExecResult；成功 = 无失败且有通过（跳过的未勾选用例不计）。
    """
    from services.canoe.canoe_parser import create_canoe_session, quit_canoe  # 延迟导入，避免非 CANoe 任务也加载 COM

    cfg = task.script_path
    slog, log_file = _session_logger(task, plan_log)
    slog(f"==== CANoe 任务开始：{task.name} ====")
    slog(f"配置文件: {cfg}")
    if not os.path.isfile(cfg):
        return ExecResult(ok=False, message=f"配置文件不存在: {cfg}", log_dir=_canoe_log_dir(task), log_file=log_file)

    plan = _plan_from_keys(task.case_keys, slog)
    if not plan:
        return ExecResult(
            ok=False,
            message="勾选用例为空或无法从用例 key 解析出测试模块",
            log_dir=_canoe_log_dir(task),
            log_file=log_file,
        )

    log_dir = _canoe_log_dir(task)
    started = time.time()
    passed = failed = skipped = total = 0
    report_paths: list[str] = []
    fail_details: list[str] = []
    failed_case_names: list[str] = []
    case_results: dict[str, str] = {}
    app = None
    try:
        if not _ensure_canoe_idle(slog):
            return ExecResult(
                ok=False,
                message="检测到 CANoe 正在运行：默认不关闭/不修改用户的 CANoe 会话，已中止任务。请先关闭 CANoe 后重试。",
                log_dir=log_dir,
                log_file=log_file,
            )
        app = create_canoe_session(log_dir)
        timeout_s = task.effective_timeout_s
        if timeout_s > 0:
            slog(f"任务超时限制: {timeout_s} 秒")
        else:
            slog("任务超时限制: 不限制（留空）")
        deadline = time.monotonic() + timeout_s if timeout_s > 0 else None
        abort_reason = ""
        for module_name, case_names in plan.items():
            if run_control.is_cancelled():
                abort_reason = "任务已取消"
                break
            if deadline is not None and time.monotonic() >= deadline:
                abort_reason = f"任务超时（限制 {timeout_s} 秒）"
                break
            res = _run_one_module(app, cfg, module_name, case_names, params, slog)
            passed += res.passed
            failed += res.failed
            skipped += res.skipped
            total += res.total
            if res.report_path:
                report_paths.append(res.report_path)
            if res.failed:
                fail_details.append(res.message)
            failed_case_names.extend(res.failed_case_names)
            case_results.update(res.case_results)
        ok = failed == 0 and passed > 0 and not abort_reason
        message = f"通过 {passed} / 失败 {failed} / 跳过 {skipped} / 参与用例 {total}"
        if fail_details:
            message += f"；失败明细: {'; '.join(fail_details)}"
        if abort_reason:
            message = f"{abort_reason}，已跳过剩余测试模块；{message}"
        slog(f"==== CANoe 任务结束：{'通过' if ok else '失败'}（{message}）")
        return ExecResult(
            ok=ok, passed=passed, failed=failed, skipped=skipped, total=total,
            message=message,
            report_path="；".join(dict.fromkeys(report_paths)),
            log_dir=log_dir,
            log_file=log_file,
            html_report_path="；".join(dict.fromkeys(report_paths)),
            test_report_path="；".join(dict.fromkeys(report_paths)),
            failed_case_names=list(dict.fromkeys(failed_case_names)),
            case_results=case_results,
        )
    except Exception as ex:
        logger.exception("CANoe 任务执行异常")
        message = f"执行异常: {type(ex).__name__}: {ex}"
        slog(f"!! {message}")
        return ExecResult(
            ok=False, passed=passed, failed=failed, skipped=skipped, total=total,
            message=message,
            report_path="；".join(dict.fromkeys(report_paths)),
            log_dir=log_dir,
            log_file=log_file,
            html_report_path="；".join(dict.fromkeys(report_paths)),
            test_report_path="；".join(dict.fromkeys(report_paths)),
            failed_case_names=list(dict.fromkeys(failed_case_names)),
            case_results=case_results,
        )
    finally:
        # app 只可能是本程序打开的实例（有用户 CANoe 在运行时已提前中止），
        # 退出它不影响用户会话；set_configuration_modified(False) + open 时的
        # auto_save=False 保证不把勾选等改动写回 .cfg 工程文件（默认不修改工程）。
        # 必须完全放开 CANoe 控制器（退出 CANoe），否则后续 CANoe 任务的
        # Open 会因 COM 口被占用而失败。
        if app is not None:
            # py_canoe 的 CANoe 只有 quit() 没有 close()；且属性访问在 _safe_call
            # 求值参数时就会抛 AttributeError，接不住，故不可写 _safe_call(app.close, ...)
            _safe_call(app.set_configuration_modified, False, slog=slog)
            quit_canoe(app, slog)
        slog(f"CANoe 任务耗时 {time.time() - started:.1f}s")


def _ensure_canoe_idle(slog: Log) -> bool:
    """确认没有用户正在使用的 CANoe；默认绝不关闭/修改用户的 CANoe 会话。

    用 :func:`canoe_parser._canoe_running` 探测（只查不启动，绝不会因
    探测拉起 CANoe）：正在运行时返回 False（调用方中止任务并提示用户
    先关闭）；没有运行中的 CANoe 时返回 True。
    """
    from services.canoe.canoe_parser import _canoe_running

    if _canoe_running():
        slog("!! 检测到 CANoe 正在运行：不关闭、不修改用户的 CANoe 会话，任务中止")
        return False
    slog("未发现正在运行的 CANoe，继续执行")
    return True



def _run_one_module(app, cfg, module_name, case_names, params, slog) -> ExecResult:
    """执行一个测试模块：与参考 run() 的一轮逐行对齐。

    结果收集必须在 stop_measurement 之前完成（COM 对象在 stop 后失效）。
    """
    slog(f"—— 模块 [{module_name}]：打开配置（{len(case_names)} 条勾选用例）")
    app.open(cfg, timeout=COM_TIMEOUT_S)
    app.start_measurement(timeout=COM_TIMEOUT_S)
    _set_env_vars(app, params, slog)  # 产品需求补充：计划环境变量（参考脚本没有）
    module_start = time.time()
    exec_args = f"module_name={module_name!r}, enable_test_cases={list(case_names)!r}"
    slog(f"调用 execute_test_module({exec_args})")
    ret = app.execute_test_module(
        module_name, enable_test_cases=[_case_pattern(n) for n in case_names]
    )
    module_elapsed = time.time() - module_start
    slog(f"execute_test_module 返回 {ret!r}，耗时 {module_elapsed:.1f}s")

    result = app.get_test_module_result(module_name)
    slog(
        f"get_test_module_result({module_name!r}) 返回 "
        f"{len(result.get('test_cases', []))} 条用例结果"
    )
    tc_dict = {
        tc["name"]: tc
        for tc in result.get("test_cases", [])
    }

    passed = failed = skipped = 0
    fail_names: list[str] = []
    failed_case_names: list[str] = []
    case_results: dict[str, str] = {}
    for tc_name, tc_info in tc_dict.items():
        verdict = tc_info.get("verdict", NOT_AVAILABLE)
        if verdict == NOT_AVAILABLE:
            skipped += 1  # 未勾选/未执行
            case_results[tc_name] = TestResult.SKIPPED.value
            continue
        if verdict == PASSED:
            passed += 1
            case_results[tc_name] = TestResult.PASSED.value
        else:
            failed += 1
            fail_names.append(f"{tc_name}({tc_info.get('verdict_name', 'Unknown')})")
            failed_case_names.append(tc_name)
            case_results[tc_name] = TestResult.FAILED.value

    missing = [n for n in case_names if n not in tc_dict]
    if missing:
        slog(
            f"!! 模块 [{module_name}] {len(missing)} 条勾选用例无结果"
            f"（只告警不计失败）: {missing}"
        )

    verdict_name = result.get("verdict_name", "Unknown")
    report = result.get("report", {}) or {}
    report_path = report.get("generated_full_name") or report.get("source_full_name") or ""
    if report_path:
        slog(f"模块 [{module_name}] 测试报告: {report_path}")

    # 停止测量并等待（参考 run() 收尾；等待可被取消打断）
    app.stop_measurement(timeout=COM_TIMEOUT_S)
    _interruptible_sleep(STOP_INTERVAL_S)

    message = (
        f"模块 {module_name}（判定 {verdict_name}）：通过 {passed} / 失败 {failed}"
        f" / 跳过(未勾选) {skipped}，耗时 {module_elapsed:.1f}s"
    )
    if fail_names:
        message += f"；失败用例: {', '.join(fail_names)}"
    slog(f"—— 模块 [{module_name}]：{message}")
    return ExecResult(
        ok=failed == 0 and passed > 0,
        passed=passed,
        failed=failed,
        skipped=skipped,
        total=passed + failed,
        message=message,
        report_path=report_path,
        html_report_path=report_path,
        test_report_path=report_path,
        failed_case_names=list(dict.fromkeys(failed_case_names)),
        case_results=case_results,
    )


def _case_pattern(name: str) -> str:
    """py_canoe 按 glob/正则匹配 enable_test_cases，用例名需转义后精确匹配（[ ] ( ) * 等字符会导致不命中）。"""
    return f"(?:^{re.escape(name)}$)"


def _plan_from_keys(keys, slog) -> dict[str, list[str]]:
    """从勾选用例 key 直接得到 {测试模块名: [用例名, ...]}。

    key 形如 ``模块名/…/用例名``：首段=测试模块名（module_name），
    末段=CANoe 用例名（enable_test_cases 的项），中间段是测试组。
    """
    plan: dict[str, list[str]] = {}
    for key in keys:
        parts = [p for p in str(key).split("/") if p]
        if len(parts) < 2:
            slog(f"!! 用例 key 无法解析出模块/用例名: {key}")
            continue
        plan.setdefault(parts[0], []).append(parts[-1])
    plan = dict(sorted(plan.items()))  # 模块按名字排序，保证执行顺序确定
    for module_name in plan:
        plan[module_name] = sorted(set(plan[module_name]))
        slog(
            f"测试模块 [{module_name}]：{len(plan[module_name])} 条勾选用例 "
            f"{plan[module_name]}"
        )
    return plan


# ---------------- 计划环境变量 / 容错调用 ----------------


def _set_env_vars(app, params, slog) -> None:
    """start_measurement 之后、execute 之前设置计划环境变量（pytest 选项不适用于 CANoe，忽略）。"""
    from models import ParamSource

    for p in params:
        if p.source != ParamSource.ENV:
            continue
        if not str(p.value).strip():
            slog(f"环境变量 {p.name} 值为空，跳过")
            continue
        slog(f"设置环境变量 {p.name} = {p.value!r}")
        try:
            app.set_environment_variable_value(p.name, p.value)
        except Exception as ex:
            logger.exception("设置环境变量 %s 失败", p.name)
            slog(f"!! 设置环境变量 {p.name} 失败: {type(ex).__name__}: {ex}")


def _interruptible_sleep(seconds: float) -> None:
    """可被取消打断的等待（stop_measurement 后的固定间隔）。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if run_control.is_cancelled():
            return
        time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))


def _safe_call(fn, *args, slog: Log | None = None) -> bool:
    """容错调用 py_canoe API（失败记日志含堆栈且不中断），返回是否成功。"""
    try:
        fn(*args)
        return True
    except Exception as ex:
        name = getattr(fn, "__name__", fn)
        logger.exception("py_canoe 调用 %s 失败", name)
        if slog:
            slog(f"（容错）{name} 失败: {type(ex).__name__}: {ex}")
        return False


# ---------------- 日志 ----------------


def _session_logger(task, plan_log: Log) -> tuple[Log, str]:
    """任务级 [CANOE] 日志：落到任务日志 + py_canoe 自身日志目录文件（统一由 app_log.task_log 写入）。"""
    log_dir = _canoe_log_dir(task)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_file = Path(log_dir) / f"session_{stamp}.log"
    log = app_log.task_log(plan_log, session_file)

    def tagged(line: str) -> None:
        log(f"{LOG_TAG} {line}")

    tagged(f"py_canoe 日志目录: {log_dir}")
    return tagged, str(session_file)


def _canoe_log_dir(task) -> str:
    """canoe 日志目录：锚定代码目录 data/ 下，不随启动 CWD 漂移。"""
    base = paths.DATA_DIR / "canoe_logs" / paths.safe_name(task.name)
    base.mkdir(parents=True, exist_ok=True)
    return str(base)
