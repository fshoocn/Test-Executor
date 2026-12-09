"""通知接口：渠道发送的统一抽象 + 飞书 Webhook 机器人实现。

所有通知渠道实现 :class:`Notifier` 接口（``send``），由
:mod:`services.notify_service` 按渠道配置分发。首个实现为
:class:`FeishuWebhookNotifier`（飞书群自定义机器人 Webhook）。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Protocol, runtime_checkable

from models import NotificationChannel

__all__ = ["Notifier", "NotifyError", "FeishuWebhookNotifier", "create_notifier"]

# 发送超时（秒）；webhook 类渠道应在数秒内响应
SEND_TIMEOUT_S = 10


class NotifyError(Exception):
    """通知发送失败（网络错误 / 渠道返回错误 / 配置不合法）。"""


@runtime_checkable
class Notifier(Protocol):
    """通知渠道接口：把渲染好的文本消息推送到具体渠道。"""

    def send(self, channel: NotificationChannel, text: str) -> None:
        """发送文本消息，失败抛出 :class:`NotifyError`。"""
        ...


class FeishuWebhookNotifier:
    """飞书群自定义机器人（Webhook）。

    消息体为飞书文本消息格式::

        {"msg_type": "text", "content": {"text": "<渲染后的通知文本>"}}

    飞书应答 ``{"code": 0, ...}`` 表示成功（旧版为 ``StatusCode: 0``），
    其余情况按失败处理并抛出 :class:`NotifyError`。
    """

    def send(self, channel: NotificationChannel, text: str) -> None:
        url = (channel.webhook_url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise NotifyError("飞书 Webhook 地址无效（应以 http(s):// 开头）")
        payload = json.dumps(
            {"msg_type": "text", "content": {"text": text}}, ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=SEND_TIMEOUT_S) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as ex:
            raise NotifyError(f"飞书接口返回 HTTP {ex.code}") from ex
        except (urllib.error.URLError, TimeoutError, OSError) as ex:
            raise NotifyError(f"网络错误: {ex}") from ex

        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            # 非 JSON 应答但 HTTP 成功：部分网关如此，不做二次校验
            return
        code = data.get("code", data.get("StatusCode"))
        if code not in (0, None):
            msg = data.get("msg") or data.get("StatusMessage") or body
            raise NotifyError(f"飞书返回错误 code={code}: {msg}")


# 渠道类型 → 实现的注册表（新渠道在此登记）
_FACTORIES = {
    "feishu_webhook": FeishuWebhookNotifier,
}


def create_notifier(channel: NotificationChannel) -> Notifier:
    """按渠道类型创建通知实现，未知类型抛 :class:`NotifyError`。"""
    factory = _FACTORIES.get(channel.channel_type)
    if factory is None:
        raise NotifyError(f"未知的通知渠道类型: {channel.channel_type!r}")
    return factory()
