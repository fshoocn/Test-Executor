"""测试页实时刷新订阅生命周期测试。"""

import flet as ft
from flet.components.component import Renderer

from models import TaskResult
from views import test_view
from views.data_table import TableRow


class _FakePage:
    width = 1280
    height = 900
    on_resize = None

    def __init__(self):
        self.dialog = None
        self.popped = False
        self.updates = 0

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        self.popped = True

    def update(self):
        self.updates += 1


def test_format_duration_uses_days_hours_minutes_seconds():
    """测试页任务耗时展示为 天:时:分:秒（0:0:0:23 = 23 秒）。"""
    assert test_view._format_duration(23) == "0:0:0:23"
    assert test_view._format_duration(1 * 3600 + 23 * 60 + 59) == "0:1:23:59"
    assert (
        test_view._format_duration(23 * 86400 + 23 * 3600 + 23 * 60 + 23)
        == "23:23:23:23"
    )
    assert test_view._format_duration(23.9) == "0:0:0:23"  # 不足 1 秒舍去
    assert test_view._format_duration(0) == "0:0:0:0"


def test_paths_cell_is_single_line_ellipsis_and_centered():
    """报告/日志单元格：路径单行省略并居中（可选中文本会忽略 no_wrap 导致换行）。"""
    row = TableRow(
        values={},
        data=TaskResult(
            report_path=r"D:\TestExecutor\data\task_artifacts\pytest_PKI\junit.xml",
            log_dir="",
        ),
    )

    cell = test_view._paths_cell(row)

    assert cell.horizontal_alignment == ft.CrossAxisAlignment.CENTER
    report, log_dir = cell.controls
    assert report.no_wrap is True
    assert report.max_lines == 1
    assert not report.selectable
    assert report.text_align == ft.TextAlign.CENTER
    assert report.tooltip == row.data.report_path
    assert log_dir.value == "—"
    assert log_dir.max_lines == 1


def test_open_logs_dialog_shows_full_log_and_closes():
    page = _FakePage()
    lines = ["line 1", "line 2", "line 3"]

    test_view._open_logs_dialog(page, lines)

    dialog = page.dialog
    assert dialog is not None
    assert "执行日志（3 行）" in dialog.dialog_title.value
    body = dialog.body.content
    assert body.scroll is not None
    assert "line 1" in body.controls[0].value
    dialog.dialog_actions[0].on_click(None)
    assert page.popped is True


def test_test_view_subscribes_on_mount_and_unsubscribes_on_cleanup(monkeypatch):
    effects = []
    subscribed = []
    unsubscribed = []

    monkeypatch.setattr(
        test_view.ft,
        "use_effect",
        lambda setup, dependencies=None, cleanup=None: effects.append(
            (setup, dependencies, cleanup)
        ),
    )
    monkeypatch.setattr(test_view.run_store, "subscribe", subscribed.append)
    monkeypatch.setattr(
        test_view.run_store,
        "unsubscribe",
        lambda callback: unsubscribed.append(callback),
    )
    monkeypatch.setattr(test_view.run_store, "get_current", lambda: None)

    component = Renderer().render(lambda: test_view.TestView())
    component._before_update_safe()

    assert len(effects) == 1
    setup, dependencies, cleanup = effects[0]
    assert dependencies == []
    assert cleanup is None
    assert subscribed == []  # 订阅必须发生在挂载 effect 中，而不是渲染期间

    cleanup_fn = setup()
    assert len(subscribed) == 1
    assert callable(cleanup_fn)
    cleanup_fn()
    assert unsubscribed == [subscribed[0]]
