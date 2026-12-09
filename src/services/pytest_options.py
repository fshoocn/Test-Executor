"""pytest 自定义选项发现：解析脚本目录下 ``pytest --help`` 的 “Custom options” 段。

自定义选项由脚本的 conftest.py（pytest_addoption）声明，pytest 会在 help 中列出：

- ``  --nofarm              说明``       开关（store_true）
- ``  --project-name=PROJECT_NAME``      键值，无 choices
- ``  --car-model={N801A,N801AM}``       键值，choices 显示为 {A,B}
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from models import ParamKind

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
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--help"],
        cwd=str(folder),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        raise RuntimeError("pytest --help 执行失败：" + " / ".join(tail))
    return parse_help(proc.stdout)
