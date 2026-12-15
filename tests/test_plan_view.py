"""计划编辑表单的参数区测试：批量值成员可增删，非批量值参数默认填入默认值。"""

from collections import defaultdict

from models import (
    CaseGate,
    CasePassRule,
    FailureAction,
    Task,
    TaskParam,
    TestPlan,
)
from services import plan_service
from views import plan_view


def _form(plan, tasks):
    cb = defaultdict(lambda: (lambda e: None))
    return plan_view._plan_form("编辑计划", plan, tasks, [], False, cb)


def _param_rows(form):
    """批量值参数行：（名称, 值控件）。"""
    rows = []
    for r in form.controls:
        ctrls = getattr(r, "controls", None)
        if ctrls and len(ctrls) == 3 and getattr(ctrls[0], "value", "").startswith(("BASE_URL", "USER")):
            rows.append((ctrls[0].value, ctrls[1]))
    return rows


def _override_tiles(form):
    tiles = {}

    def walk(node):
        for ch in getattr(node, "controls", []) or []:
            if type(ch).__name__ == "ExpansionTile":
                tiles[ch.title.value.split("（")[0]] = ch.controls[0].controls
            walk(ch)

    walk(form)
    return tiles


def test_batch_section_has_shared_param_and_add_candidates():
    """默认值一致的参数进批量值并可移除；不一致的参数只出现在添加候选中。"""
    a = Task(
        name="A",
        params=[TaskParam(name="BASE_URL", value="http://x"), TaskParam(name="USER", value="admin")],
    )
    c = Task(
        name="C",
        params=[TaskParam(name="BASE_URL", value="http://x"), TaskParam(name="USER", value="guest")],
    )
    plan = TestPlan(task_ids=[a.id, c.id])
    plan.params = plan_service.batch_params(plan, [a, c])
    form = _form(plan, [a, c])

    rows = _param_rows(form)
    assert [name for name, _ in rows] == ["BASE_URL（环境变量）"]  # USER 不一致 → 不在批量值

    add_row = next(
        r
        for r in form.controls
        if len(getattr(r, "controls", []) or []) == 1
        and getattr(r.controls[0], "label", "") == "添加批量值参数"
    )
    assert [o.key for o in add_row.controls[0].options] == ["env:USER"]


def _walk(node):
    yield node
    content = getattr(node, "content", None)
    if content is not None:
        yield from _walk(content)
    for child in getattr(node, "controls", None) or []:
        yield from _walk(child)


def _case_gate_cb(opened=None):
    opened = opened if opened is not None else []
    return {
        "task_toggle": lambda e: None,
        "task_move": lambda name, offset: None,
        "task_drop": lambda source, target: None,
        "task_failure": lambda e: None,
        "open_case_gate": opened.append,
    }, opened


def test_task_selection_shows_case_gate_summary_and_config_button():
    """失败处理选择指定用例时卡片只展示摘要和配置按钮（配置在弹窗中完成）。"""
    a = Task(name="A", case_keys=["test_a.py/test_x", "test_a.py/test_y"])
    b = Task(name="B")
    draft = TestPlan(
        task_ids=[a.id, b.id],
        task_failure={a.id: FailureAction.CASES},
        task_case_gate={
            a.id: CaseGate(
                case_keys=["test_a.py/test_x"],
                rule=CasePassRule.ANY,
            )
        },
    )
    cb, opened = _case_gate_cb()
    layout = plan_view._task_selection_ui(draft, [a, b], cb)
    controls = list(_walk(layout))

    failure_dropdown = next(
        c
        for c in controls
        if type(c).__name__ == "Dropdown" and getattr(c, "label", "") == "失败处理"
    )
    assert failure_dropdown.value == FailureAction.CASES.value
    assert failure_dropdown.data == a.id

    texts = [
        getattr(c, "value", "") or ""
        for c in controls
        if type(c).__name__ == "Text"
    ]
    assert any("所选用例任一通过" in t and "已选 1 条" in t for t in texts)
    # 用例勾选列表不在卡片中内嵌展示
    assert not [
        c
        for c in controls
        if type(c).__name__ == "Checkbox"
        and (getattr(c, "label", "") or "").startswith("test_a.py/")
    ]

    config_button = next(
        c
        for c in controls
        if type(c).__name__ == "Container"
        and getattr(getattr(c, "content", None), "value", None) == "配置判定用例"
    )
    config_button.on_click(None)
    assert opened == [a.id]


def test_task_selection_case_gate_disabled_for_task_without_cases():
    """任务未勾选用例时摘要提示无法配置，且配置按钮禁用。"""
    a = Task(name="A")
    b = Task(name="B")
    draft = TestPlan(
        task_ids=[a.id, b.id],
        task_failure={a.id: FailureAction.CASES},
        task_case_gate={a.id: CaseGate()},
    )
    cb, opened = _case_gate_cb()
    controls = list(_walk(plan_view._task_selection_ui(draft, [a, b], cb)))

    texts = [
        getattr(c, "value", "") or ""
        for c in controls
        if type(c).__name__ == "Text"
    ]
    assert any("未筛选用例" in t for t in texts)
    config_button = next(
        c
        for c in controls
        if type(c).__name__ == "Container"
        and getattr(getattr(c, "content", None), "value", None) == "配置判定用例"
    )
    assert config_button.disabled is True
    assert opened == []


def test_non_batch_param_prefilled_with_task_default():
    """不在批量值中的参数视为已覆盖：单任务区默认填入任务默认值。"""
    a = Task(
        name="A",
        params=[TaskParam(name="BASE_URL", value="http://x"), TaskParam(name="USER", value="admin")],
    )
    c = Task(
        name="C",
        params=[TaskParam(name="BASE_URL", value="http://x"), TaskParam(name="USER", value="guest")],
    )
    plan = TestPlan(task_ids=[a.id, c.id])
    plan.params = plan_service.batch_params(plan, [a, c])  # 仅 BASE_URL
    tiles = _override_tiles(_form(plan, [a, c]))

    for task, expected in ((a, "admin"), (c, "guest")):
        rows = {row.controls[0].value: row.controls[1] for row in tiles[task.name]}
        assert rows["USER（环境变量）"].label == "单任务值"  # 不在批量值 → 已覆盖
        assert rows["USER（环境变量）"].value == expected  # 默认填入任务默认值
        assert rows["BASE_URL（环境变量）"].label == "单任务覆盖"  # 批量值参数 → 可覆盖
