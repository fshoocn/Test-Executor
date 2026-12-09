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

全链路以 ``[CANOE]`` 打点；py_canoe 自身日志与会话日志写到
``data/canoe_logs/<任务名>/``（锚定代码目录 data/，不随启动 CWD 漂移）。
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from models import ExecResult
from services import app_log, paths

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
    from services.canoe_parser import create_canoe_session  # 延迟导入，避免非 CANoe 任务也加载 COM

    cfg = task.script_path
    slog = _session_logger(task, plan_log)
    slog(f"==== CANoe 任务开始：{task.name} ====")
    slog(f"配置文件: {cfg}")
    if not os.path.isfile(cfg):
        return ExecResult(ok=False, message=f"配置文件不存在: {cfg}")

    plan = _plan_from_keys(task.case_keys, slog)
    if not plan:
        return ExecResult(ok=False, message="勾选用例为空或无法从用例 key 解析出测试模块")

    log_dir = _canoe_log_dir(task)
    started = time.time()
    passed = failed = total = 0
    report_paths: list[str] = []
    fail_details: list[str] = []
    app = None
    try:
        _close_running_canoe(slog)
        app = create_canoe_session(log_dir)
        for module_name, case_names in plan.items():
            res = _run_one_module(app, cfg, module_name, case_names, params, slog)
            passed += res.passed
            failed += res.failed
            total += res.total
            if res.report_path:
                report_paths.append(res.report_path)
            if res.failed:
                fail_details.append(res.message)
        ok = failed == 0 and passed > 0
        message = f"通过 {passed} / 失败 {failed} / 参与用例 {total}"
        if fail_details:
            message += f"；失败明细: {'; '.join(fail_details)}"
        slog(f"==== CANoe 任务结束：{'通过' if ok else '失败'}（{message}）")
        return ExecResult(
            ok=ok, passed=passed, failed=failed, total=total,
            message=message,
            report_path="；".join(dict.fromkeys(report_paths)),
            log_dir=log_dir,
        )
    except Exception as ex:
        logger.exception("CANoe 任务执行异常")
        message = f"执行异常: {type(ex).__name__}: {ex}"
        slog(f"!! {message}")
        return ExecResult(
            ok=False, passed=passed, failed=failed, total=total,
            message=message,
            report_path="；".join(dict.fromkeys(report_paths)),
            log_dir=log_dir,
        )
    finally:
        # 任务结束必须完全放开 CANoe 控制器（退出 CANoe），否则后续 pytest 任务
        # 的 Open 会因 COM 口被占用而失败；下个 CANoe 任务需要时再重新打开。
        if app is not None:
            # 参考脚本不清理；UI 工具会反复运行，需防止勾选写回 cfg
            # py_canoe 的 CANoe 只有 quit() 没有 close()；且属性访问在 _safe_call
            # 求值参数时就会抛 AttributeError，接不住，故不可写 _safe_call(app.close, ...)
            _safe_call(app.set_configuration_modified, False, slog=slog)
            _quit_canoe(app, slog)
        slog(f"CANoe 任务耗时 {time.time() - started:.1f}s")


def _close_running_canoe(slog: Log) -> None:
    """任务开始前获取 CANoe 控制权并关闭所有工程：附着到正在运行的 CANoe 后退出，释放 COM 口。

    没有正在运行的 CANoe（attach 返回 False）时直接返回。附着失败的异常由 py_canoe 记录并返回 False。
    """
    from services.canoe_parser import create_canoe_session

    probe = create_canoe_session()
    if not probe.attach_to_active_application():
        slog("未发现正在运行的 CANoe，无需关闭")
        return
    slog("发现正在运行的 CANoe，退出以关闭所有工程并释放 COM 口")
    _quit_canoe(probe, slog)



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
    for tc_name, tc_info in tc_dict.items():
        verdict = tc_info.get("verdict", NOT_AVAILABLE)
        if verdict == NOT_AVAILABLE:
            skipped += 1  # 未勾选/未执行
            continue
        if verdict == PASSED:
            passed += 1
        else:
            failed += 1
            fail_names.append(f"{tc_name}({tc_info.get('verdict_name', 'Unknown')})")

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

    # 停止测量并等待（参考 run() 收尾）
    app.stop_measurement(timeout=COM_TIMEOUT_S)
    time.sleep(STOP_INTERVAL_S)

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
        total=passed + failed,
        message=message,
        report_path=report_path,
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


def _quit_canoe(app, slog: Log) -> None:
    """退出 CANoe（兼容不同 py_canoe 版本的 quit 签名：带/不带 timeout 参数）。"""
    try:
        app.quit(timeout=COM_TIMEOUT_S)
        return
    except TypeError:
        pass  # 旧版 quit() 不接受 timeout，回退裸调用
    except Exception as ex:
        logger.exception("quit(timeout) 失败")
        slog(f"（容错）quit 失败: {type(ex).__name__}: {ex}")
        return
    _safe_call(app.quit, slog=slog)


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


def _session_logger(task, plan_log: Log) -> Log:
    """任务级 [CANOE] 日志：落到任务日志 + py_canoe 自身日志目录文件（统一由 app_log.task_log 写入）。"""
    log_dir = _canoe_log_dir(task)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_file = Path(log_dir) / f"session_{stamp}.log"
    log = app_log.task_log(plan_log, session_file)

    def tagged(line: str) -> None:
        log(f"{LOG_TAG} {line}")

    tagged(f"py_canoe 日志目录: {log_dir}")
    return tagged


def _canoe_log_dir(task) -> str:
    """canoe 日志目录：锚定代码目录 data/ 下，不随启动 CWD 漂移。"""
    base = paths.DATA_DIR / "canoe_logs" / paths.safe_name(task.name)
    base.mkdir(parents=True, exist_ok=True)
    return str(base)
