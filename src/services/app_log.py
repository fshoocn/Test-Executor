"""应用日志：解析/执行相关的 services 日志写入 data/logs/app.log（打包后无控制台，便于排查）。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from services import paths

LOG_FILE = paths.DATA_DIR / "logs" / "app.log"
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_TASK_LOGGER = "services.task"

Sink = Callable[[str], None]


def setup() -> None:
    """为 services 包配置文件日志（重复调用只生效一次）。"""
    logger = logging.getLogger("services")
    if any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        return
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def get_logger(name: str) -> logging.Logger:
    """服务模块的应用日志记录器（传入 ``__name__``）。"""
    return logging.getLogger(name)


def task_log(sink: Sink | None = None, file: Path | None = None) -> Sink:
    """任务执行日志：每行统一加时间戳，同时写入任务日志（sink，供 UI/运行记录）、
    可选的会话文件（file）以及应用日志文件。调用方只需传入行文本（含各自的标签）。
    """
    logger = get_logger(_TASK_LOGGER)

    def log(line: str) -> None:
        stamped = f"[{datetime.now():%H:%M:%S}] {line}"
        if sink is not None:
            sink(stamped)
        if file is not None:
            try:
                with open(file, "a", encoding="utf-8") as f:
                    f.write(stamped + "\n")
            except OSError:
                logger.exception("写入会话日志失败：%s", file)
        logger.info("%s", line)

    return log
