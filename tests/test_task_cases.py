"""任务用例范围与计划有效性校验测试。"""

from pathlib import Path

from models import (
    CaseGate,
    CaseMode,
    CaseSet,
    FailureAction,
    Script,
    SingleCase,
    Task,
    TestPlan,
)
from services.tasks import task_cases


def _script(case_names=("c1", "c2")):
    return Script(
        id="script-1",
        name="s",
        path=Path("tests/s"),
        cases=[
            CaseSet(
                title="t.py",
                cases=[SingleCase(name=name) for name in case_names],
            )
        ],
    )


def test_task_invalid_reason_distinguishes_all_and_selected():
    script = _script()
    all_task = Task(
        name="all", script_id=script.id, case_mode=CaseMode.ALL
    )
    assert task_cases.task_invalid_reason(all_task, script) is None

    empty_script = _script(case_names=())
    assert (
        task_cases.task_invalid_reason(all_task, empty_script)
        == "关联脚本当前没有用例"
    )

    empty_selected = Task(
        name="empty",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
    )
    assert task_cases.task_invalid_reason(empty_selected, script) == "未选择任何用例"

    stale = Task(
        name="stale",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/old"],
    )
    assert (
        task_cases.task_invalid_reason(stale, script)
        == "所选用例在当前脚本中均不存在"
    )


def test_plan_task_invalid_issues_blocks_selected_task_without_cases():
    script = _script()
    valid = Task(
        name="valid",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c1"],
    )
    invalid = Task(
        name="invalid",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=[],
    )
    plan = TestPlan(name="P", task_ids=[valid.id, invalid.id])

    issues = task_cases.plan_task_invalid_issues(plan, [valid, invalid], [script])

    assert issues == ["任务「invalid」未选择任何用例"]


def test_plan_run_invalid_issues_reports_missing_case_gate():
    script = _script()
    task = Task(
        name="t",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c1"],
    )
    other = Task(
        name="t2",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c2"],
    )
    plan = TestPlan(
        name="P",
        task_ids=[task.id, other.id],
        task_failure={task.id: FailureAction.CASES},
        task_case_gate={task.id: CaseGate(case_keys=[])},
    )

    issues = task_cases.plan_run_invalid_issues(plan, [task, other], [script])

    assert any("未选择判定用例" in issue for issue in issues)
