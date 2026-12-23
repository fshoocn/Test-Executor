"""计划编辑表单的参数区测试：批量值成员可增删，非批量值参数默认填入默认值。"""

from collections import defaultdict
from dataclasses import replace
from types import SimpleNamespace

import flet as ft

from models import (
    CaseGate,
    CaseMode,
    CasePassRule,
    CaseSet,
    FailureAction,
    NotificationChannel,
    NotificationMode,
    Script,
    SingleCase,
    Task,
    TaskParam,
    TestPlan,
)
from services.common import ui_store
from services.plans import plan_service
from views import plan_view


def _form(plan, tasks):
    cb = defaultdict(lambda: (lambda e: None))
    return plan_view._plan_form("编辑计划", plan, tasks, [], False, cb)


def _label_text(label):
    return label if isinstance(label, str) else getattr(label, "value", "")


def _row_label(control):
    """行首名称：直接是 Text，或包在与输入框等高的 Container 里。"""
    return getattr(control, "content", control).value


def _param_rows(form):
    """批量值参数行：（名称, 值控件）。"""
    rows = []
    for r in form.controls:
        ctrls = getattr(r, "controls", None)
        if ctrls and len(ctrls) == 3 and _row_label(ctrls[0]).startswith(("BASE_URL", "USER")):
            rows.append((_row_label(ctrls[0]), ctrls[1]))
    return rows


def _override_tiles(form):
    tiles = {}

    def walk(node):
        for ch in getattr(node, "controls", []) or []:
            if type(ch).__name__ == "Accordion":
                for item in ch.items:
                    title = (
                        item.title
                        if isinstance(item.title, str)
                        else item.title.value
                    )
                    tiles[title.split("（")[0]] = item.content.controls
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
        and _label_text(getattr(r.controls[0], "label", None)) == "添加批量值参数"
    )
    assert [o.value for o in add_row.controls[0].options] == ["env:USER"]


def _walk(node):
    yield node
    content = getattr(node, "content", None)
    if content is not None:
        yield from _walk(content)
    for panel in getattr(node, "panels", None) or []:
        yield from _walk(panel)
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
        if type(c).__name__ == "Select"
        and _label_text(getattr(c, "label", None)) == "失败处理"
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
        and _label_text(getattr(c, "label", None)).startswith("test_a.py/")
    ]

    config_button = next(
        c
        for c in controls
        if type(c).__name__ == "Button"
        and _label_text(getattr(c, "content", None)) == "配置判定用例"
    )
    config_button.on_click(None)
    assert opened == [a.id]


def test_plan_form_disables_stopped_notification_channels():
    """计划编辑页仅允许勾选已启用渠道，停用渠道自动取消勾选并禁用。"""
    enabled = NotificationChannel(name="启用渠道", enabled=True)
    disabled = NotificationChannel(name="停用渠道", enabled=False)
    draft = TestPlan(
        task_ids=[],
        notify_channel_ids=[enabled.id, disabled.id],
    )
    cb = defaultdict(lambda: (lambda e=None: None))

    form = plan_view._plan_form(
        "编辑计划", draft, [], [enabled, disabled], False, cb
    )
    controls = list(_walk(form))
    boxes = [
        c for c in controls if type(c).__name__ == "Checkbox"
    ]
    enabled_box = next(
        c for c in boxes if "启用渠道" in _label_text(c.label)
    )
    disabled_box = next(
        c for c in boxes if "停用渠道" in _label_text(c.label)
    )
    assert enabled_box.disabled is not True
    assert enabled_box.value is True
    assert disabled_box.disabled is True
    assert disabled_box.value is False


def test_task_selection_short_lists_do_not_nest_scroll():
    """任务选择面板内容未溢出时不启用内层滚动，鼠标滚轮交给页面滚动。"""
    task = Task(name="A")
    draft = TestPlan(task_ids=[task.id])
    cb, _ = _case_gate_cb()

    layout = plan_view._task_selection_ui(draft, [task], cb)

    available_cards = layout.panels[0].content.content.controls[1]
    selected_cards = layout.panels[1].content.content.controls[1]
    assert available_cards.scroll is None
    assert selected_cards.scroll is None


def test_task_selection_long_lists_enable_inner_scroll():
    """任务较多、内容超出面板时才启用内层滚动。"""
    tasks = [Task(name=f"T{i}") for i in range(6)]
    cb, _ = _case_gate_cb()

    layout = plan_view._task_selection_ui(TestPlan(), tasks, cb)

    available_cards = layout.panels[0].content.content.controls[1]
    assert available_cards.scroll is not None


def test_task_selection_default_failure_action_continues():
    """计划编辑中新加入任务的默认失败处理为“失败不影响后续任务”。"""
    a = Task(name="A")
    b = Task(name="B")
    draft = TestPlan(task_ids=[a.id, b.id])
    cb, _ = _case_gate_cb()
    controls = list(
        _walk(plan_view._task_selection_ui(draft, [a, b], cb))
    )
    failure_dropdowns = [
        c
        for c in controls
        if type(c).__name__ == "Select"
        and _label_text(getattr(c, "label", None)) == "失败处理"
    ]
    assert len(failure_dropdowns) == 1
    assert failure_dropdowns[0].value == FailureAction.CONTINUE.value


def test_task_selection_allows_repeated_add_and_entry_level_ordering():
    """同一任务可多次添加：每次执行独立成卡片，可单独排序和移除。"""
    task = Task(name="A", description="任务A", script_name="smoke")
    draft = TestPlan(task_ids=[task.id, task.id])
    first_entry, second_entry = draft.task_entry_ids
    added, moved, removed = [], [], []
    cb = {
        "task_add": added.append,
        "task_remove": removed.append,
        "task_move": lambda entry_id, offset: moved.append((entry_id, offset)),
        "task_drop": lambda source, target: None,
        "task_failure": lambda e: None,
        "open_case_gate": lambda entry_id: None,
    }

    layout = plan_view._task_selection_ui(draft, [task], cb)
    controls = list(_walk(layout))

    add_button = next(
        c
        for c in controls
        if type(c).__name__ == "Button"
        and _label_text(getattr(c, "content", None)) == "添加"
    )
    add_button.on_click(None)
    assert added == [task.id]

    texts = []
    for c in controls:
        value = getattr(c, "value", None)
        if isinstance(value, str):
            texts.append(value)
        content = getattr(c, "content", None)
        if isinstance(content, str):
            texts.append(content)
    assert any("第 1 次执行" in text for text in texts)
    assert any("第 2 次执行" in text for text in texts)
    assert any("已添加 2 次" in text for text in texts)

    draggables = [c for c in controls if type(c).__name__ == "Draggable"]
    assert [d.data for d in draggables] == [first_entry, second_entry]

    second_card_buttons = [
        c for c in _walk(draggables[1]) if type(c).__name__ == "IconButton"
    ]
    second_card_buttons[0].on_click(None)  # 上移：作用于第二次执行
    assert moved == [(second_entry, -1)]
    second_card_buttons[2].on_click(None)  # 移除：只移除第二次执行
    assert removed == [second_entry]


def test_override_sections_are_separate_per_execution():
    """同一任务多次执行时单次执行参数分组独立，可分别显示和设置不同值。"""
    task = Task(name="A", params=[TaskParam(name="URL", value="http://default")])
    plan = TestPlan(task_ids=[task.id, task.id])
    first_entry, second_entry = plan.task_entry_ids
    plan = replace(
        plan,
        params=[TaskParam(name="URL", value="http://batch")],
        overrides={
            first_entry: {"env:URL": "http://first"},
            second_entry: {"env:URL": "http://second"},
        },
    )
    changes = []
    cb = {
        "override": lambda entry_id, pid, value: changes.append((entry_id, pid, value)),
    }

    accordion = plan_view._override_sections(plan, [task], cb)[0]

    assert [item.value for item in accordion.items] == [first_entry, second_entry]
    titles = [_label_text(item.title) for item in accordion.items]
    assert titles[0].startswith("A（第 1 次执行）")
    assert titles[1].startswith("A（第 2 次执行）")

    first_input = accordion.items[0].content.controls[0].controls[1]
    second_input = accordion.items[1].content.controls[0].controls[1]
    assert first_input.value == "http://first"
    assert second_input.value == "http://second"

    second_field = next(
        c
        for c in _walk(accordion.items[1].content)
        if type(c).__name__ == "TextField"
    )
    second_field.on_change(SimpleNamespace(control=SimpleNamespace(value="http://second-new")))
    assert changes == [(second_entry, "env:URL", "http://second-new")]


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
        if type(c).__name__ == "Button"
        and _label_text(getattr(c, "content", None)) == "配置判定用例"
    )
    assert config_button.disabled is True
    assert opened == []


class _FakePage:
    def __init__(self, width=1280, height=900):
        self.width = width
        self.height = height
        self.on_resize = None
        self.dialog = None
        self.popped = False
        self.updates = 0

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        self.popped = True

    def update(self):
        self.updates += 1


def test_case_gate_dialog_sizes_to_content_and_tracks_window_resize():
    """对话框按内容及窗口上限决定尺寸，窗口缩放时动态更新并释放监听。"""
    page = _FakePage()
    task = Task(name="A", case_keys=["test_a.py/test_one", "test_a.py/test_two"])
    saved = []

    plan_view._open_case_gate_dialog(page, task, task.id, CaseGate(), saved.append)

    dialog = page.dialog
    assert dialog is not None and dialog.modal is True
    body = dialog.body
    initial_size = (body.width, body.height)
    assert initial_size[0] >= 400
    assert initial_size[1] > 0

    page.on_resize(SimpleNamespace(width=420, height=360))
    assert (body.width, body.height) == (420 - 96, 360 - 48 - 170)
    assert page.updates == 1

    page.on_resize(SimpleNamespace(width=1280, height=900))
    assert (body.width, body.height) == initial_size

    dialog.dialog_actions[1].on_click(None)  # 取消
    assert page.popped is True
    assert page.on_resize is None


def test_case_gate_dialog_returns_selected_cases_and_rule():
    """对话框保存返回勾选的判定用例与判定方式。"""
    page = _FakePage()
    task = Task(name="A", case_keys=["test_a.py/test_one", "test_a.py/test_two"])
    saved = []
    gate = CaseGate(case_keys=["test_a.py/test_one"], rule=CasePassRule.ALL)

    plan_view._open_case_gate_dialog(page, task, task.id, gate, saved.append)
    dialog = page.dialog
    controls = list(_walk(dialog.content))

    dropdown = next(
        c
        for c in controls
        if type(c).__name__ == "Select"
        and _label_text(getattr(c, "label", None)) == "判定方式"
    )
    dropdown.value = CasePassRule.ANY.value
    dropdown.on_change(SimpleNamespace(control=dropdown))

    second = next(
        c
        for c in controls
        if type(c).__name__ == "Checkbox"
        and _label_text(getattr(c, "label", None)) == "test_a.py/test_two"
    )
    second.value = True
    second.on_change(SimpleNamespace(control=second))

    dialog.dialog_actions[0].on_click(None)  # 保存
    assert saved == [
        CaseGate(
            case_keys=["test_a.py/test_one", "test_a.py/test_two"],
            rule=CasePassRule.ANY,
        )
    ]
    assert page.popped is True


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
        rows = {_row_label(row.controls[0]): row.controls[1] for row in tiles[task.name]}
        assert rows["USER（环境变量）"].label == "单任务值"  # 不在批量值 → 已覆盖
        assert rows["USER（环境变量）"].value == expected  # 默认填入任务默认值
        assert rows["BASE_URL（环境变量）"].label == "单任务覆盖"  # 批量值参数 → 可覆盖


def test_task_selection_disables_add_for_task_without_valid_cases():
    """无有效用例的任务在计划可选列表中禁用“添加”并提示。"""
    script = Script(
        id="script-1",
        name="s",
        cases=[
            CaseSet(title="t.py", cases=[SingleCase(name="c1")]),
        ],
    )
    invalid = Task(
        name="empty",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=[],
    )
    valid = Task(
        name="valid",
        script_id=script.id,
        case_mode=CaseMode.SELECTED,
        case_keys=["t.py/c1"],
    )
    cb = {"task_add": lambda task_id: None}

    layout = plan_view._task_selection_ui(
        TestPlan(), [invalid, valid], cb, scripts=[script]
    )
    controls = list(_walk(layout))
    add_buttons = [
        c
        for c in controls
        if type(c).__name__ == "Button"
        and _label_text(getattr(c, "content", None)) == "添加"
    ]
    assert [button.disabled for button in add_buttons] == [True, False]
    texts = [
        getattr(c, "value", "") or ""
        for c in controls
        if type(c).__name__ == "Text"
    ]
    assert any("不能加入计划" in text for text in texts)


def test_case_gate_dialog_uses_provided_available_keys():
    page = _FakePage()
    task = Task(name="A", case_mode=CaseMode.ALL)
    plan_view._open_case_gate_dialog(
        page,
        task,
        task.id,
        CaseGate(),
        lambda gate: None,
        available_keys=["t.py/c1", "t.py/c2"],
    )
    controls = list(_walk(page.dialog.content))
    labels = [
        _label_text(getattr(c, "label", None))
        for c in controls
        if type(c).__name__ == "Checkbox"
    ]
    assert labels == ["t.py/c1", "t.py/c2"]


def test_floating_action_switches_to_save_cancel_while_editing():
    """右下角悬浮区：列表页为新建按钮，进入编辑后改为保存/取消，退出后恢复新建。"""
    from flet.components.component import Renderer

    component = Renderer().render(lambda: plan_view.PlanView())
    component._before_update_safe()

    def floating():
        return component._b.controls[1]

    def label(button):
        return getattr(getattr(button, "content", None), "value", None)

    assert label(floating().content) == "新建计划"

    floating().content.on_click(None)  # 进入新建计划
    component._before_update_safe()
    save_button, cancel_button = floating().content.controls
    assert [label(save_button), label(cancel_button)] == ["保存", "取消"]

    cancel_button.on_click(None)  # 退出编辑
    component._before_update_safe()
    assert label(floating().content) == "新建计划"


def test_notification_templates_dialog_resizes_with_template_width(monkeypatch):
    """通知模板配置对话框可拖拽缩放；模板编辑框撑满宽度并随对话框尺寸变化。"""
    monkeypatch.setattr(ui_store, "get_dialog_size", lambda key: None)
    page = _FakePage()
    plan = TestPlan(notify_modes=[NotificationMode.PLAN_END])
    saved = []
    plan_view._open_notification_templates_dialog(page, plan, saved.append)

    dialog = page.dialog
    assert dialog is not None and dialog.modal is True
    assert dialog._resize_handles  # 八向拖拽热区：对话框可调整大小
    body = dialog.body
    assert body.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
    assert (body.width, body.height) == (760, 430)

    textareas = [c for c in _walk(body) if type(c).__name__ == "TextField"]
    assert len(textareas) == 1
    assert textareas[0].expand is True  # 宽度随拉伸列/对话框宽度伸缩

    page.on_resize(SimpleNamespace(width=420, height=360))
    assert (body.width, body.height) == (520, 240)

    dialog.dialog_actions[0].on_click(None)  # 保存
    assert saved and saved[0].notify_modes == [NotificationMode.PLAN_END]
