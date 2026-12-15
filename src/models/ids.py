"""实体稳定标识生成。"""

from __future__ import annotations

import uuid


def new_id() -> str:
    """生成实体唯一标识（与名称/列表索引解耦）。"""
    return uuid.uuid4().hex
