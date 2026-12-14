"""启动提权：测试执行器启动时获取管理员权限（一次 UAC 授权）。

提权后所有 python 子进程（pytest 任务）继承管理员身份执行，测试过程
（可能无人值守）中不再弹出任何授权框。以管理员身份启动的实例直接放行；
未提权的实例通过 ShellExecuteEx(runas) 重启自身，用户在启动时的 UAC
弹窗中授权一次即可。用户拒绝授权时返回 False，应用继续无管理员运行
（需要管理员的用例会被跳过）。
"""

from __future__ import annotations

import os
import subprocess
import sys

from services import app_log

logger = app_log.get_logger(__name__)


def is_admin() -> bool:
    """当前进程是否拥有管理员权限（Windows UAC）；非 Windows/检测失败按有权限处理。"""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def relaunch_elevated() -> bool:
    """以管理员权限重启本应用（弹一次 UAC），返回是否成功发起。

    重建当前启动命令：打包版直接重启 exe；源码运行重启
    ``python <启动参数>``。用户拒绝 UAC 或平台不支持时返回 False。
    """
    exe = sys.executable
    args = list(sys.argv[1:]) if getattr(sys, "frozen", False) else list(sys.argv)
    try:
        _shell_runas(exe, subprocess.list2cmdline(args), os.getcwd())
        logger.info("已发起提权重启：%s %s", exe, subprocess.list2cmdline(args))
        return True
    except Exception:
        logger.exception("提权重启失败（UAC 被拒绝或不可用）")
        return False


def _shell_runas(exe: str, params: str, cwd: str) -> None:
    """以 runas 启动进程（UAC 授权由用户在弹窗中完成）。"""
    import win32com.shell.shell as shell
    import win32com.shell.shellcon as shellcon

    shell.ShellExecuteEx(
        fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
        hwnd=0,
        lpVerb="runas",
        lpFile=exe,
        lpParameters=params,
        lpDirectory=cwd,
        nShow=1,
    )
