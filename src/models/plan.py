"""测试计划实体类：一个计划包含多个测试任务，并保存所需的执行参数实际值。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .task import TaskParam


class FailureAction(str, Enum):
    """计划内某个任务执行失败后的处理方案。"""

    STOP = "stop"  # 停止后续测试
    CONTINUE = "continue"  # 继续后续测试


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
    params: list[TaskParam] = field(default_factory=list)
    task_failure: dict[str, FailureAction] = field(default_factory=dict)
    """按任务名记录失败处理方案（未设置的任务默认失败即停）。"""
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)
    """单任务参数覆盖：{任务名: {"来源:名字": 值}}；留空或未设置则沿用批量值。"""

    def failure_action(self, task_name: str) -> FailureAction:
        """任务执行失败后的处理方案（未设置时默认停止后续测试）。"""
        return self.task_failure.get(task_name, FailureAction.STOP)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "task_names": list(self.task_names),
            "notify_channels": list(self.notify_channels),
            "params": [p.to_dict() for p in self.params],
            "task_failure": {
                name: action.value for name, action in self.task_failure.items()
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
        if not task_failure and data.get("on_task_failure"):
            # 兼容旧的计划级设置：应用到计划内所有任务
            try:
                legacy = FailureAction(data["on_task_failure"])
            except ValueError:
                legacy = FailureAction.STOP
            task_failure = {name: legacy for name in task_names}
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            task_names=task_names,
            notify_channels=list(data.get("notify_channels", [])),
            params=[TaskParam.from_dict(p) for p in data.get("params", [])],
            task_failure=task_failure,
            overrides={
                t: {k: str(v) for k, v in (vals or {}).items()}
                for t, vals in (data.get("overrides") or {}).items()
            },
        )
