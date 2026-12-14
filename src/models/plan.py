"""测试计划实体类：一个计划包含多个测试任务，并保存所需的执行参数实际值。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .notification import (
    DEFAULT_PLAN_TEMPLATE,
    DEFAULT_START_TEMPLATE,
    DEFAULT_TASK_TEMPLATE,
)
from .task import TaskParam


class FailureAction(str, Enum):
    """计划内某个任务执行失败后的处理方案。"""

    STOP = "stop"  # 停止后续测试
    CONTINUE = "continue"  # 继续后续测试


class NotificationMode(str, Enum):
    """测试计划通知发送模式。"""

    PLAN_START = "plan_start"
    TASK_END = "task_end"
    PLAN_END = "plan_end"


@dataclass
class TestPlan:
    """测试计划：名字、描述、包含的多个测试任务、执行参数的实际值。

    参数按来源+名字合并：同一计划中相同参数只保留一份值，
    计划内所有任务共享该值；计划中填写的值覆盖任务中的默认值。
    """

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    name: str = ""
    description: str = ""
    task_names: list[str] = field(default_factory=list)  # 包含的测试任务（按名字引用）
    notify_channels: list[str] = field(default_factory=list)
    """执行完成后要通知的通知渠道（按名字引用，可多选；不勾选则不发送通知）。"""
    notify_modes: list[NotificationMode] = field(
        default_factory=lambda: [NotificationMode.PLAN_END]
    )
    """通知发送模式组合：测试开始前、任务结束后、计划结束后，可任意组合。"""
    start_template: str = DEFAULT_START_TEMPLATE
    """测试开始通知模板。"""
    plan_template: str = DEFAULT_PLAN_TEMPLATE
    """测试计划汇总通知模板。"""
    task_template: str = DEFAULT_TASK_TEMPLATE
    """逐任务通知模板（仅逐任务模式使用）。"""
    params: list[TaskParam] = field(default_factory=list)
    task_failure: dict[str, FailureAction] = field(default_factory=dict)
    """按任务名记录失败处理方案（未设置的任务默认失败即停）。"""
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)
    """单任务参数覆盖：{任务名: {"来源:名字": 值}}；留空或未设置则沿用批量值。"""

    def has_notify_mode(self, mode: NotificationMode) -> bool:
        """判断计划是否启用指定通知时机。"""
        return mode in self.notify_modes

    def needs_failure_action(self, task_name: str) -> bool:
        """只有后面还有任务时，失败处理才有意义。"""
        if len(self.task_names) <= 1:
            return False
        try:
            index = self.task_names.index(task_name)
        except ValueError:
            return False
        return index < len(self.task_names) - 1

    def normalized_task_failure(self) -> dict[str, FailureAction]:
        """只保留中间任务的失败处理；末任务和单任务计划不保存策略。"""
        if len(self.task_names) <= 1:
            return {}
        relevant = set(self.task_names[:-1])
        return {
            name: action
            for name, action in self.task_failure.items()
            if name in relevant
        }

    def failure_action(self, task_name: str) -> FailureAction:
        """任务执行失败后的方案；末任务或单任务计划统一不设置策略。"""
        if not self.needs_failure_action(task_name):
            return FailureAction.STOP
        return self.task_failure.get(task_name, FailureAction.STOP)

    def drop_task(self, name: str) -> bool:
        """移除对某任务的全部引用（任务删除时由 task_store 调用），返回是否有改动。"""
        changed = False
        if name in self.task_names:
            self.task_names = [n for n in self.task_names if n != name]
            changed = True
        if name in self.task_failure:
            del self.task_failure[name]
            changed = True
        if name in self.overrides:
            del self.overrides[name]
            changed = True
        normalized = self.normalized_task_failure()
        if normalized != self.task_failure:
            self.task_failure = normalized
            changed = True
        return changed

    def rename_task(self, old: str, new: str) -> bool:
        """任务改名时同步更新引用（task_names/失败策略/参数覆盖），返回是否有改动。"""
        if old == new:
            return False
        changed = old in self.task_names or old in self.task_failure or old in self.overrides
        self.task_names = [new if n == old else n for n in self.task_names]
        if old in self.task_failure:
            self.task_failure[new] = self.task_failure.pop(old)
        if old in self.overrides:
            self.overrides[new] = self.overrides.pop(old)
        normalized = self.normalized_task_failure()
        if normalized != self.task_failure:
            self.task_failure = normalized
            changed = True
        return changed

    def drop_notify_channel(self, name: str) -> bool:
        """移除对某通知渠道的引用（渠道删除时由 notify_store 调用），返回是否有改动。"""
        if name in self.notify_channels:
            self.notify_channels = [n for n in self.notify_channels if n != name]
            return True
        return False

    def rename_notify_channel(self, old: str, new: str) -> bool:
        """通知渠道改名时同步更新引用，返回是否有改动。"""
        if old == new or old not in self.notify_channels:
            return False
        self.notify_channels = [new if n == old else n for n in self.notify_channels]
        return True

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "task_names": list(self.task_names),
            "notify_channels": list(self.notify_channels),
            "notify_modes": [mode.value for mode in self.notify_modes],
            "start_template": self.start_template,
            "plan_template": self.plan_template,
            "task_template": self.task_template,
            "params": [p.to_dict() for p in self.params],
            "task_failure": {
                name: action.value
                for name, action in self.normalized_task_failure().items()
            },
            "overrides": {t: dict(v) for t, v in self.overrides.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TestPlan":
        task_names = list(data.get("task_names", []))
        task_failure: dict[str, FailureAction] = {}
        for name, action in (data.get("task_failure") or {}).items():
            try:
                task_failure[name] = FailureAction(action)
            except ValueError:
                task_failure[name] = FailureAction.STOP
        notify_modes = [
            NotificationMode(mode)
            for mode in data["notify_modes"]
        ]
        plan = cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            task_names=task_names,
            notify_channels=list(data.get("notify_channels", [])),
            notify_modes=notify_modes,
            start_template=data["start_template"],
            plan_template=data["plan_template"],
            task_template=data["task_template"],
            params=[TaskParam.from_dict(p) for p in data.get("params", [])],
            task_failure=task_failure,
            overrides={
                t: {k: str(v) for k, v in (vals or {}).items()}
                for t, vals in (data.get("overrides") or {}).items()
            },
        )
        plan.task_failure = plan.normalized_task_failure()
        return plan
