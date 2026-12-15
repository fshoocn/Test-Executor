"""计划编辑表单的参数区测试：批量值成员可增删，非批量值参数默认填入默认值。"""

from collections import defaultdict

from models import Task, TaskParam, TestPlan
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
