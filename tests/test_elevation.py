"""启动提权（elevation）的测试：提权重启的发起/失败路径与命令重建。"""

import subprocess
import sys

from services import elevation


def test_relaunch_elevated_rebuilds_command(monkeypatch):
    """源码运行：以当前解释器 + 完整启动参数 runas 重启。"""
    seen = {}
    monkeypatch.setattr(
        elevation,
        "_shell_runas",
        lambda exe, params, cwd: seen.update(exe=exe, params=params, cwd=cwd),
    )

    assert elevation.relaunch_elevated() is True
    assert seen["exe"] == sys.executable
    assert seen["params"] == subprocess.list2cmdline(list(sys.argv))


def test_relaunch_elevated_frozen_uses_exe_without_argv0(monkeypatch):
    """打包运行：重启 exe，参数不含 argv[0]（exe 路径不重复传入）。"""
    seen = {}
    monkeypatch.setattr(
        elevation, "_shell_runas", lambda exe, params, cwd: seen.update(params=params)
    )
    monkeypatch.setattr(sys, "frozen", True, raising=False)  # monkeypatch 会自动还原
    monkeypatch.setattr(sys, "argv", [r"C:\app\test_executor.exe", "--flag"])

    assert elevation.relaunch_elevated() is True
    assert seen["params"] == subprocess.list2cmdline(["--flag"])


def test_relaunch_elevated_returns_false_when_uac_declined(monkeypatch):
    """用户拒绝 UAC：返回 False，应用继续无管理员运行。"""
    def denied(exe, params, cwd):
        raise OSError("用户拒绝提权")

    monkeypatch.setattr(elevation, "_shell_runas", denied)
    assert elevation.relaunch_elevated() is False


def test_is_admin_returns_bool():
    assert isinstance(elevation.is_admin(), bool)
