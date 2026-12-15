"""测试计划实体类：一个计划包含多个测试任务，并保存所需的执行参数实际值。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .ids import new_id
from .notification import (
    DEFAULT_PLAN_TEMPLATE,
    DEFAULT_START_TEMPLATE,
    DEFAULT_TASK_TEMPLATE,
)
from .task import TaskParam


class FailureAction(str, Enum):
    """计划内某个任务执行失败后的处理方案。"""

    STOP = "stop"  # 必须全部通过才继续后续测试
    CONTINUE = "continue"  # 失败不影响后续测试
    CASES = "cases"  # 按指定用例结果决定是否继续后续测试


class CasePassRule(str, Enum):
    """指定用例判定规则：如何判定满足继续执行后续任务的条件。"""

    ALL = "all"  # 所选用例全部通过
    ANY = "any"  # 所选用例任一通过


@dataclass
class CaseGate:
    """按指定用例结果判定是否继续后续任务的配置。"""

    case_keys: list[str] = field(default_factory=list)  # 判定用例（任务内已筛选用例的 key）
    rule: CasePassRule = CasePassRule.ALL

    def to_dict(self) -> dict:
        return {
            "case_keys": list(self.case_keys),
            "rule": self.rule.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> CaseGate:
        try:
            rule = CasePassRule(data.get("rule", CasePassRule.ALL.value))
        except ValueError:
            rule = CasePassRule.ALL
        return cls(
            case_keys=[str(k) for k in (data.get("case_keys") or [])],
            rule=rule,
        )


class NotificationMode(str, Enum):
    """测试计划通知发送模式。"""

    PLAN_START = "plan_start"
    TASK_END = "task_end"
    PLAN_END = "plan_end"


@dataclass
class TestPlan:
    """测试计划：名字、描述、包含的多个测试任务、执行参数。

    ``params`` 是批量值参数（共享参数清单，可随时增删）：同名只填一次、
    计划内共享；移出的参数（``removed_param_ids``）由各任务单独设置
    （``overrides`` 或任务默认值）。
    任务与通知渠道均按稳定 id 引用（改名不影响引用）。
    """

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    id: str = field(default_factory=new_id)  # 稳定标识（与名称/列表索引解耦）
    name: str = ""
    description: str = ""
    task_ids: list[str] = field(default_factory=list)  # 包含的测试任务（按 id 引用）
    notify_channel_ids: list[str] = field(default_factory=list)
    """执行完成后要通知的通知渠道（按 id 引用，可多选；不勾选则不发送通知）。"""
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
    """批量值参数（用户选择的共享参数清单）：同名只填一次、计划内共享。"""
    removed_param_ids: list[str] = field(default_factory=list)
    """已移出批量值的参数（"来源:名字"）：由各任务单独设置，不会被自动加入批量值。"""
    task_failure: dict[str, FailureAction] = field(default_factory=dict)
    """按任务 id 记录失败处理方案（未设置的任务默认全部通过才继续）。"""
    task_case_gate: dict[str, CaseGate] = field(default_factory=dict)
    """按任务 id 记录指定用例判定配置（仅失败处理为“按指定用例判定”的任务有效）。"""
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)
    """单任务参数覆盖：{任务 id: {"来源:名字": 值}}；留空或未设置则沿用批量值/任务默认值。"""

    def has_notify_mode(self, mode: NotificationMode) -> bool:
        """判断计划是否启用指定通知时机。"""
        return mode in self.notify_modes

    def needs_failure_action(self, task_id: str) -> bool:
        """只有后面还有任务时，失败处理才有意义。"""
        if len(self.task_ids) <= 1:
            return False
        try:
            index = self.task_ids.index(task_id)
        except ValueError:
            return False
        return index < len(self.task_ids) - 1

    def normalized_task_failure(self) -> dict[str, FailureAction]:
        """只保留中间任务的失败处理；末任务和单任务计划不保存策略。"""
        if len(self.task_ids) <= 1:
            return {}
        relevant = set(self.task_ids[:-1])
        return {
            task_id: action
            for task_id, action in self.task_failure.items()
            if task_id in relevant
        }

    def failure_action(self, task_id: str) -> FailureAction:
        """任务执行后的继续判定方案；末任务或单任务计划统一不设置策略。"""
        if not self.needs_failure_action(task_id):
            return FailureAction.STOP
        return self.task_failure.get(task_id, FailureAction.STOP)

    def case_gate(self, task_id: str) -> CaseGate | None:
        """任务配置的指定用例判定；未配置或策略不是指定用例时返回 None。"""
        if self.failure_action(task_id) != FailureAction.CASES:
            return None
        return self.task_case_gate.get(task_id)

    def normalized_task_case_gate(self) -> dict[str, CaseGate]:
        """只保留中间任务且策略为“按指定用例判定”的判定配置。"""
        if len(self.task_ids) <= 1:
            return {}
        relevant = set(self.task_ids[:-1])
        normalized: dict[str, CaseGate] = {}
        for task_id, gate in self.task_case_gate.items():
            if task_id not in relevant:
                continue
            if self.task_failure.get(task_id) != FailureAction.CASES:
                continue
            normalized[task_id] = CaseGate(
                case_keys=list(dict.fromkeys(gate.case_keys)),
                rule=gate.rule,
            )
        return normalized

    def drop_task(self, task_id: str) -> bool:
        """移除对某任务的全部引用（任务删除时由 task_store 调用），返回是否有改动。"""
        changed = False
        if task_id in self.task_ids:
            self.task_ids = [tid for tid in self.task_ids if tid != task_id]
            changed = True
        if task_id in self.task_failure:
            del self.task_failure[task_id]
            changed = True
        if task_id in self.task_case_gate:
            del self.task_case_gate[task_id]
            changed = True
        if task_id in self.overrides:
            del self.overrides[task_id]
            changed = True
        normalized = self.normalized_task_failure()
        if normalized != self.task_failure:
            self.task_failure = normalized
            changed = True
        normalized_gates = self.normalized_task_case_gate()
        if normalized_gates != self.task_case_gate:
            self.task_case_gate = normalized_gates
            changed = True
        return changed

    def drop_notify_channel(self, channel_id: str) -> bool:
        """移除对某通知渠道的引用（渠道删除时由 notify_store 调用），返回是否有改动。"""
        if channel_id in self.notify_channel_ids:
            self.notify_channel_ids = [
                cid for cid in self.notify_channel_ids if cid != channel_id
            ]
            return True
        return False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "task_ids": list(self.task_ids),
            "notify_channel_ids": list(self.notify_channel_ids),
            "notify_modes": [mode.value for mode in self.notify_modes],
            "start_template": self.start_template,
            "plan_template": self.plan_template,
            "task_template": self.task_template,
            "params": [p.to_dict() for p in self.params],
            "removed_param_ids": list(self.removed_param_ids),
            "task_failure": {
                task_id: action.value
                for task_id, action in self.normalized_task_failure().items()
            },
            "task_case_gate": {
                task_id: gate.to_dict()
                for task_id, gate in self.normalized_task_case_gate().items()
            },
            "overrides": {tid: dict(v) for tid, v in self.overrides.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> TestPlan:
        task_failure: dict[str, FailureAction] = {}
        for task_id, action in (data.get("task_failure") or {}).items():
            try:
                task_failure[task_id] = FailureAction(action)
            except ValueError:
                task_failure[task_id] = FailureAction.STOP
        task_case_gate: dict[str, CaseGate] = {}
        for task_id, raw_gate in (data.get("task_case_gate") or {}).items():
            if isinstance(raw_gate, dict):
                task_case_gate[task_id] = CaseGate.from_dict(raw_gate)
        notify_modes: list[NotificationMode] = []
        for mode in data.get("notify_modes") or [NotificationMode.PLAN_END.value]:
            try:
                notify_modes.append(NotificationMode(mode))
            except ValueError:
                continue
        if not notify_modes:
            notify_modes = [NotificationMode.PLAN_END]
        plan = cls(
            id=data.get("id") or new_id(),
            name=data.get("name", ""),
            description=data.get("description", ""),
            task_ids=list(data.get("task_ids", [])),
            notify_channel_ids=list(data.get("notify_channel_ids", [])),
            notify_modes=notify_modes,
            start_template=data.get("start_template", DEFAULT_START_TEMPLATE),
            plan_template=data.get("plan_template", DEFAULT_PLAN_TEMPLATE),
            task_template=data.get("task_template", DEFAULT_TASK_TEMPLATE),
            params=[TaskParam.from_dict(p) for p in data.get("params", [])],
            removed_param_ids=[str(pid) for pid in data.get("removed_param_ids", [])],
            task_failure=task_failure,
            task_case_gate=task_case_gate,
            overrides={
                tid: {k: str(v) for k, v in (vals or {}).items()}
                for tid, vals in (data.get("overrides") or {}).items()
            },
        )
        plan.task_failure = plan.normalized_task_failure()
        plan.task_case_gate = plan.normalized_task_case_gate()
        return plan
