"""数据模型层：脚本与用例的实体类（纯数据，不依赖 flet）。"""

from .case import Case, CaseSet, SingleCase, TestResult
from .script import Script
from .task import ParamKind, ParamSource, Task, TaskParam
from .plan import FailureAction, TestPlan
from .result import ExecResult, PlanRun, RunStatus, TaskResult
from .notification import CHANNEL_FEISHU_WEBHOOK, DEFAULT_TEMPLATE, NotificationChannel

__all__ = [
    "Case",
    "CaseSet",
    "SingleCase",
    "TestResult",
    "Script",
    "Task",
    "TaskParam",
    "ParamSource",
    "ParamKind",
    "TestPlan",
    "FailureAction",
    "ExecResult",
    "PlanRun",
    "RunStatus",
    "TaskResult",
    "NotificationChannel",
    "CHANNEL_FEISHU_WEBHOOK",
    "DEFAULT_TEMPLATE",
]
