"""通知渠道实体类：渠道配置（webhook 地址等）与消息模板。"""

from __future__ import annotations

from dataclasses import dataclass, field

from .ids import new_id

# 渠道类型：飞书 Webhook 机器人（后续可扩展钉钉/企微/邮件等）
CHANNEL_FEISHU_WEBHOOK = "feishu_webhook"

DEFAULT_START_TEMPLATE = """\
【测试计划开始】
计划名称：{{ plan_name }}
计划ID：{{ run_id }}
开始时间：{{ started_at }}
任务数量：{{ task_count }}
执行进度：{{ completed_tasks }}/{{ task_count }}

任务清单：
{% for t in tasks %}{{ loop.index }}. {{ t.name }} ｜ 状态：{{ t.status_text }}
{% empty %}（无任务）{% endfor %}"""

# 测试计划汇总通知默认模板：清晰展示任务与用例统计及失败用例明细。
DEFAULT_PLAN_TEMPLATE = """\
【测试计划结束】
计划名称：{{ plan_name }}
计划ID：{{ run_id }}
开始时间：{{ started_at }}
结束时间：{{ finished_at }}
总执行时长：{{ duration }} 秒
参与用例：{{ total }} ｜ 通过：{{ passed }} ｜ 失败：{{ failed }} ｜ 跳过：{{ skipped }}
总用例通过率（通过/总数）：{{ ((passed * 1000) // total) / 10 if total > 0 else 0 }}%
执行成功率（通过/(通过+失败)）：{{ ((passed * 1000) // (passed + failed)) / 10 if (passed + failed) > 0 else 0 }}%

任务明细：
{% for t in tasks %}{{ t.name }} ｜ 判定：{{ t.status_text }}
通过 {{ t.passed }} ／ 失败 {{ t.failed }} ／ 跳过 {{ t.skipped }} ／ 成功率 {{ ((t.passed * 1000) // (t.passed + t.failed)) / 10 if (t.passed + t.failed) > 0 else 0 }}%
{% empty %}（无任务）{% endfor %}{% if failed > 0 %}
失败用例：
{% for case in top_failed_case_details %}- {{ case.task_name }}｜{{ case.name }}
{% endfor %}{% endif %}
运行日志：{{ log_file | default('-') }}
测试报告：
{% for p in test_report_paths %}{{ p }}
{% empty %}-{% endfor %}"""

DEFAULT_TASK_TEMPLATE = """\
【测试任务完成】
计划名称：{{ plan_name }}
计划ID：{{ run_id }}
执行进度：{{ completed_tasks }}/{{ task_count }}
当前任务：{{ task_name }} ｜ 判定：{{ status_text }}
开始时间：{{ started_at }}
结束时间：{{ finished_at }}
任务耗时：{{ duration }} 秒
用例统计：参与 {{ total }} ｜ 通过 {{ passed }} ｜ 失败 {{ failed }} ｜ 跳过 {{ skipped }}
总用例通过率（通过/总数）：{{ ((passed * 1000) // total) / 10 if total > 0 else 0 }}%
执行成功率（通过/(通过+失败)）：{{ ((passed * 1000) // (passed + failed)) / 10 if (passed + failed) > 0 else 0 }}%
{% if failed > 0 %}
失败用例（前5条）：
{% for case_name in first_failed_case_names %}- {{ case_name }}
{% endfor %}{% endif %}
测试报告：{{ test_report_path | default('-') }}
任务产物目录：{{ log_dir | default('-') }}
计划运行日志：{{ run_log_file | default('-') }}
任务说明：{{ message | default('-') }}"""

@dataclass
class NotificationChannel:
    """通知渠道：名字、类型、webhook 地址、启用开关。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    id: str = field(default_factory=new_id)  # 稳定标识（与名称/列表索引解耦）
    name: str = ""
    channel_type: str = CHANNEL_FEISHU_WEBHOOK
    webhook_url: str = ""
    enabled: bool = True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "channel_type": self.channel_type,
            "webhook_url": self.webhook_url,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> NotificationChannel:
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", ""),
            channel_type=data.get("channel_type", CHANNEL_FEISHU_WEBHOOK),
            webhook_url=data.get("webhook_url", ""),
            enabled=bool(data.get("enabled", True)),
        )
