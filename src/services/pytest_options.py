"""pytest 自定义选项发现：解析脚本目录下 ``pytest --help`` 的 “Custom options” 段。

自定义选项由脚本的 conftest.py（pytest_addoption）声明，pytest 会在 help 中列出：

- ``  --nofarm              说明``       开关（store_true）
- ``  --project-name=PROJECT_NAME``      键值，无 choices
- ``  --car-model={N801A,N801AM}``       键值，choices 显示为 {A,B}
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from models import ParamKind
from services import app_log, python_runtime

logger = app_log.get_logger(__name__)

_OPTION_LINE = re.compile(r"^  (--[\w-]+)(?:=(\{[^}]*\}|\S+))?(?:\s{2,}(.*))?$")
_CONTINUATION = re.compile(r"^\s{4,}(\S.*)$")


@dataclass
class PytestOption:
    """从 help 解析出的自定义选项。"""

    name: str
    kind: ParamKind
    choices: list[str] = field(default_factory=list)
    help: str = ""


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

    加载失败（如 conftest 导入异常）时抛出 RuntimeError，携带输出末尾信息。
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
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("pytest --help 无法执行（解释器 %s，目录 %s）", python, folder)
        raise
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        logger.error("pytest --help 返回码 %s：%s", proc.returncode, " | ".join(tail))
        raise RuntimeError("pytest --help 执行失败：" + " / ".join(tail))
    options = parse_help(proc.stdout)
    logger.info("pytest --help 解析出 %d 个自定义选项：%s", len(options), [o.name for o in options])
    if not options:
        logger.info("未找到 Custom options 段（conftest.py 可能未声明 pytest_addoption）：%s", folder)
    return options
