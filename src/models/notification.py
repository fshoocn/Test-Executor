"""通知渠道实体类：渠道配置（webhook 地址等）与消息模板。"""

from __future__ import annotations

from dataclasses import dataclass

# 渠道类型：飞书 Webhook 机器人（后续可扩展钉钉/企微/邮件等）
CHANNEL_FEISHU_WEBHOOK = "feishu_webhook"

DEFAULT_START_TEMPLATE = """\
【测试计划开始】{{ plan_name }}
执行ID：{{ run_id }}
开始时间：{{ started_at }}
任务数量：{{ task_count }}
{% if task_count > 0 %}执行任务：{% for t in tasks %}{{ t.name }}{% if not loop.last %}、{% endif %}{% endfor %}{% endif %}"""

# 测试计划汇总通知默认模板：演示 {{}} 插值、{% if %} 判断、{% for %} 循环
DEFAULT_PLAN_TEMPLATE = """\
【冒烟测试】{{ status_text }}｜{{ plan_name }}
测试时间：{{ started_at }}（耗时 {{ duration }} 秒）
用例统计：通过 {{ passed }} / 失败 {{ failed }} / 共 {{ total }}
{% if failed > 0 %}
{% for t in tasks %}{% if t.failed > 0 %}
❌ {{ t.name }}：失败 {{ t.failed }} 条，{{ t.message }}
{% endif %}{% endfor %}
{% else %}
全部任务执行正常。
{% endif %}"""

DEFAULT_TASK_TEMPLATE = """\
【测试任务】{{ status_text }}｜{{ task_name }}
所属计划：{{ plan_name }}
任务耗时：{{ duration }} 秒
用例统计：通过 {{ passed }} / 失败 {{ failed }} / 共 {{ total }}
{% if message %}任务说明：{{ message }}{% endif %}"""

@dataclass
class NotificationChannel:
    """通知渠道：名字、类型、webhook 地址、启用开关。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    name: str = ""
    channel_type: str = CHANNEL_FEISHU_WEBHOOK
    webhook_url: str = ""
    enabled: bool = True

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "channel_type": self.channel_type,
            "webhook_url": self.webhook_url,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> NotificationChannel:
        return cls(
            name=data.get("name", ""),
            channel_type=data.get("channel_type", CHANNEL_FEISHU_WEBHOOK),
            webhook_url=data.get("webhook_url", ""),
            enabled=bool(data.get("enabled", True)),
        )
