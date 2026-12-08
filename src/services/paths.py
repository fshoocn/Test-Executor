"""数据目录锚点：所有运行数据/日志统一落在代码目录旁的 ``data/`` 下。

按代码位置（而非启动 CWD）定位，开发运行与打包运行都稳定：
开发下是 ``src/data``，打包后是应用根 ``app/data``。
"""

from __future__ import annotations

import re
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def safe_name(name: str) -> str:
    """把任务/计划名转成安全的目录/文件名片段。"""
    return re.sub(r"[^\w.-]+", "_", name) or "unnamed"
