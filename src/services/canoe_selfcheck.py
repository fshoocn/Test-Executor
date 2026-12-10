"""CANoe 台架自检：检查 Python、pywin32、py_canoe 与 CANoe COM 注册是否可用。

不会启动 CANoe（只检查注册表，不调用 Dispatch）。入口：``scripts/canoe_selfcheck.py``。
"""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path

from services import VENDOR_DIR

CANOE_PROGID = "CANoe.Application"


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def check_python() -> CheckResult:
    return CheckResult("Python", True, sys.version.split()[0])


def check_pywin32() -> CheckResult:
    try:
        importlib.import_module("win32com.client")
    except ImportError as ex:
        return CheckResult("pywin32", False, f"无法导入 win32com（{ex}），请执行 uv sync --locked 或 pip install pywin32")
    try:
        from importlib.metadata import version

        return CheckResult("pywin32", True, f"版本 {version('pywin32')}")
    except Exception:
        return CheckResult("pywin32", True, "已导入 win32com")


def check_py_canoe() -> CheckResult:
    try:
        py_canoe = importlib.import_module("py_canoe")
    except ImportError as ex:
        return CheckResult("py_canoe", False, f"无法导入 py_canoe（{ex}）")
    location = Path(py_canoe.__file__).resolve()
    if not location.is_relative_to(Path(VENDOR_DIR).resolve()):
        return CheckResult("py_canoe", False, f"未加载内置版本，实际路径：{location}")
    return CheckResult("py_canoe", True, f"内置版本，路径：{location.parent}")


def check_canoe_com() -> CheckResult:
    try:
        import winreg
    except ImportError:
        return CheckResult("CANoe COM", False, "非 Windows 环境，无法检查 COM 注册")
    try:
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, f"{CANOE_PROGID}\\CLSID")
    except OSError:
        return CheckResult("CANoe COM", False, f"未注册 {CANOE_PROGID}，请确认已安装 Vector CANoe")
    return CheckResult("CANoe COM", True, f"{CANOE_PROGID} 已注册，CLSID {clsid}")


def run_checks() -> list[CheckResult]:
    return [check_python(), check_pywin32(), check_py_canoe(), check_canoe_com()]


def main() -> int:
    results = run_checks()
    for r in results:
        print(f"[{'OK' if r.ok else 'FAIL'}] {r.name}: {r.detail}")
    return 0 if all(r.ok for r in results) else 1
