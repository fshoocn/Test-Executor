"""DataTable 组件测试：纯逻辑、Shadcn Table 映射与分批渲染。"""

import flet as ft
import flet_shadcn_ui as shad
from flet.components.component import Renderer
from flet_shadcn_ui import Table as ShadTable
from flet_shadcn_ui import TableColumn as ShadTableColumn

from views.data_table import (
    DataTable,
    TableColumn,
    TableRow,
    _shad_columns,
    _shad_rows,
    collect_keys,
    flatten_rows,
    group_keys,
    paginate_rows,
    select_visible,
    sort_rows,
    toggle_expand,
)


def _tree() -> list[TableRow]:
    """两层嵌套分组：A(a1,a2) / B(b1)，B 内再嵌套 C(c1)。"""
    return [
        TableRow(
            key="A",
            values={"name": "A"},
            children=[
                TableRow(key="a1", values={"name": "a1"}),
                TableRow(key="a2", values={"name": "a2"}),
            ],
        ),
        TableRow(
            key="B",
            values={"name": "B"},
            children=[
                TableRow(
                    key="b1",
                    values={"name": "b1"},
                    children=[TableRow(key="c1", values={"name": "c1"})],
                )
            ],
        ),
    ]


def test_flatten_respects_expanded_and_depth():
    rows = _tree()
    # 全部收起：只见两个顶层分组
    flat = flatten_rows(rows, set())
    assert [(f.row.key, f.depth, f.is_group, f.is_open) for f in flat] == [
        ("A", 0, True, False),
        ("B", 0, True, False),
    ]
    # 展开 A：a1/a2 出现且深度 +1
    flat = flatten_rows(rows, {"A"})
    assert [(f.row.key, f.depth) for f in flat] == [
        ("A", 0), ("a1", 1), ("a2", 1), ("B", 0),
    ]
    # 嵌套展开 A + b1（需先展开 B）
    flat = flatten_rows(rows, {"B", "b1"})
    assert [(f.row.key, f.depth) for f in flat] == [
        ("A", 0), ("B", 0), ("b1", 1), ("c1", 2),
    ]
    assert flat[-1].is_group is False


def test_group_keys_collects_nested_groups():
    assert group_keys(_tree()) == {"A", "B", "b1"}


def test_collect_keys_selectable_only():
    rows = _tree()
    rows[0].children[0].selectable = False
    assert collect_keys(rows) == {"A", "a2", "B", "b1", "c1"}
    assert collect_keys(rows, selectable_only=False) == {"A", "a1", "a2", "B", "b1", "c1"}


def test_select_visible_keeps_hidden_selections():
    """表头全选/全不选只动可见行；被过滤掉的已选用例保持不变。"""
    hidden_selected = {"h1"}
    visible = {"a1", "a2"}
    assert select_visible(hidden_selected, visible, True) == {"h1", "a1", "a2"}
    assert select_visible({"h1", "a1", "x"}, visible, False) == {"h1", "x"}


def test_toggle_expand_and_accordion():
    rows = _tree()
    # 展开 / 再点收起
    assert toggle_expand(set(), "A", rows) == {"A"}
    assert toggle_expand({"A"}, "A", rows) == set()
    # 手风琴：展开 B 时收起同级 A
    assert toggle_expand({"A"}, "B", rows, accordion=True) == {"B"}
    # 手风琴只影响同级：展开 b1（B 的子级）不动 A
    assert toggle_expand({"A", "B"}, "b1", rows, accordion=True) == {"A", "B", "b1"}


def test_sort_rows_by_value_and_per_level():
    rows = [
        TableRow(key="x", values={"n": 2}, children=[
            TableRow(key="x2", values={"n": 20}),
            TableRow(key="x1", values={"n": 10}),
        ]),
        TableRow(key="y", values={"n": 1}),
    ]
    asc = sort_rows(rows, "n", "asc")
    assert [r.key for r in asc] == ["y", "x"]
    assert [r.key for r in asc[1].children] == ["x1", "x2"]  # 逐层排序
    desc = sort_rows(rows, "n", "desc")
    assert [r.key for r in desc] == ["x", "y"]


def test_paginate_rows_limits_rendered_rows_and_reports_remaining():
    """分批渲染：按上限切片并返回剩余条数；limit=None 时返回全部。"""
    flat = flatten_rows(_tree(), set())
    shown, remaining = paginate_rows(flat, 1)
    assert [fr.row.key for fr in shown] == ["A"]
    assert remaining == 1

    all_rows, remaining = paginate_rows(flat, None)
    assert [fr.row.key for fr in all_rows] == ["A", "B"]
    assert remaining == 0


def test_shad_columns_map_fill_alignment_and_selection_header():
    """列定义映射到 Shadcn TableColumn：多选列在前，fill/对齐保持不变。"""
    columns = _shad_columns(
        [TableColumn("名称", "name", width=200, fill=True, align="center")],
        selectable=True,
        all_checked=True,
        some_checked=False,
        current_sort=("name", "asc"),
        on_sort_click=lambda prop: None,
        on_header_check=lambda e: None,
    )

    assert len(columns) == 2
    assert isinstance(columns[0], ShadTableColumn)
    assert columns[0].width == 56
    assert isinstance(columns[0].header, ft.Container)
    assert columns[1].width == 200
    assert columns[1].fill is True
    assert columns[1].alignment == ft.Alignment.CENTER


def test_shad_rows_add_checkbox_and_tree_cell():
    """勾选列用 Shadcn Checkbox；树形列保留缩进/展开箭头控件。"""
    rows = flatten_rows(_tree(), {"A"})
    result = _shad_rows(
        rows,
        [TableColumn("名称", "name", tree=True)],
        selectable=True,
        selected={"A"},
        on_toggle=lambda key: None,
        on_check=lambda key, value: None,
    )

    assert len(result) == 4
    checkbox = result[0].cells[0].content
    assert isinstance(checkbox, shad.Checkbox)
    assert checkbox.value is True
    assert checkbox.data == "A"
    assert isinstance(result[0].cells[1].content, ft.Row)


def test_datatable_renders_shad_table_with_pinned_header():
    """DataTable 直接使用 Shadcn Table：固定高度时固定表头。"""

    @ft.component
    def _wrap():
        return DataTable(
            columns=[TableColumn("名称", "name", width=200)],
            rows=[TableRow(key="row-1", values={"name": "x"})],
            height=200,
        )

    rendered = Renderer().render(_wrap)
    rendered._before_update_safe()
    data_table = rendered._b
    data_table._before_update_safe()
    table = data_table._b.content
    assert isinstance(table, ShadTable)
    assert table.height == 200
    assert table.pinned_row_count == 1
    assert len(table.rows) == 1
    assert len(table.columns) == 1


def test_sort_rows_handles_strings_and_none():
    rows = [
        TableRow(key="a", values={"s": "banana"}),
        TableRow(key="b", values={"s": "apple"}),
        TableRow(key="c", values={"s": None}),
    ]
    asc = sort_rows(rows, "s", "asc")
    assert [r.key for r in asc] == ["b", "a", "c"]  # None 排最后
