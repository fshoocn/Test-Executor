"""任务执行器扩展接口。

新脚本类型只需实现 :class:`TaskExecutor` 并 :func:`register`，
即可接入计划执行流程（顺序编排/失败策略/结果收集由 plan_runner 统一处理）。

内置执行器：

- :class:`PytestExecutor`：pytest 文件夹脚本（子进程 + 环境变量/命令行选项 + JUnit 报告 + 输出日志留档）；
- :class:`CanoeExecutor`：CANoe ``.cfg`` 工程（委托 services.canoe_runner，
  执行流程对齐参考脚本 DA804_APP_UWB_NBU_Smoke_Test.py，仅使用环境变量参数）。
"""

from __future__ import annotations

import queue
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Protocol

from models import (
    CaseMode,
    CaseSet,
    ExecResult,
    ParamKind,
    ParamSource,
    Task,
    TaskParam,
    TestResult,
)
from services.common import app_log, paths, python_runtime
from services.run import run_control
from services.scripts import pytest_options

logger = app_log.get_logger(__name__)


class TaskExecutor(Protocol):
    """任务执行器接口。"""

    kind: str

    def supports(self, task: Task) -> bool:
        """判断本执行器是否支持该任务（按脚本路径/类型识别）。"""
        ...

    def run(self, task: Task, params: list[TaskParam], log) -> ExecResult:
        """执行任务，返回 ExecResult（成败/计数/说明 + 报告与日志产物路径）。"""
        ...


_registry: list = []


def register(executor) -> None:
    """注册执行器（按注册顺序匹配）。"""
    _registry.append(executor)


def find_executor(task: Task):
    """按 supports() 找到该任务的执行器，找不到返回 None。"""
    for executor in _registry:
        if executor.supports(task):
            return executor
    return None


def _is_admin() -> bool:
    """当前进程是否拥有管理员权限（Windows UAC）；非 Windows/检测失败按有权限处理。"""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


class PytestExecutor:
    """pytest 任务：子进程运行 pytest，JUnit XML 收集结果并留档产物。"""

    kind = "pytest"

    def supports(self, task: Task) -> bool:
        path = (task.script_path or "").strip()
        return bool(path) and Path(path).suffix.lower() != ".cfg"

    def run(self, task, params, log) -> ExecResult:
        raw_path = (task.script_path or "").strip()
        log(f"[PYTEST] ==== pytest 任务开始：{task.name} ====")
        if not raw_path:
            log("[PYTEST] !! 任务未关联脚本路径")
            return ExecResult(ok=False, message="任务未关联脚本路径")
        folder = Path(raw_path)
        if not folder.is_dir():
            log(f"[PYTEST] !! 脚本文件夹不存在：{folder}")
            return ExecResult(ok=False, message=f"脚本文件夹不存在：{folder}")
        elevated = not _is_admin()
        if elevated:
            log("[PYTEST] !! 当前进程无管理员权限（启动时未授予）：需要管理员的用例会被跳过")

        node_ids: list[str] = []
        if task.case_mode == CaseMode.ALL:
            log("[PYTEST] 全部用例模式：执行脚本文件夹下的全部用例")
        elif task.case_keys:
            mapping = self._node_id_map(folder)
            for key in task.case_keys:
                node_id = mapping.get(key)
                if node_id:
                    node_ids.append(node_id)
                else:
                    log(f"[PYTEST] !! 未匹配到用例 {key}（脚本内容可能已变化）")
            log(f"[PYTEST] 用例映射：匹配 {len(node_ids)}/{len(task.case_keys)} 条")
            if not node_ids:
                log("[PYTEST] !! 筛选的用例均未匹配，任务无法执行")
                return ExecResult(ok=False, message="筛选的用例均未匹配")
        else:
            log("[PYTEST] !! 任务为筛选用例模式但未选择任何用例，任务无法执行")
            return ExecResult(ok=False, message="任务未选择任何用例")

        try:
            python = python_runtime.pytest_python()
        except RuntimeError as ex:
            log(f"[PYTEST] !! {ex}")
            return ExecResult(ok=False, message=str(ex))

        env = python_runtime.subprocess_env(python)
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")  # 与 pytest_options 一致：子进程输出按 UTF-8 解码
        run_at = datetime.now()
        param_context = {
            "task_name": task.name,
            "key": paths.safe_name(task.name),
            "script_name": folder.name,
        }
        for p in params:
            if p.source == ParamSource.ENV and p.name and p.value != "":
                resolved_value = pytest_options.resolve_param_value(
                    p.value,
                    now=run_at,
                    context=param_context,
                )
                env[p.name] = resolved_value  # 计划内填写的环境变量注入执行进程
                log(f"[PYTEST] 注入环境变量 {p.name}={resolved_value!r}")
        option_args = self._option_args(
            params,
            log,
            folder=folder,
            run_at=run_at,
            task=task,
        )

        # 产物留档：junit 报告 + pytest 输出（data/task_artifacts 下，锚定代码目录）
        stamp = run_at.strftime("%Y%m%d_%H%M%S")
        art_dir = (
            paths.DATA_DIR
            / "task_artifacts"
            / f"pytest_{paths.safe_name(task.name)}_{stamp}"
        )
        art_dir.mkdir(parents=True, exist_ok=True)
        xml_path = art_dir / "junit.xml"
        output_path = art_dir / "output.log"
        log(f"[PYTEST] 产物目录: {art_dir}")

        cmd = [
            python,
            "-m",
            "pytest",
            *option_args,
            *(node_ids or ["."]),
            f"--junitxml={xml_path}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ]
        log(f"[PYTEST] 运行 pytest（{folder}），共 {len(node_ids) or '全部'} 个用例目标")
        log(f"[PYTEST] 执行命令: {subprocess.list2cmdline(cmd)}")
        timeout_s = task.effective_timeout_s
        if timeout_s > 0:
            log(f"[PYTEST] 执行超时限制: {timeout_s} 秒（任务设置）")
        else:
            log("[PYTEST] 执行超时限制: 不限制（留空）")
        returncode, stop_reason = self._run_child(
            cmd, folder, env, output_path, log, timeout_s
        )

        (
            total,
            passed,
            failed,
            skipped,
            failed_case_names,
            case_results,
        ) = self._parse_junit_details(xml_path)
        html_report_path = self._html_report_path(option_args, folder)
        test_report_path = html_report_path
        if stop_reason:
            log(f"[PYTEST] !! {stop_reason}")
            return ExecResult(
                ok=False,
                passed=passed,
                failed=failed,
                skipped=skipped,
                total=total,
                message=stop_reason,
                report_path=str(xml_path),
                log_dir=str(art_dir),
                log_file=str(output_path),
                junit_report_path=str(xml_path),
                html_report_path=html_report_path,
                test_report_path=test_report_path,
                failed_case_names=failed_case_names,
                case_results=case_results,
            )
        ok = returncode == 0 and passed > 0  # 与 CANoe 口径一致：无失败且至少 1 条实际通过
        message = ""
        if returncode == 0 and passed == 0:
            if skipped > 0:
                message = f"无用例实际执行（{skipped} 条全部被跳过，常见原因：权限不足/条件不满足）"
            else:
                message = "无用例实际执行（未运行任何用例）"
        log(
            f"[PYTEST] ==== pytest 任务结束：{'通过' if ok else '失败'}"
            f"（用例 通过{passed} / 失败{failed} / 跳过{skipped} / 共{total}）===="
        )
        return ExecResult(
            ok=ok,
            passed=passed,
            failed=failed,
            skipped=skipped,
            total=total,
            message=message,
            report_path=str(xml_path),
            log_dir=str(art_dir),
            log_file=str(output_path),
            junit_report_path=str(xml_path),
            html_report_path=html_report_path,
            test_report_path=test_report_path,
            failed_case_names=failed_case_names,
            case_results=case_results,
        )

    def _run_child(self, cmd, folder, env, output_path, log, timeout_s):
        """直接以当前权限运行子进程（管道实时输出 + 超时/取消）。

        ``CREATE_NO_WINDOW``：不为子进程弹出控制台窗口（打包版无控制台，
        否则每次执行 pytest 都会闪出 cmd 窗口）。
        """
        proc = subprocess.Popen(
            cmd,
            cwd=str(folder),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert proc.stdout is not None
        stop_reason = self._pump_output(proc, output_path, log, timeout_s)
        return proc.returncode, stop_reason

    def _pump_output(self, proc, output_path: Path, log, timeout_s: int) -> str:
        """持续读取子进程输出并监视超时/取消，返回停止原因（空串=正常结束）。

        输出经后台线程入队，主循环以 0.5s 粒度轮询，保证用例无输出
        （挂起）时也能响应超时与取消；触发后强制终止 pytest 进程。
        """
        line_q: queue.Queue = queue.Queue()

        def _reader() -> None:
            for raw in proc.stdout:
                line_q.put(raw)
            line_q.put(None)  # 结束哨兵

        threading.Thread(target=_reader, daemon=True).start()
        deadline = time.monotonic() + timeout_s if timeout_s > 0 else None
        stop_reason = ""
        with open(output_path, "w", encoding="utf-8") as f_out:
            while True:
                if run_control.is_cancelled():
                    stop_reason = "任务已取消，已终止 pytest 进程"
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    stop_reason = f"任务超时（限制 {timeout_s} 秒），已终止 pytest 进程"
                    break
                try:
                    line = line_q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if line is None:
                    break
                line = line.rstrip()
                if line:
                    log(f"  | {line}")
                    f_out.write(line + "\n")
        if stop_reason:
            self._terminate(proc, log)
        proc.wait()
        return stop_reason

    def _terminate(self, proc, log) -> None:
        """强制终止 pytest 子进程（先 terminate，5 秒后仍存活则 kill）。"""
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            log("[PYTEST] terminate 超时，强制结束进程")
            proc.kill()
            proc.wait()

    def _option_args(
        self,
        params,
        log,
        folder: Path | None = None,
        run_at: datetime | None = None,
        task: Task | None = None,
    ) -> list[str]:
        """pytest 选项参数：开关为 true 时追加 ``--name``，键值非空时追加 ``--name=value``。"""
        args: list[str] = []
        context = {
            "task_name": task.name if task is not None else "",
            "key": paths.safe_name(task.name) if task is not None else "",
            "script_name": folder.name if folder is not None else "",
        }
        for p in params:
            if p.source != ParamSource.OPTION or not p.name:
                continue
            if p.kind == ParamKind.FLAG:
                if p.value.strip().lower() != "true":
                    continue
                args.append(p.name)
            else:
                if p.value == "":
                    continue
                resolved = pytest_options.resolve_param_value(
                    p.value,
                    now=run_at,
                    context=context,
                )
                if p.name == "--html" and folder is not None:
                    html_path = Path(resolved)
                    target_path = html_path if html_path.is_absolute() else folder / html_path
                    try:
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                    except OSError as ex:
                        log(f"[PYTEST] !! 创建 HTML 报告目录失败：{ex}")
                args.append(f"{p.name}={resolved}")
            log(f"[PYTEST] 追加选项 {args[-1]}")
        return args

    def _node_id_map(self, folder: Path) -> dict[str, str]:
        """把脚本的用例 key（文件/类/用例名）映射为 pytest node id。"""
        from services.scripts import pytest_parser

        script = pytest_parser.parse_pytest_folder(folder)
        mapping: dict[str, str] = {}

        def walk(cases, parts: list[str]) -> None:
            for case in cases:
                if isinstance(case, CaseSet):
                    walk(case.cases, [*parts, case.title or case.name])
                else:
                    key_parts = [*parts, case.name]
                    mapping["/".join(key_parts)] = "::".join(key_parts)

        walk(script.cases, [])
        return mapping

    def _html_report_path(self, option_args: list[str], folder: Path) -> str:
        """从已解析的 pytest 参数中提取用户生成的 HTML 报告路径。"""
        for arg in option_args:
            if not arg.startswith("--html="):
                continue
            raw_path = arg.split("=", 1)[1].strip()
            if not raw_path:
                continue
            path = Path(raw_path)
            return str(path if path.is_absolute() else folder / path)
        return ""

    def _parse_junit(self, xml_path: Path) -> tuple[int, int, int, int, list[str]]:
        """解析 JUnit XML，返回（总数, 通过数, 失败数, 跳过数, 失败用例名）。

        失败 = failures + errors（setup 错误也计入）；跳过不计入通过。
        """
        total, passed, failed, skipped, failed_case_names, _ = self._parse_junit_details(xml_path)
        return total, passed, failed, skipped, failed_case_names

    def _parse_junit_details(
        self, xml_path: Path
    ) -> tuple[int, int, int, int, list[str], dict[str, str]]:
        """解析 JUnit XML，额外返回单条用例结果（用例名 → passed/failed/skipped）。"""
        try:
            root = ET.parse(xml_path).getroot()
            suite = root
            if suite.tag == "testsuites" and len(suite):
                suite = suite[0]
            total = int(suite.get("tests", 0))
            failed = int(suite.get("failures", 0)) + int(suite.get("errors", 0))
            skipped = int(suite.get("skipped", 0))
            failed_case_names: list[str] = []
            case_results: dict[str, str] = {}
            for testcase in root.iter("testcase"):
                classname = (testcase.get("classname") or "").strip()
                name = (testcase.get("name") or "").strip()
                display_name = f"{classname}::{name}" if classname and name else (name or classname)
                has_failure = (
                    testcase.find("failure") is not None or testcase.find("error") is not None
                )
                is_skipped = testcase.find("skipped") is not None
                if has_failure:
                    status = TestResult.FAILED.value
                elif is_skipped:
                    status = TestResult.SKIPPED.value
                else:
                    status = TestResult.PASSED.value
                if display_name:
                    case_results[display_name] = status
                if has_failure and display_name:
                    failed_case_names.append(display_name)
            if total == 0:
                total = sum(1 for _ in root.iter("testcase"))
            passed = max(0, total - failed - skipped)
            return total, passed, failed, skipped, failed_case_names, case_results
        except (ET.ParseError, OSError, ValueError):
            logger.exception("解析 JUnit 报告失败，用例统计记为 0：%s", xml_path)
            return 0, 0, 0, 0, [], {}


class CanoeExecutor:
    """CANoe 任务：委托 services.canoe_runner（流程对齐参考脚本，py-canoe API）。"""

    kind = "canoe"

    def supports(self, task: Task) -> bool:
        path = (task.script_path or "").strip()
        return bool(path) and Path(path).suffix.lower() == ".cfg"

    def run(self, task, params, log) -> ExecResult:
        from services.canoe import canoe_runner
        from services.scripts import script_store
        from services.tasks import task_cases

        if task.case_mode == CaseMode.ALL:
            script = (
                script_store.find_script_by_id(task.script_id)
                if task.script_id
                else None
            )
            if script is None:
                message = "任务为全部用例模式，但未找到关联脚本"
                log(f"!! {message}")
                return ExecResult(ok=False, message=message)
            keys = task_cases.script_case_keys(script)
            if not keys:
                message = "任务为全部用例模式，但关联脚本当前没有用例"
                log(f"!! {message}")
                return ExecResult(ok=False, message=message)
            task = replace(task, case_keys=keys, case_mode=CaseMode.SELECTED)
        return canoe_runner.run_canoe_task(task, params, log)


register(CanoeExecutor())
register(PytestExecutor())
