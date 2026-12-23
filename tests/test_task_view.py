"""任务页表单的测试：用例范围模式与筛选工具栏。"""

from collections import defaultdict
from types import SimpleNamespace

import flet_shadcn_ui as shad

from models import (
    CaseMode,
    CaseSet,
    Script,
    SingleCase,
    Task,
)
from services.scripts.case_filter import iter_cases, selected_case_items
from views import task_view


def _walk_controls(node):
    yield node
    content = getattr(node, "content", None)
    if content is not None:
        yield from _walk_controls(content)
    for child in getattr(node, "controls", None) or []:
        yield from _walk_controls(child)


def test_task_form_all_mode_shows_all_cases_without_case_table():
    """全部用例模式不构建万级用例表，只显示动态全部用例摘要。"""
    script = Script(
        id="script-1",
        name="s",
        cases=[
            CaseSet(title="t.py", cases=[SingleCase(name="c1"), SingleCase(name="c2")])
        ],
    )
    draft = Task(
        name="t",
        script_id=script.id,
        script_name=script.name,
        script_path="tests/s",
        case_mode=CaseMode.ALL,
    )
    cb = defaultdict(lambda: (lambda e=None: None))
    form = task_view._task_form(
        "编辑任务",
        draft,
        [script],
        [],
        [],
        {"case": "", "set": "", "desc": "", "tag": ""},
        [],
        [],
        [],
        False,
        "",
        "",
        False,
        cb,
        all_case_count=2,
    )
    controls = list(_walk_controls(form))
    texts = [getattr(c, "value", "") for c in controls if type(c).__name__ == "Text"]
    assert any("全部用例" in str(text) for text in texts)
    assert not any(type(c).__name__ == "DataTable" for c in controls)


def test_task_form_selected_mode_shows_redesigned_filter_toolbar(monkeypatch):
    """任务编辑页提供统一搜索、重置筛选、查看已选与清空已选。"""
    table_kwargs = {}

    def fake_table(**kwargs):
        table_kwargs.update(kwargs)
        return shad.Card(content=None)

    monkeypatch.setattr(task_view, "DataTable", fake_table)
    script = Script(
        id="script-1",
        name="s",
        cases=[
            CaseSet(
                title="t.py",
                cases=[
                    SingleCase(name="c1", tags=["smoke"], description="登录"),
                    SingleCase(name="c2", tags=["perf"], description="支付"),
                ],
            )
        ],
    )
    case_items = iter_cases(script.cases)
    draft = Task(
        name="t",
        script_id=script.id,
        script_name=script.name,
        script_path="tests/s",
        case_mode=CaseMode.SELECTED,
        case_keys=[case_items[0].key],
    )
    cb = defaultdict(lambda: (lambda e=None: None))
    form = task_view._task_form(
        "编辑任务",
        draft,
        [script],
        [item.key for item in case_items],
        case_items,
        {"case": "", "set": "", "desc": "", "tag": ""},
        ["smoke", "perf"],
        ["t.py"],
        [],
        False,
        "",
        "",
        False,
        cb,
    )
    controls = list(_walk_controls(form))
    texts = [getattr(c, "value", "") for c in controls if type(c).__name__ == "Text"]
    badge_texts = [
        str(getattr(c, "content", "") or "")
        for c in controls
        if type(c).__name__ == "Badge"
    ]
    assert "搜索用例" in texts
    assert any("筛选结果 2 / 2 条" in text for text in badge_texts)
    assert not any("仅看已选" in str(text) for text in texts + badge_texts)
    button_labels = [
        getattr(getattr(c, "content", None), "value", None)
        for c in controls
        if type(c).__name__ == "Button"
    ]
    assert {
        "重置筛选",
        "查看已选（1）",
        "追加全选筛选结果",
        "清除筛选结果",
        "清空已选",
    } <= set(button_labels)
    # 用例表随页面滚动，不创建内部滚动容器（避免吞掉鼠标滚轮）
    assert "height" not in table_kwargs
    assert table_kwargs.get("render_batch_size") == 50


class _FakePage:
    width = 1280
    height = 900
    on_resize = None

    def __init__(self):
        self.dialog = None
        self.updates = 0

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        pass

    def update(self):
        self.updates += 1


def test_open_selected_cases_dialog_lists_and_searches_selected_items():
    script = Script(
        cases=[
            CaseSet(
                title="t.py",
                cases=[SingleCase(name="c1"), SingleCase(name="c2")],
            )
        ]
    )
    items = iter_cases(script.cases)
    selected = selected_case_items(items, [items[0].key, "old/removed"])
    page = _FakePage()

    task_view._open_selected_cases_dialog(
        page, selected, known_keys={item.key for item in items}
    )

    dialog = page.dialog
    assert dialog is not None
    assert "已勾选用例（2 条）" in dialog.dialog_title.value
    body = dialog.body.content
    search, count_text, list_holder = body.controls
    assert count_text.value == "显示 2 / 2 条匹配（已选共 2 条）"
    assert search.label == "在已选用例中搜索"
    rows = list_holder.content.controls[0].controls
    assert len(rows) == 3  # 表头 + 2 条

    search._field.on_change(
        SimpleNamespace(control=SimpleNamespace(value="c1"))
    )
    assert count_text.value == "显示 1 / 1 条匹配（已选共 2 条）"
    assert len(list_holder.content.controls[0].controls) == 2  # 表头 + 1 条
    assert page.updates == 1


def test_floating_action_switches_to_save_cancel_while_editing():
    """右下角悬浮区：列表页为新增按钮，进入编辑后改为保存/取消，退出后恢复新增。"""
    from flet.components.component import Renderer

    component = Renderer().render(lambda: task_view.TaskView())
    component._before_update_safe()

    def floating():
        return component._b.controls[1]

    def label(button):
        return getattr(getattr(button, "content", None), "value", None)

    assert label(floating().content) == "新增任务"

    floating().content.on_click(None)  # 进入新增任务
    component._before_update_safe()
    save_button, cancel_button = floating().content.controls
    assert [label(save_button), label(cancel_button)] == ["保存", "取消"]

    cancel_button.on_click(None)  # 退出编辑
    component._before_update_safe()
    assert label(floating().content) == "新增任务"
