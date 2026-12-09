"""通用 JSON 列表存档：为具 ``to_dict``/``from_dict`` 的实体提供统一的
增删改查 + 自动持久化接口。

新实体接入只需::

    _store = JsonListStore(STORE_FILE, MyEntity.from_dict)

即可复用持久化；测试可整体替换 ``_store`` 实例隔离数据。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from services import app_log

logger = app_log.get_logger(__name__)


class JsonListStore:
    """元素为实体对象的 JSON 数组存档（懒加载、损坏自恢复）。"""

    def __init__(self, file: Path, from_dict: Callable[[dict], Any]):
        self.file = Path(file)
        self._from_dict = from_dict
        self._items: list[Any] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.file.is_file():
            try:
                raw = json.loads(self.file.read_text(encoding="utf-8"))
                self._items[:] = [self._from_dict(d) for d in raw]
            except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
                # 存档损坏不阻塞启动，从空列表开始
                logger.exception("存档损坏，从空列表开始：%s", self.file)
                self._items.clear()

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(
            json.dumps(
                [item.to_dict() for item in self._items], ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )

    def list(self) -> list[Any]:
        """全部元素（副本）。"""
        self._ensure_loaded()
        return list(self._items)

    def get(self, index: int) -> Any:
        self._ensure_loaded()
        return self._items[index]

    def add(self, item: Any) -> None:
        self._ensure_loaded()
        self._items.append(item)
        self._save()

    def update(self, index: int, item: Any) -> None:
        self._ensure_loaded()
        self._items[index] = item
        self._save()

    def delete(self, index: int) -> None:
        self._ensure_loaded()
        del self._items[index]
        self._save()
