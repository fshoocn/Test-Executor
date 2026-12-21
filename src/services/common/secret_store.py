"""敏感配置的本地加密存档（如飞书 webhook 地址）。

使用 Windows DPAPI（当前用户上下文）加密后落盘，密文带 ``dpapi:`` 前缀；
读取时透明解密。旧版明文存档（无前缀）原样返回，下次保存时自动升级为密文。
pywin32 不可用时（非 Windows / 未安装）降级为明文并记录日志。
"""

from __future__ import annotations

import base64

from services.common import app_log

logger = app_log.get_logger(__name__)

_PREFIX = "dpapi:"


def _win32crypt():
    try:
        import win32crypt
        return win32crypt
    except ImportError:
        return None


def protect(plain: str) -> str:
    """加密敏感字符串用于落盘；已是密文或为空时原样返回。"""
    if not plain or plain.startswith(_PREFIX):
        return plain
    win32crypt = _win32crypt()
    if win32crypt is None:
        logger.warning("pywin32 不可用，敏感配置将以明文保存")
        return plain
    try:
        blob = win32crypt.CryptProtectData(
            plain.encode("utf-8"), "TestExecutor", None, None, None, 0
        )
        return _PREFIX + base64.b64encode(blob).decode("ascii")
    except Exception:
        logger.exception("敏感配置加密失败，回退明文保存")
        return plain


def unprotect(stored: str) -> str:
    """解密落盘的敏感字符串；明文（无前缀）原样返回。

    解密失败（跨机器/跨用户拷贝、pywin32 不可用）返回空串并记录日志，
    避免把密文误当地址使用。
    """
    if not stored or not stored.startswith(_PREFIX):
        return stored
    win32crypt = _win32crypt()
    if win32crypt is None:
        logger.error("pywin32 不可用，无法解密敏感配置")
        return ""
    try:
        blob = base64.b64decode(stored[len(_PREFIX):])
        data = win32crypt.CryptUnprotectData(blob, None, None, None, 0)
        return data[1].decode("utf-8")
    except Exception:
        logger.exception("敏感配置解密失败（可能来自其他机器/用户），需要重新填写")
        return ""
