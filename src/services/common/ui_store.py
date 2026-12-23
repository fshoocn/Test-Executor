"""UI 偏好持久化：对话框手动调整后的尺寸（``data/ui.json``，跨会话记住）。"""

from __future__ import annotations

import json

from services.common.atomic_io import write_json_atomic
from services.common.paths import DATA_DIR

STORE_FILE = DATA_DIR / "ui.json"


def get_dialog_size(key: str) -> tuple[int, int] | None:
    """返回记住的对话框尺寸 ``(宽, 高)``；无记录/存档损坏时返回 ``None``。"""
    try:
        raw = json.loads(STORE_FILE.read_text(encoding="utf-8"))
        entry = raw.get("dialog_sizes", {}).get(key)
        return int(entry["width"]), int(entry["height"])
    except (OSError, ValueError, TypeError, KeyError):
        return None


def set_dialog_size(key: str, width: int, height: int) -> None:
    """记录对话框尺寸（原子写盘，损坏存档从空开始重建）。"""
    try:
        raw = json.loads(STORE_FILE.read_text(encoding="utf-8"))
        sizes = raw.get("dialog_sizes", {})
        if not isinstance(sizes, dict):
            sizes = {}
    except (OSError, ValueError, TypeError):
        sizes = {}
    sizes[key] = {"width": int(width), "height": int(height)}
    write_json_atomic(STORE_FILE, {"dialog_sizes": sizes})
