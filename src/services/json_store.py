"""通用 JSON 列表存档：为具 ``to_dict``/``from_dict`` 的实体提供统一的
增删改查 + 自动持久化接口。

新实体接入只需::

    _store = JsonListStore(STORE_FILE, MyEntity.from_dict)

即可复用持久化；测试可整体替换 ``_store`` 实例隔离数据。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from services import app_log

logger = app_log.get_logger(__name__)


class JsonListStore:
    """元素为实体对象的 JSON 数组存档（懒加载、损坏自恢复、原子写入）。

    所有读写在实例级锁内进行（执行线程与 UI 线程可能并发访问）；
    保存先写临时文件再 ``os.replace``，写入中途崩溃不会留下半截存档。
    """

    def __init__(self, file: Path, from_dict: Callable[[dict], Any]):
        self.file = Path(file)
        self._from_dict = from_dict
        self._items: list[Any] = []
        self._loaded = False
        self._lock = threading.RLock()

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
        tmp = self.file.with_name(self.file.name + ".tmp")
        tmp.write_text(
            json.dumps(
                [item.to_dict() for item in self._items], ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
        os.replace(tmp, self.file)  # 原子替换：崩溃时存档保持完整（最多丢最后一次写）

    def list(self) -> list[Any]:
        """全部元素（副本）。"""
        with self._lock:
            self._ensure_loaded()
            return list(self._items)

    def get(self, index: int) -> Any:
        with self._lock:
            self._ensure_loaded()
            return self._items[index]

    def add(self, item: Any) -> None:
        with self._lock:
            self._ensure_loaded()
            self._items.append(item)
            self._save()

    def update(self, index: int, item: Any) -> None:
        with self._lock:
            self._ensure_loaded()
            self._items[index] = item
            self._save()

    def delete(self, index: int) -> None:
        with self._lock:
            self._ensure_loaded()
            del self._items[index]
            self._save()
