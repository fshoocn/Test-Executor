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

    ``task_ids`` 按执行顺序记录任务（同一任务可重复出现表示多次执行），
    ``task_entry_ids`` 为每次执行提供稳定的实例 id；失败处理、判定用例与
    ``overrides`` 均按执行实例 id 关联，因此同一任务的多次执行可分别设置
    不同参数值。
    ``params`` 是批量值参数（共享参数清单，可随时增删）：同名只填一次、
    计划内共享；移出的参数（``removed_param_ids``）由各次执行单独设置
    （``overrides`` 或任务默认值）。
    任务与通知渠道均按稳定 id 引用（改名不影响引用）。
    """

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    id: str = field(default_factory=new_id)  # 稳定标识（与名称/列表索引解耦）
    name: str = ""
    description: str = ""
    task_ids: list[str] = field(default_factory=list)  # 包含的测试任务（按 id 引用，可重复表示多次执行）
    task_entry_ids: list[str] = field(default_factory=list)
    """每次任务执行的稳定实例 id（与 ``task_ids`` 逐项对齐）。

    同一任务可多次加入计划；失败处理、指定用例判定与单次执行参数覆盖都按
    执行实例 id 关联，因此同一任务的多次执行可分别设置不同参数。
    """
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
    """按执行实例 id 记录失败处理方案（未设置的任务默认失败不影响后续任务）。"""
    task_case_gate: dict[str, CaseGate] = field(default_factory=dict)
    """按任务 id 记录指定用例判定配置（仅失败处理为“按指定用例判定”的任务有效）。"""
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)
    """单次执行参数覆盖：{执行实例 id: {"来源:名字": 值}}；留空或未设置则沿用批量值/任务默认值。"""

    def __post_init__(self) -> None:
        self.sync_task_entry_ids()

    def sync_task_entry_ids(self) -> None:
        """保证每个执行项都有唯一实例 id，并与 ``task_ids`` 逐项对齐。

        旧存档或直接构造未提供实例 id 时：任务首次出现用任务 id 作为实例 id
        （兼容按任务 id 保存的失败处理/覆盖/判定用例），重复出现使用新 id。
        """
        existing = list(self.task_entry_ids or [])
        if (
            len(existing) == len(self.task_ids)
            and all(existing)
            and len(set(existing)) == len(existing)
        ):
            self.task_entry_ids = existing
            return
        result: list[str] = []
        used: set[str] = set()
        for index, task_id in enumerate(self.task_ids):
            candidate = existing[index] if index < len(existing) else ""
            if not candidate or candidate in used:
                candidate = task_id if task_id and task_id not in used else ""
            while not candidate or candidate in used:
                candidate = new_id()
            result.append(candidate)
            used.add(candidate)
        self.task_entry_ids = result

    def entry_index(self, entry_id: str) -> int | None:
        """执行实例 id 在计划中的位置；不存在时返回 None。"""
        try:
            return self.task_entry_ids.index(entry_id)
        except ValueError:
            return None

    def task_id_for_entry(self, entry_id: str) -> str | None:
        """执行实例引用的任务 id；不存在时返回 None。"""
        index = self.entry_index(entry_id)
        return self.task_ids[index] if index is not None else None

    def add_task_entry(self, task_id: str) -> str:
        """追加一次任务执行（同一任务可多次添加），返回本次执行实例 id。"""
        self.sync_task_entry_ids()
        entry_id = new_id()
        while entry_id in self.task_entry_ids:
            entry_id = new_id()
        self.task_ids.append(task_id)
        self.task_entry_ids.append(entry_id)
        return entry_id

    def remove_task_entry(self, entry_id: str) -> bool:
        """移除某一次任务执行及其单独设置，返回是否有改动。"""
        index = self.entry_index(entry_id)
        if index is None:
            return False
        self.task_ids.pop(index)
        self.task_entry_ids.pop(index)
        self.task_failure.pop(entry_id, None)
        self.task_case_gate.pop(entry_id, None)
        self.overrides.pop(entry_id, None)
        self.task_failure = self.normalized_task_failure()
        self.task_case_gate = self.normalized_task_case_gate()
        return True

    def reorder_task_entries(self, entry_ids: list[str]) -> bool:
        """按给定的执行实例 id 顺序重排任务，返回是否有改动。"""
        if (
            len(entry_ids) != len(self.task_entry_ids)
            or set(entry_ids) != set(self.task_entry_ids)
        ):
            return False
        if list(entry_ids) == self.task_entry_ids:
            return False
        task_by_entry = dict(zip(self.task_entry_ids, self.task_ids, strict=True))
        self.task_entry_ids = list(entry_ids)
        self.task_ids = [task_by_entry[entry_id] for entry_id in entry_ids]
        return True

    def has_notify_mode(self, mode: NotificationMode) -> bool:
        """判断计划是否启用指定通知时机。"""
        return mode in self.notify_modes

    def needs_failure_action(self, entry_id: str) -> bool:
        """只有后面还有执行项时，失败处理才有意义。"""
        if len(self.task_entry_ids) <= 1:
            return False
        try:
            index = self.task_entry_ids.index(entry_id)
        except ValueError:
            return False
        return index < len(self.task_entry_ids) - 1

    def normalized_task_failure(self) -> dict[str, FailureAction]:
        """只保留中间执行项的失败处理；末项和单任务计划不保存策略。"""
        if len(self.task_entry_ids) <= 1:
            return {}
        relevant = set(self.task_entry_ids[:-1])
        return {
            entry_id: action
            for entry_id, action in self.task_failure.items()
            if entry_id in relevant
        }

    def failure_action(self, entry_id: str) -> FailureAction:
        """某次任务执行后的继续判定方案；末项或单任务计划不设置策略。

        中间执行项未显式配置时默认 ``CONTINUE``（失败不影响后续任务），
        用户手动选择 ``STOP`` / ``CASES`` 时以保存的配置为准。
        """
        if not self.needs_failure_action(entry_id):
            return FailureAction.STOP
        return self.task_failure.get(entry_id, FailureAction.CONTINUE)

    def case_gate(self, entry_id: str) -> CaseGate | None:
        """某次执行配置的指定用例判定；未配置或策略不是指定用例时返回 None。"""
        if self.failure_action(entry_id) != FailureAction.CASES:
            return None
        return self.task_case_gate.get(entry_id)

    def normalized_task_case_gate(self) -> dict[str, CaseGate]:
        """只保留中间执行项且策略为“按指定用例判定”的判定配置。"""
        if len(self.task_entry_ids) <= 1:
            return {}
        relevant = set(self.task_entry_ids[:-1])
        normalized: dict[str, CaseGate] = {}
        for entry_id, gate in self.task_case_gate.items():
            if entry_id not in relevant:
                continue
            if self.task_failure.get(entry_id) != FailureAction.CASES:
                continue
            normalized[entry_id] = CaseGate(
                case_keys=list(dict.fromkeys(gate.case_keys)),
                rule=gate.rule,
            )
        return normalized

    def drop_task(self, task_id: str) -> bool:
        """移除对某任务的全部引用（任务删除时由 task_store 调用），返回是否有改动。"""
        changed = False
        removed_entry_ids = {
            entry_id
            for tid, entry_id in zip(self.task_ids, self.task_entry_ids, strict=True)
            if tid == task_id
        }
        if removed_entry_ids:
            kept = [
                (tid, entry_id)
                for tid, entry_id in zip(self.task_ids, self.task_entry_ids, strict=True)
                if tid != task_id
            ]
            self.task_ids = [tid for tid, _ in kept]
            self.task_entry_ids = [entry_id for _, entry_id in kept]
            changed = True
        for key in removed_entry_ids | {task_id}:
            if key in self.task_failure:
                del self.task_failure[key]
                changed = True
            if key in self.task_case_gate:
                del self.task_case_gate[key]
                changed = True
            if key in self.overrides:
                del self.overrides[key]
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
            "task_entry_ids": list(self.task_entry_ids),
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
                task_failure[task_id] = FailureAction.CONTINUE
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
            task_entry_ids=[
                str(entry_id) for entry_id in (data.get("task_entry_ids") or [])
            ],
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
