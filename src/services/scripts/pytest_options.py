"""pytest 自定义选项发现：解析脚本目录下 ``pytest --help`` 的 “Custom options” 段。

自定义选项由脚本的 conftest.py（pytest_addoption）声明，pytest 会在 help 中列出：

- ``  --nofarm              说明``       开关（store_true）
- ``  --project-name=PROJECT_NAME``      键值，无 choices
- ``  --car-model={N801A,N801AM}``       键值，choices 显示为 {A,B}
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from models import ParamKind
from models.script import PytestOption  # noqa: F401  # 兼容旧导入路径（实体已移至 models）
from services.common import app_log, python_runtime

logger = app_log.get_logger(__name__)

_OPTION_LINE = re.compile(r"^  (--[\w-]+)(?:=(\{[^}]*\}|\S+))?(?:\s{2,}(.*))?$")
_CONTINUATION = re.compile(r"^\s{4,}(\S.*)$")
_CUSTOM_FORMAT_RE = re.compile(
    r"\{\{\s*([A-Za-z_]\w*)\s*:\s*([^{}]+?)\s*\}\}"
    r"|\{\s*([A-Za-z_]\w*)\s*:\s*([^{}]+?)\s*\}"
)
_PLAIN_VARIABLE_RE = re.compile(
    r"\{\{\s*([A-Za-z_]\w*)\s*\}\}|\{([A-Za-z_]\w*)\}"
)
_SHELL_VARIABLE_RE = re.compile(r"\$\{([A-Za-z_]\w*)\}")
_SHORT_VARIABLE_RE = re.compile(
    r"\$(date|time|datetime|timestamp|now|year|month|day|hour|minute|second|"
    r"iso_date|iso_time|iso_datetime|yyyymmdd|hhmmss)\b",
    re.IGNORECASE,
)


BUILTIN_PYTEST_OPTIONS: tuple[PytestOption, ...] = (
    PytestOption(
        name="--html",
        kind=ParamKind.VALUE,
        help="pytest-html HTML 报告路径（支持时间变量）",
    ),
    PytestOption(
        name="--self-contained-html",
        kind=ParamKind.FLAG,
        help="pytest-html 自包含 HTML（内嵌 CSS/JS）",
    ),
    PytestOption(name="-v", kind=ParamKind.FLAG, help="详细输出"),
    PytestOption(name="-q", kind=ParamKind.FLAG, help="精简输出"),
    PytestOption(name="-s", kind=ParamKind.FLAG, help="不捕获标准输出"),
    PytestOption(
        name="--tb",
        kind=ParamKind.VALUE,
        choices=["auto", "long", "short", "line", "native", "no"],
        help="失败信息格式",
    ),
    PytestOption(
        name="--capture",
        kind=ParamKind.VALUE,
        choices=["fd", "sys", "no", "tee-sys"],
        help="输出捕获方式",
    ),
    PytestOption(name="--maxfail", kind=ParamKind.VALUE, help="最多允许失败数"),
    PytestOption(name="--durations", kind=ParamKind.VALUE, help="显示最慢用例数量"),
    PytestOption(name="--lf", kind=ParamKind.FLAG, help="只运行上次失败用例"),
    PytestOption(name="--ff", kind=ParamKind.FLAG, help="失败用例优先运行"),
    PytestOption(name="--nf", kind=ParamKind.FLAG, help="新用例优先运行"),
    PytestOption(name="--collect-only", kind=ParamKind.FLAG, help="只收集用例不执行"),
    PytestOption(name="--disable-warnings", kind=ParamKind.FLAG, help="禁用警告摘要"),
)


def builtin_options() -> list[PytestOption]:
    """返回常用 pytest 内置选项副本，避免 UI 修改影响静态定义。"""
    return [
        PytestOption(
            name=option.name,
            kind=option.kind,
            choices=list(option.choices),
            help=option.help,
        )
        for option in BUILTIN_PYTEST_OPTIONS
    ]


def available_options(discovered: list[PytestOption] | None = None) -> list[PytestOption]:
    """合并常用内置选项与脚本自定义选项，同名时脚本声明覆盖内置说明。"""
    merged = {option.name: option for option in builtin_options()}
    for option in discovered or []:
        merged[option.name] = option
    return list(merged.values())


def grouped_options(
    discovered: list[PytestOption] | None = None,
) -> tuple[list[PytestOption], list[PytestOption]]:
    """按来源分组：返回（脚本自定义选项, pytest 内置选项），供 UI 分开展示。

    同名选项以脚本声明为准（与 :func:`available_options` 一致），内置
    组中不再重复出现。
    """
    custom = list(discovered or [])
    custom_names = {option.name for option in custom}
    builtin = [option for option in builtin_options() if option.name not in custom_names]
    return custom, builtin


def resolve_param_value(
    value: str,
    now: datetime | None = None,
    context: Mapping[str, object] | None = None,
) -> str:
    """展开 pytest 参数值中的时间/上下文变量。

    支持：

    - ``{date}`` / ``{{ date }}`` / ``%Y%m%d``；
    - ``{time}``、``{datetime}``、``{timestamp}``；
    - ``{task_name}``、``{script_name}``、``{plan_name}``、``{key}``；
    - ``{datetime:%Y%m%d_%H%M%S}`` 自定义格式。
    """
    if value is None:
        return ""
    text = str(value)
    run_at = now or datetime.now()

    variables: dict[str, str] = {
        "date": run_at.strftime("%Y%m%d"),
        "time": run_at.strftime("%H%M%S"),
        "datetime": run_at.strftime("%Y%m%d_%H%M%S"),
        "timestamp": run_at.strftime("%Y%m%d_%H%M%S"),
        "now": run_at.strftime("%Y-%m-%d %H:%M:%S"),
        "year": run_at.strftime("%Y"),
        "month": run_at.strftime("%m"),
        "day": run_at.strftime("%d"),
        "hour": run_at.strftime("%H"),
        "minute": run_at.strftime("%M"),
        "second": run_at.strftime("%S"),
        "iso_date": run_at.strftime("%Y-%m-%d"),
        "iso_time": run_at.strftime("%H-%M-%S"),
        "iso_datetime": run_at.strftime("%Y-%m-%d_%H-%M-%S"),
        "yyyymmdd": run_at.strftime("%Y%m%d"),
        "hhmmss": run_at.strftime("%H%M%S"),
        "yyyy": run_at.strftime("%Y"),
        "mm": run_at.strftime("%m"),
        "dd": run_at.strftime("%d"),
        "hh": run_at.strftime("%H"),
        "mi": run_at.strftime("%M"),
        "ss": run_at.strftime("%S"),
    }
    for name, raw in (context or {}).items():
        if raw is not None:
            variables[str(name).lower()] = str(raw)
    if "key" not in variables and "task_name" in variables:
        variables["key"] = variables["task_name"]

    def replace_custom(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(3)
        fmt = match.group(2) or match.group(4)
        name_key = (name or "").lower()
        if name_key in {
            "date",
            "time",
            "datetime",
            "timestamp",
            "now",
            "year",
            "month",
            "day",
            "hour",
            "minute",
            "second",
            "iso_date",
            "iso_time",
            "iso_datetime",
            "yyyymmdd",
            "hhmmss",
            "yyyy",
            "mm",
            "dd",
            "hh",
            "mi",
            "ss",
        }:
            try:
                return run_at.strftime((fmt or "").strip())
            except (KeyError, ValueError):
                return match.group(0)
        if name_key in variables:
            return variables[name_key]
        return match.group(0)

    def replace_plain(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        name_key = (name or "").lower()
        if name_key in variables:
            return variables[name_key]
        return match.group(0)

    def replace_shell(match: re.Match[str]) -> str:
        name_key = match.group(1).lower()
        return variables.get(name_key, match.group(0))

    def replace_short(match: re.Match[str]) -> str:
        name_key = match.group(1).lower()
        return variables.get(name_key, match.group(0))

    text = _CUSTOM_FORMAT_RE.sub(replace_custom, text)
    text = _SHELL_VARIABLE_RE.sub(replace_shell, text)
    text = _SHORT_VARIABLE_RE.sub(replace_short, text)
    text = _PLAIN_VARIABLE_RE.sub(replace_plain, text)
    try:
        return run_at.strftime(text)
    except (KeyError, ValueError):
        return text


def expand_time_variables(
    value: str,
    now: datetime | None = None,
    context: Mapping[str, object] | None = None,
) -> str:
    """``resolve_param_value`` 的便捷别名。"""
    return resolve_param_value(value, now=now, context=context)


def parse_help(text: str) -> list[PytestOption]:
    """解析 ``pytest --help`` 文本中 Custom options 段的选项。"""
    options: list[PytestOption] = []
    in_section = False
    current: PytestOption | None = None
    for line in text.splitlines():
        if not in_section:
            in_section = line.strip() == "Custom options:"
            continue
        if line.strip() and not line.startswith(" "):
            break  # 段落结束（下一个非缩进标题，如 [pytest] ini-options）
        match = _OPTION_LINE.match(line)
        if match:
            name, metavar, help_text = match.groups()
            current = PytestOption(
                name=name,
                kind=ParamKind.VALUE if metavar else ParamKind.FLAG,
                choices=_split_choices(metavar),
                help=(help_text or "").strip(),
            )
            options.append(current)
            continue
        cont = _CONTINUATION.match(line)
        if cont and current is not None:
            current.help = f"{current.help} {cont.group(1).strip()}".strip()
    return options


def _split_choices(metavar: str | None) -> list[str]:
    if metavar and metavar.startswith("{") and metavar.endswith("}"):
        return [c.strip() for c in metavar[1:-1].split(",") if c.strip()]
    return []


def discover(folder: Path | str, timeout: int = 120) -> list[PytestOption]:
    """在脚本文件夹中执行 ``pytest --help`` 并解析自定义选项。

    加载失败（如 conftest 导入异常）时抛出 RuntimeError，携带可操作的
    失败原因。注意 pytest 9 对 conftest 加载失败只发告警且返回码仍为 0，
    此时不得当作“无自定义选项”，必须显式报错。
    """
    python = python_runtime.pytest_python()
    env = python_runtime.subprocess_env(python)
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    logger.info("pytest --help（%s）：解释器 %s", folder, python)
    try:
        proc = subprocess.run(
            [python, "-m", "pytest", "--help"],
            cwd=str(folder),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("pytest --help 无法执行（解释器 %s，目录 %s）", python, folder)
        raise
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        logger.error("pytest --help 返回码 %s：%s", proc.returncode, " | ".join(tail))
        raise RuntimeError("pytest --help 执行失败：" + " / ".join(tail))
    if _CONFTEST_LOAD_FAILURE.search(proc.stdout or "") or _CONFTEST_LOAD_FAILURE.search(
        proc.stderr or ""
    ):
        raise RuntimeError(_conftest_load_error(folder, python, env, timeout))
    options = parse_help(proc.stdout)
    logger.info("pytest --help 解析出 %d 个自定义选项：%s", len(options), [o.name for o in options])
    if not options:
        logger.info("未找到 Custom options 段（conftest.py 可能未声明 pytest_addoption）：%s", folder)
    return options


_CONFTEST_LOAD_FAILURE = re.compile(r"could not load initial conftests", re.IGNORECASE)
_ROOT_CAUSE_LINE = re.compile(r"^[\w.]*(?:Error|Exception): .*$", re.MULTILINE)


def _conftest_load_error(folder: Path | str, python: str, env: dict, timeout: int) -> str:
    """conftest 加载失败时生成可操作的错误信息（尽力提取底层原因）。"""
    cause = ""
    try:
        proc = subprocess.run(
            [python, "-m", "pytest", "-W", "error::pytest.PytestConfigWarning", "--help"],
            cwd=str(folder),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        found = _ROOT_CAUSE_LINE.search(proc.stderr or "")
        if found:
            cause = found.group(0).strip()
    except Exception:
        logger.exception("提取 conftest 加载失败原因出错（%s）", folder)
    message = (
        "脚本 conftest.py 加载失败，无法解析 pytest 自定义选项"
        + (f"：{cause}" if cause else "")
        + "。请确认“Python 环境”所选解释器已安装脚本依赖，处理后重新解析"
    )
    logger.error("%s（%s，解释器 %s）", message, folder, python)
    return message
