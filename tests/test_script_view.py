import flet as ft

from models import CaseSet, Script, SingleCase
from views import script_view
from views.data_table import flatten_rows
from views.script_view import _case_rows, _group_keys


def test_group_keys_expand_all_case_sets_for_tree_rows():
    cases = [
        CaseSet(
            title="Diagnotics_Test",
            cases=[
                CaseSet(
                    title="x2701",
                    cases=[SingleCase(name="XM_Diagnostic_FUNC_001")],
                )
            ],
        )
    ]

    keys = _group_keys(cases, "0/")
    rows = _case_rows(cases, prefix="0/")

    assert keys == ["0/0", "0/0.0"]
    assert [r.key for r in rows] == ["0/0"]
    assert [r.key for r in rows[0].children] == ["0/0.0"]
    assert [r.key for r in rows[0].children[0].children] == ["0/0.0.0"]
    # 全部展开时摊平可见
    flat = flatten_rows(rows, keys)
    assert [f.row.key for f in flat] == ["0/0", "0/0.0", "0/0.0.0"]


def test_script_item_builds_content_only_when_expanded(monkeypatch):
    """折叠脚本不构建内部编辑区与用例表，展开时才构建。"""
    calls = []
    monkeypatch.setattr(
        script_view,
        "_cases_table",
        lambda *args, **kwargs: (calls.append((args, kwargs)), ft.Text("table"))[1],
    )
    script = Script(name="S", cases=[SingleCase(name="case_a")])

    collapsed = script_view._script_item(
        0,
        script,
        lambda *args: None,
        [],
        lambda _: None,
        lambda _: None,
        expanded=False,
    )
    assert calls == []
    assert isinstance(collapsed.content, ft.Container)
    assert collapsed.content.content is None

    expanded = script_view._script_item(
        0,
        script,
        lambda *args: None,
        [],
        lambda _: None,
        lambda _: None,
        expanded=True,
    )
    assert len(calls) == 1
    assert isinstance(expanded.content, ft.Column)


def test_cases_table_enables_batch_rendering(monkeypatch):
    """脚本用例表传 render_batch_size，避免一次性构建大量行控件。"""
    kwargs = {}

    def fake_datatable(**kw):
        kwargs.update(kw)
        return ft.Text("table")

    monkeypatch.setattr(script_view, "DataTable", fake_datatable)
    script_view._cases_table(Script(name="S"), [], lambda _: None)

    assert kwargs["render_batch_size"] == 200
