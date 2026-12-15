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
计划开始时间：{{ started_at }}
任务数量：{{ task_count }}
执行进度：0/{{ task_count }}
任务清单：
{% for t in tasks %}{{ loop.index }}. {{ t.name }}
{% empty %}（无任务）{% endfor %}"""

# 测试计划汇总通知默认模板：清晰展示任务与用例统计及失败用例明细。
DEFAULT_PLAN_TEMPLATE = """\
【测试计划结束】
计划名称：{{ plan_name }}
计划ID：{{ run_id }}
开始时间：{{ started_at }}
结束时间：{{ finished_at }}
总耗时：{{ duration }} 秒
执行进度：{{ completed_tasks }}/{{ task_count }}

任务统计：
成功：{{ passed_tasks }} 失败：{{ failed_tasks }} 停止：{{ stopped_tasks }} 跳过：{{ skipped_tasks }} 总数：{{ task_count }} 任务成功率：{{ ((passed_tasks * 100) // (passed_tasks + failed_tasks)) if (passed_tasks + failed_tasks) > 0 else 0 }}%

用例统计：
通过：{{ passed }} 失败：{{ failed }} 跳过：{{ skipped }} 总数：{{ total }}
成功率（通过/(通过+失败)）：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
总用例通过率（通过/总数）：{{ ((passed * 100) // total) if total > 0 else 0 }}%

失败用例（前10条）：
{% for case in top_failed_case_details %}{{ loop.index }}. {{ case.task_name }} / {{ case.name }}
{% empty %}无失败用例{% endfor %}

任务明细：
{% for t in tasks %}{{ loop.index }}. {{ t.name }} | {{ t.status_text }} | 用例通过/失败/跳过/总数 {{ t.passed }}/{{ t.failed }}/{{ t.skipped }}/{{ t.total }} | 成功率 {{ ((t.passed * 100) // (t.passed + t.failed)) if (t.passed + t.failed) > 0 else 0 }}% | 总用例通过率 {{ ((t.passed * 100) // t.total) if t.total > 0 else 0 }}%
{% endfor %}
运行日志：{{ log_file | default('-') }}"""

DEFAULT_TASK_TEMPLATE = """\
【测试任务完成】
计划名称：{{ plan_name }}
计划ID：{{ run_id }}
执行进度：{{ completed_tasks }}/{{ task_count }}
当前任务：{{ task_name }}
任务结果：{{ status_text }}
用例统计：通过 {{ passed }} 失败 {{ failed }} 跳过 {{ skipped }} 总数 {{ total }}
成功率（通过/(通过+失败)）：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
总用例通过率（通过/总数）：{{ ((passed * 100) // total) if total > 0 else 0 }}%
任务耗时：{{ duration }} 秒

失败用例（前5条）：
{% for case_name in first_failed_case_names %}{{ loop.index }}. {{ case_name }}
{% empty %}无失败用例{% endfor %}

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
