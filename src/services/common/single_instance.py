"""应用单实例锁：同一台机器只允许一个执行器在线。

多开会争用 CANoe COM 口与 ``data/`` 数据文件（存档互相覆盖），必须拒绝
第二个实例。获取顺序：

1. Windows 命名互斥量（进程退出自动释放，无残留锁）——需要完整 pywin32；
2. pywin32 不可用/不完整时退化为锁文件（Windows 用 msvcrt、POSIX 用
   flock），锁同样随进程退出释放。

同进程内重复 :func:`acquire` 幂等。检测到其它实例在线时抛
:class:`RuntimeError`；锁机制自身出错（如安全软件拦截、依赖残缺）时
记录日志后放行，绝不阻塞应用启动。
"""

from __future__ import annotations

import sys

from services.common import app_log

logger = app_log.get_logger(__name__)

APP_NAME = "TestExecutor"

_held = False
_lock_handle = None  # 锁文件句柄（保持存活，锁随进程退出释放）
_mutex_handle = None  # 命名互斥量句柄（必须保持存活，否则互斥量被释放）
_backend = ""


def acquire(app_name: str = APP_NAME) -> None:
    """获取单实例锁；确认已有其它实例在线时抛 :class:`RuntimeError`。"""
    global _held
    if _held:
        return
    try:
        if not _acquire_win32_mutex(app_name):
            _acquire_lockfile(app_name)
    except RuntimeError:
        raise  # 确有其它实例在线：如实拒绝
    except Exception:
        # 锁机制自身出错（依赖残缺/被拦截）：记日志放行，不阻塞启动
        logger.exception("单实例锁获取异常，跳过单实例保护")
        _held = True
        return
    _held = True
    logger.info("单实例锁已获取（%s，backend=%s）", app_name, _backend)


def _acquire_win32_mutex(app_name: str) -> bool:
    """Windows 命名互斥量；pywin32 不可用/不完整时返回 False（改用锁文件）。"""
    global _backend, _mutex_handle
    try:
        import win32api
        import win32event
        import winerror
    except ImportError:
        logger.info("pywin32 不可用，单实例锁改用锁文件实现")
        return False

    already_exists = getattr(winerror, "ERROR_ALREADY_EXISTS", 183)
    handle = win32event.CreateMutex(None, False, f"{app_name}_SingleInstance")
    if win32api.GetLastError() == already_exists:
        raise RuntimeError(_conflict_message(app_name))
    _mutex_handle = handle  # 保持句柄存活，否则互斥量随句柄回收被释放
    _backend = "win32-mutex"
    return True


def _acquire_lockfile(app_name: str) -> None:
    """锁文件回退（pywin32 不可用 / 非 Windows）：锁随进程退出自动释放。"""
    global _lock_handle, _backend
    from services.common import paths

    lock_file = paths.DATA_DIR / ".instance.lock"
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_file, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError(_conflict_message(app_name)) from None
    _lock_handle = handle  # 保持文件句柄存活，锁随进程退出释放
    _backend = "lockfile"


def _conflict_message(app_name: str) -> str:
    return (
        f"{app_name} 已在运行：只允许同时运行一个执行器实例"
        "（多开会争用 CANoe 控制权与数据文件）。请先关闭已打开的窗口。"
    )
