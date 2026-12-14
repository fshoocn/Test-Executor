"""单实例锁的测试（后端用假实现 + 锁文件真实互斥，不依赖 pywin32）。"""

import pytest

from services import paths, single_instance


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    monkeypatch.setattr(single_instance, "_held", False)
    monkeypatch.setattr(single_instance, "_lock_handle", None)
    monkeypatch.setattr(single_instance, "_backend", "")
    yield


def test_acquire_is_idempotent_within_process(monkeypatch):
    """同进程重复 acquire 幂等（只探测一次后端）。"""
    calls = []

    def fake_mutex(name):
        calls.append(name)
        return True

    monkeypatch.setattr(single_instance, "_acquire_win32_mutex", fake_mutex)
    monkeypatch.setattr(single_instance, "_acquire_lockfile", lambda name: calls.append("lockfile"))

    single_instance.acquire("App")
    single_instance.acquire("App")
    assert calls == ["App"]


def test_second_instance_rejected(monkeypatch):
    """已有实例在线时拒绝第二个执行器，且不标记为已获取。"""
    def conflict(name):
        raise RuntimeError("已在运行")

    monkeypatch.setattr(single_instance, "_acquire_win32_mutex", conflict)

    with pytest.raises(RuntimeError, match="已在运行"):
        single_instance.acquire("App")
    assert single_instance._held is False


def test_lockfile_fallback_when_pywin32_missing(monkeypatch):
    """pywin32 不可用（互斥量后端返回 False）时降级为锁文件。"""
    monkeypatch.setattr(single_instance, "_acquire_win32_mutex", lambda name: False)
    used = []
    monkeypatch.setattr(single_instance, "_acquire_lockfile", lambda name: used.append(name))

    single_instance.acquire("App")
    assert used == ["App"]


def test_broken_lock_never_blocks_startup(monkeypatch):
    """锁机制自身出错：记录后放行，绝不阻塞应用启动。"""
    def broken(name):
        raise OSError("被安全软件拦截")

    monkeypatch.setattr(single_instance, "_acquire_win32_mutex", broken)

    single_instance.acquire("App")  # 不抛异常
    assert single_instance._held is True


def test_lockfile_backend_rejects_second_holder(tmp_path, monkeypatch):
    """锁文件后端真实互斥：第二个持有者被拒绝（进程退出自动释放，无陈旧锁）。"""
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)

    single_instance._acquire_lockfile("App")
    try:
        with pytest.raises(RuntimeError, match="已在运行"):
            single_instance._acquire_lockfile("App")
    finally:
        handle = single_instance._lock_handle
        single_instance._lock_handle = None
        handle.close()
