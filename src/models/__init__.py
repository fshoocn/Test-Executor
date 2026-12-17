"""数据模型层：脚本与用例的实体类（纯数据，不依赖 flet）。"""

from .case import Case, CaseSet, SingleCase, TestResult
from .notification import (
    CHANNEL_FEISHU_WEBHOOK,
    DEFAULT_PLAN_TEMPLATE,
    DEFAULT_START_TEMPLATE,
    DEFAULT_TASK_TEMPLATE,
    NotificationChannel,
)
from .plan import CaseGate, CasePassRule, FailureAction, NotificationMode, TestPlan
from .result import ExecResult, PlanRun, RunStatus, TaskResult
from .script import PytestOption, Script
from .task import CaseMode, ParamKind, ParamSource, Task, TaskParam

__all__ = [
    "Case",
    "CaseSet",
    "SingleCase",
    "TestResult",
    "Script",
    "PytestOption",
    "Task",
    "TaskParam",
    "ParamSource",
    "ParamKind",
    "CaseMode",
    "TestPlan",
    "FailureAction",
    "CaseGate",
    "CasePassRule",
    "NotificationMode",
    "ExecResult",
    "PlanRun",
    "RunStatus",
    "TaskResult",
    "NotificationChannel",
    "CHANNEL_FEISHU_WEBHOOK",
    "DEFAULT_PLAN_TEMPLATE",
    "DEFAULT_START_TEMPLATE",
    "DEFAULT_TASK_TEMPLATE",
]
