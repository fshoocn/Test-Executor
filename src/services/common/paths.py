"""数据目录锚点：所有运行数据/日志统一落在 ``data/`` 下。

按代码位置（而非启动 CWD）定位：源码运行是 ``src/data``；PyInstaller
打包（flet pack）后锚定到 **exe 所在目录** 的 ``data``——冻结运行时
``__file__`` 指向临时解包目录（onefile）或 ``_internal``（onedir），
数据放那里会丢失或不可见。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def _anchor() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # src 根目录：向上找到包含 models 包的目录（与本文件在包内的深度无关）
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "models").is_dir():
            return parent
    return here.parents[2]


DATA_DIR = _anchor() / "data"


def safe_name(name: str) -> str:
    """把任务/计划名转成安全的目录/文件名片段。"""
    return re.sub(r"[^\w.-]+", "_", name) or "unnamed"
