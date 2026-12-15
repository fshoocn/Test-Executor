"""DataTable 组件纯逻辑测试：树形摊平、手风琴展开、排序、选中收集、懒加载。"""

import flet as ft

from views.data_table import (
    TableRow,
    _body_control,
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


def test_body_control_uses_lazy_listview_when_height_fixed():
    """固定高度表体使用 ListView 按需构建可见行；无高度时仍用 Column 随页面滚动。"""
    rows = [ft.Text("a"), ft.Text("b")]

    body = _body_control(rows, 320, 42)
    assert isinstance(body, ft.ListView)
    assert body.build_controls_on_demand is True
    assert body.item_extent == 42
    assert body.expand is True
    assert body.controls == rows

    column = _body_control(rows, None, 42)
    assert isinstance(column, ft.Column)


def test_sort_rows_handles_strings_and_none():
    rows = [
        TableRow(key="a", values={"s": "banana"}),
        TableRow(key="b", values={"s": "apple"}),
        TableRow(key="c", values={"s": None}),
    ]
    asc = sort_rows(rows, "s", "asc")
    assert [r.key for r in asc] == ["b", "a", "c"]  # None 排最后
