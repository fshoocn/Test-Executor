"""pytest 运行所用的 Python 解释器。

打包运行时 ``sys.executable`` 指向应用自身（不是 Python 解释器），不能用它执行 ``-m pytest``。
解析顺序：应用内设置的路径 > 当前进程本身就是 python 解释器时使用它 > PATH 中的 python。
目标解释器需已安装 pytest 以及脚本依赖。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

from services.common import app_log, paths
from services.common.atomic_io import write_json_atomic

logger = app_log.get_logger(__name__)
SETTINGS_FILE = paths.DATA_DIR / "settings.json"
_PY_EXE = re.compile(r"^python[\d.]*w?(\.exe)?$", re.IGNORECASE)


def get_configured() -> str:
    """应用内设置的 Python 解释器路径（未设置返回空串）。"""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as ex:
        logger.warning("读取设置文件失败（%s）：%s", SETTINGS_FILE, ex)
        return ""
    return str(data.get("python_path", "") or "")


def _read_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_configured(path: str) -> None:
    """保存 Python 解释器路径；空串表示清除设置（恢复自动解析）。"""
    path = (path or "").strip()
    if path and not Path(path).is_file():
        raise ValueError(f"找不到 Python 解释器文件：{path}")
    settings = _read_settings()
    settings["python_path"] = path
    write_json_atomic(SETTINGS_FILE, settings)


def pytest_python() -> str:
    """返回用于执行 ``-m pytest`` 的解释器路径，无法解析时抛出 RuntimeError。"""
    configured = get_configured()
    if configured:
        logger.info("pytest 解释器（应用设置）：%s", configured)
        return configured
    if _PY_EXE.match(Path(sys.executable).name):
        logger.info("pytest 解释器（当前进程）：%s", sys.executable)
        return sys.executable
    found = shutil.which("python") or shutil.which("py")
    if found:
        logger.info("pytest 解释器（PATH）：%s（当前进程 %s 不是 python 解释器）", found, sys.executable)
        return found
    logger.error("无法解析 pytest 解释器：未设置路径，当前进程 %s 不是 python，PATH 中也没有 python/py", sys.executable)
    raise RuntimeError("未找到 Python 解释器：请在“计划”页的“Python 环境”中设置（需已安装 pytest）")


def subprocess_env(python: str) -> dict[str, str]:
    """子进程环境变量：使用外部解释器时去掉应用自身的 PYTHONHOME/PYTHONPATH。"""
    env = dict(os.environ)
    if python != sys.executable:
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
    return env
