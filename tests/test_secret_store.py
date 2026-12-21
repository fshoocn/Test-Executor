"""敏感配置加密存档（DPAPI）的测试。"""

import pytest

from services.common import secret_store


def test_plaintext_passthrough_without_dpapi(monkeypatch):
    """pywin32 不可用时降级明文；旧版明文存档读取兼容。"""
    monkeypatch.setattr(secret_store, "_win32crypt", lambda: None)
    assert secret_store.protect("https://hook") == "https://hook"
    assert secret_store.unprotect("https://hook") == "https://hook"
    assert secret_store.unprotect("dpapi:xxxx") == ""  # 无法解密时不返回密文


def test_protect_skips_empty_and_ciphertext(monkeypatch):
    monkeypatch.setattr(secret_store, "_win32crypt", lambda: None)
    assert secret_store.protect("") == ""
    assert secret_store.protect("dpapi:already") == "dpapi:already"


def test_dpapi_round_trip():
    if secret_store._win32crypt() is None:
        pytest.skip("pywin32 不可用")
    stored = secret_store.protect("https://open.feishu.cn/hook/abc")
    assert stored.startswith("dpapi:")
    assert "hook/abc" not in stored  # 明文不落盘
    assert secret_store.unprotect(stored) == "https://open.feishu.cn/hook/abc"
