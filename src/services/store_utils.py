"""存储层公共校验：唯一名称检查。"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def ensure_unique_name(
    items: Iterable[Any],
    name: str,
    exclude_index: int | None,
    label: str,
    reason: str,
) -> None:
    """名称查重；重名抛 :class:`ValueError`。"""
    for index, item in enumerate(items):
        if index != exclude_index and item.name == name:
            raise ValueError(f"{label}已存在：{name}（{label}必须唯一，{reason}）")
