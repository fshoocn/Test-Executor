"""任务页执行参数选项添加行的测试：自定义与内置选项分开提供。"""

from collections import defaultdict
from types import SimpleNamespace

import flet_shadcn_ui as shad

from models import (
    CaseMode,
    CaseSet,
    ParamKind,
    ParamSource,
    PytestOption,
    Script,
    SingleCase,
    Task,
    TaskParam,
)
from services.scripts.case_filter import iter_cases, selected_case_items
from views import task_view
from views.task_view import _option_add_row


def _row(draft, discovered, discovering=False):
    return _option_add_row(
        draft,
        discovered,
        discovering,
        cb={"option_add": lambda e: None},
    )


def test_option_add_row_separates_custom_and_builtin():
    draft = Task(name="t", params=[])
    discovered = [PytestOption(name="--nofarm", kind=ParamKind.FLAG, help="使用非Farm环境")]
    row = _row(draft, discovered)

    labels = [getattr(c.label, "value", c.label) for c in row.controls]
    assert labels == ["脚本自定义选项", "pytest 内置选项"]

    custom_dd, builtin_dd = row.controls
    assert [o.value for o in custom_dd.options] == ["--nofarm"]
    assert "--nofarm" not in [o.value for o in builtin_dd.options]
    assert "--html" in [o.value for o in builtin_dd.options]


def test_option_add_row_hides_already_added_options():
    draft = Task(
        name="t",
        params=[
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG),
            TaskParam(name="--html", source=ParamSource.OPTION, kind=ParamKind.VALUE),
        ],
    )
    discovered = [PytestOption(name="--nofarm", kind=ParamKind.FLAG)]
    custom_dd, builtin_dd = _row(draft, discovered).controls

    assert custom_dd.options == []
    assert "--html" not in [o.value for o in builtin_dd.options]


def test_option_add_row_disables_custom_dropdown_without_options():
    draft = Task(name="t", params=[])
    custom_dd, _ = _row(draft, []).controls
    assert custom_dd.disabled is True

    custom_dd, _ = _row(draft, [], discovering=True).controls
    assert custom_dd.disabled is True
    assert "正在解析" in custom_dd.placeholder

    custom_dd, _ = _row(draft, [PytestOption(name="--x")]).controls
    assert custom_dd.disabled is False


def test_option_add_row_shows_discover_error():
    """解析失败时不静默置灰：展示失败原因，内置选项栏不受影响。"""
    draft = Task(name="t", params=[])
    col = _option_add_row(
        draft,
        [],
        discovering=False,
        cb={"option_add": lambda e: None},
        error="脚本 conftest.py 加载失败：ModuleNotFoundError: No module named 'paramiko'",
    )
    assert type(col).__name__ == "Column"
    row, hint = col.controls
    assert isinstance(hint, shad.Alert)
    assert hint.variant == shad.AlertVariant.DESTRUCTIVE
    assert "paramiko" in hint.description
    assert row.controls[0].disabled is True  # 自定义栏禁用并附带原因
    assert row.controls[1].disabled is not True  # 内置选项仍可选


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
    assert "已勾选用例（2 条）" in dialog.title.value
    body = dialog.content.content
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
