"""原子文件写入：临时文件 + 替换，避免写入中途崩溃留下半截存档。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def write_text_atomic(path: Path, text: str) -> None:
    """原子写入文本文件（同目录临时文件 + ``os.replace``）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def write_json_atomic(path: Path, data: Any) -> None:
    """原子写入 JSON 文件（UTF-8、缩进 2）。"""
    write_text_atomic(
        path,
        json.dumps(data, ensure_ascii=False, indent=2),
    )
