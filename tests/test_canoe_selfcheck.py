"""CANoe 台架自检的测试（不启动 CANoe）。"""

import sys

from services.canoe.canoe_selfcheck import check_py_canoe, check_pywin32


def test_pywin32_missing_reports_failure(monkeypatch):
    monkeypatch.setitem(sys.modules, "win32com", None)
    monkeypatch.setitem(sys.modules, "win32com.client", None)
    result = check_pywin32()
    assert not result.ok
    assert "pywin32" in result.detail


def test_py_canoe_loads_vendored_copy():
    result = check_py_canoe()
    assert result.ok, result.detail
