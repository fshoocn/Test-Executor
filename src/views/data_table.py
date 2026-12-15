"""通用表格组件：对标 Element Plus ``el-table`` 的主要能力。

- **自适应列宽**：列定义 ``width`` 为最小宽；``fill=True`` 的弹性列均分剩余宽度、
  无上限；表格自动撑满可用宽度
- **溢出滚动**：窗口窄于各列最小宽之和时表格自动横向滚动（出现滚动条）；
  给定 ``height`` 后表体纵向滚动、表头固定，并通过 Flet ``ListView`` 的
  ``build_controls_on_demand`` 按需构建可见行
- **分批渲染**：未指定固定高度的大表可传 ``render_batch_size``，只先构建前 N 行，
  底部提供“点击加载更多”逐批追加，避免一次性创建大量行控件
- **手风琴分组**：任意行通过 ``children`` 挂子行即成分组行，支持任意层级嵌套；
  点击分组行（或行首箭头）展开/收起；``accordion=True`` 时同级只展开一个
- **排序**：点击列头在 升序 → 降序 → 取消 之间循环（树形数据按层内排序）
- **多选**：``selectable=True`` 显示复选框列 + 表头全选（支持半选态）；
  支持受控（``selected_keys`` + ``on_select_change``）与非受控两种模式
- **斑马纹** ``stripe``、**空数据文案** ``empty_text``、**加载中** ``loading``、
  **汇总行** ``footer``、**行点击** ``on_row_click``、**自定义单元格** ``formatter``、
  **溢出省略 + 悬停提示** ``tooltip``

未支持（暂未需要）：多级表头、拖拽调列宽、固定左右列、列筛选器。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

import flet as ft

__all__ = [
    "DataTable",
    "FlatRow",
    "TableColumn",
    "TableRow",
    "collect_keys",
    "flatten_rows",
    "group_keys",
    "paginate_rows",
    "sort_rows",
    "toggle_expand",
]

_ALIGN = {
    "start": ft.Alignment.CENTER_LEFT,
    "center": ft.Alignment.CENTER,
    "end": ft.Alignment.CENTER_RIGHT,
}

_TEXT_ALIGN = {
    "start": ft.TextAlign.LEFT,
    "center": ft.TextAlign.CENTER,
    "end": ft.TextAlign.RIGHT,
}

_SELECT_COL_WIDTH = 56  # 复选框列宽（含表头全选框）
_ARROW_WIDTH = 22  # 分组行首箭头占位宽；叶子行同宽占位保证名字对齐
_INDENT_WIDTH = 20  # 每级缩进宽
_ROW_PADDING = 10  # 单元格左右内边距


@dataclass
class TableColumn:
    """表格列定义。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    title: str = ""
    prop: str = ""  # 取值键（row.values[prop]，排序也用它）
    width: int = 120  # 最小列宽（fill 列超宽时拉伸）
    fill: bool = False  # 弹性列：均分剩余宽度、无上限
    align: str = "start"  # start / center / end
    sortable: bool = False  # 点击列头循环排序
    tree: bool = False  # 树形列：渲染缩进 + 展开箭头（每表至多一列）
    tooltip: bool = True  # 单行溢出省略 + 悬停提示
    formatter: Callable[[TableRow], str | ft.Control] | None = None


@dataclass
class TableRow:
    """表格行：``children`` 非空即为分组行（手风琴），可任意嵌套。"""

    __test__ = False

    key: str = ""  # 唯一标识（展开/选中状态以它为准，须唯一）
    values: dict[str, Any] = field(default_factory=dict)  # prop -> 值
    children: list[TableRow] = field(default_factory=list)  # 嵌套分组
    selectable: bool = True  # 是否可勾选
    data: Any = None  # 附带任意业务数据（如列表索引）


@dataclass
class FlatRow:

    """展开状态下的可见行（含层级信息）。"""

    __test__ = False

    row: TableRow
    depth: int = 0
    is_group: bool = False
    is_open: bool = False


# ---------------- 纯逻辑（可单测） ----------------


def group_keys(rows: Iterable[TableRow]) -> set[str]:
    """递归收集所有分组行（有 children 的行）的 key。"""
    keys: set[str] = set()

    def walk(items: Iterable[TableRow]) -> None:
        for r in items:
            if r.children:
                keys.add(r.key)
                walk(r.children)

    walk(rows)
    return keys


def collect_keys(rows: Iterable[TableRow], selectable_only: bool = True) -> set[str]:
    """递归收集行 key（默认仅可勾选行），用于表头全选。"""
    keys: set[str] = set()

    def walk(items: Iterable[TableRow]) -> None:
        for r in items:
            if not selectable_only or r.selectable:
                keys.add(r.key)
            walk(r.children)

    walk(rows)
    return keys


def select_visible(current: set[str], visible: set[str], value: bool) -> set[str]:
    """表头全选只增删可见行，保留被过滤掉的已选 key。"""
    return current | visible if value else current - visible


def flatten_rows(
    rows: Iterable[TableRow], expanded: Iterable[str] = ()
) -> list[FlatRow]:
    """按展开状态把树形行摊平为可见行列表（含层级/分组信息）。"""
    expanded = set(expanded)
    out: list[FlatRow] = []

    def walk(items: Iterable[TableRow], depth: int) -> None:
        for r in items:
            is_group = bool(r.children)
            is_open = is_group and r.key in expanded
            out.append(FlatRow(row=r, depth=depth, is_group=is_group, is_open=is_open))
            if is_open:
                walk(r.children, depth + 1)

    walk(rows, 0)
    return out


def paginate_rows(
    rows: Iterable[FlatRow], limit: int | None
) -> tuple[list[FlatRow], int]:
    """按渲染上限切片可见行，返回（本次渲染行, 剩余未渲染行数）。"""
    items = list(rows)
    if limit is None:
        return items, 0
    shown = items[: max(0, limit)]
    return shown, len(items) - len(shown)


def _body_control(
    body_rows: list[ft.Control], height: float | None, row_height: float
) -> ft.Control:
    """表体容器：固定高度用 ListView 懒构建可见行，否则用 Column 跟随页面滚动。"""
    if height:
        return ft.ListView(
            controls=body_rows,
            spacing=0,
            item_extent=row_height,
            build_controls_on_demand=True,
            expand=True,
        )
    return ft.Column(body_rows, spacing=0)


def _sibling_keys(rows: list[TableRow], key: str) -> list[str]:
    """找 key 所在层级的全部兄弟 key（含自身）；找不到返回空。"""
    for r in rows:
        if r.key == key:
            return [x.key for x in rows]
        found = _sibling_keys(r.children, key)
        if found:
            return found
    return []


def toggle_expand(
    expanded: Iterable[str], key: str, rows: Iterable[TableRow], accordion: bool = False
) -> set[str]:
    """切换分组展开状态；手风琴模式下展开时收起同级其它分组。"""
    updated = set(expanded)
    if key in updated:
        updated.discard(key)
    else:
        if accordion:
            for sibling in _sibling_keys(list(rows), key):
                updated.discard(sibling)
        updated.add(key)
    return updated


def _sort_key(row: TableRow, prop: str) -> tuple:
    value = row.values.get(prop)
    if isinstance(value, bool):
        return (0, float(value), "")
    if isinstance(value, (int, float)):
        return (0, float(value), "")
    if value is None:
        return (2, 0.0, "")
    return (1, 0.0, str(value))


def sort_rows(
    rows: Iterable[TableRow], prop: str, order: str = "asc"
) -> list[TableRow]:
    """按列排序（树形数据逐层排序，稳定）。"""
    result: list[TableRow] = []
    for r in rows:
        children = sort_rows(r.children, prop, order) if r.children else r.children
        result.append(replace(r, children=children))
    result.sort(key=lambda r: _sort_key(r, prop), reverse=(order == "desc"))
    return result


# ---------------- 控件渲染 ----------------


def _plain_text(value: str, col: TableColumn, bold: bool = False) -> ft.Text:
    return ft.Text(
        value,
        size=13,
        weight=ft.FontWeight.BOLD if bold else None,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
        tooltip=value if (col.tooltip and value) else None,
        text_align=_TEXT_ALIGN.get(col.align, ft.TextAlign.LEFT),
    )


def _display(col: TableColumn, fr: FlatRow) -> ft.Control:
    """单元格显示内容：formatter 优先，否则取 values[prop]。"""
    row = fr.row
    raw = row.values.get(col.prop, "")
    if col.formatter is not None:
        content = col.formatter(row)
        if isinstance(content, str):
            return _plain_text(content, col, bold=fr.is_group)
        return content
    return _plain_text("" if raw is None else str(raw), col, bold=fr.is_group)


def _cell(col: TableColumn, fr: FlatRow, on_toggle) -> ft.Control:
    content = _display(col, fr)
    if not col.tree:
        return content

    # 树形列：缩进 +（分组行）展开箭头
    parts: list[ft.Control] = [ft.Container(width=fr.depth * _INDENT_WIDTH)]
    if fr.is_group:
        icon = (
            ft.Icons.KEYBOARD_ARROW_DOWN if fr.is_open else ft.Icons.KEYBOARD_ARROW_RIGHT
        )
        parts.append(
            ft.Container(
                content=ft.Icon(icon, size=18),
                ink=True,
                border_radius=4,
                padding=2,
                on_click=lambda e, k=fr.row.key: on_toggle(k),
            )
        )
    else:
        parts.append(ft.Container(width=_ARROW_WIDTH))
    parts.append(content)
    return ft.Row(
        parts,
        spacing=4,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _row_cells(
    fr: FlatRow,
    columns: list[TableColumn],
    widths: list[int],
    on_toggle,
) -> list[ft.Control]:
    return [
        ft.Container(
            content=_cell(col, fr, on_toggle),
            width=w,
            padding=ft.Padding(left=_ROW_PADDING, right=_ROW_PADDING),
            alignment=_ALIGN.get(col.align),
        )
        for col, w in zip(columns, widths, strict=True)
    ]


@ft.component
def DataTable(
    columns: list[TableColumn],
    rows: list[TableRow],
    *,
    height: float | None = None,  # 固定高度 → 表体滚动、表头固定
    selectable: bool = False,  # 多选（复选框列 + 表头全选）
    selected_keys: Iterable[str] | None = None,  # 受控选中；None → 非受控
    on_select_change: Callable[[set[str]], None] | None = None,
    expanded_keys: Iterable[str] | None = None,  # 受控展开；None → 非受控
    on_expand_change: Callable[[set[str]], None] | None = None,
    default_expand_all: bool = False,  # 非受控展开的初始值：全部展开
    accordion: bool = False,  # 手风琴：同级只展开一个
    sort: tuple[str, str] | None = None,  # 受控排序 (prop, "asc"/"desc")；None → 非受控
    on_sort_change: Callable[[tuple[str, str] | None], None] | None = None,
    stripe: bool = True,  # 斑马纹
    empty_text: str = "暂无数据",
    loading: bool = False,  # 加载中（表体上叠加载动画）
    footer: list[str | ft.Control] | None = None,  # 汇总行（每列一项）
    on_row_click: Callable[[TableRow], None] | None = None,
    row_height: float = 42,
    render_batch_size: int | None = None,  # 分批渲染每批行数；None=不限制
    expand: bool = True,
) -> ft.Control:
    """通用表格。``columns`` 列定义 + ``rows`` 行数据（``children`` 即分组，可嵌套）。"""

    # ---- 非受控状态（受控时以外部传入值为准） ----
    _expanded, _set_expanded = ft.use_state(None)  # set[str] | None
    _selected, _set_selected = ft.use_state(None)  # set[str] | None
    _sort, _set_sort = ft.use_state(None)  # (prop, order) | None
    _avail, _set_avail = ft.use_state(0.0)  # 可用宽度（自适应列宽用）
    batch_size = (
        render_batch_size if render_batch_size and render_batch_size > 0 else None
    )
    _limit, _set_limit = ft.use_state(batch_size)  # 分批渲染当前已加载行数

    def _cur_expanded() -> set[str]:
        if expanded_keys is not None:
            return set(expanded_keys)
        if _expanded is not None:
            return _expanded
        return group_keys(rows) if default_expand_all else set()

    def _cur_selected() -> set[str]:
        if selected_keys is not None:
            return set(selected_keys)
        return _selected if _selected is not None else set()

    def _cur_sort() -> tuple[str, str] | None:
        return sort if sort is not None else _sort

    # ---- 展开切换 ----
    def on_toggle(key: str) -> None:
        new = toggle_expand(_cur_expanded(), key, rows, accordion)
        if on_expand_change is not None:
            on_expand_change(new)
        if expanded_keys is None:
            _set_expanded(new)

    # ---- 选中 ----
    def on_check(key: str, value: bool) -> None:
        new = _cur_selected()
        if value:
            new.add(key)
        else:
            new.discard(key)
        _emit_selected(new)

    def on_header_check(e) -> None:
        # 全选框：未全选 → 全选；已全选 → 全不选（半选态点击同全选）
        visible = collect_keys(rows)
        on_check_all(not (visible and visible <= _cur_selected()))

    def on_check_all(value: bool) -> None:
        visible = collect_keys(rows)
        _emit_selected(select_visible(_cur_selected(), visible, value))

    def _emit_selected(new: set[str]) -> None:
        if on_select_change is not None:
            on_select_change(set(new))
        if selected_keys is None:
            _set_selected(set(new))

    # ---- 排序 ----
    def on_sort_click(prop: str) -> None:
        current = _cur_sort()
        if current is None or current[0] != prop:
            new: tuple[str, str] | None = (prop, "asc")
        elif current[1] == "asc":
            new = (prop, "desc")
        else:
            new = None
        if on_sort_change is not None:
            on_sort_change(new)
        if sort is None:
            _set_sort(new)

    # ---- 列宽：最小宽之和之外的剩余宽度由 fill 列均分（无上限） ----
    selectable_width = _SELECT_COL_WIDTH if selectable else 0
    min_total = selectable_width + sum(c.width for c in columns)
    available = _avail if _avail > 0 else min_total
    table_width = max(available, min_total)
    fill_cols = [i for i, c in enumerate(columns) if c.fill]
    if fill_cols:
        extra = table_width - min_total
        base, rem = divmod(extra, len(fill_cols))
        widths = [
            c.width + (base + (rem if i == fill_cols[0] else 0)) if c.fill else c.width
            for i, c in enumerate(columns)
        ]
    else:
        widths = [c.width for c in columns]

    # ---- 行数据（排序后摊平） ----
    ordered = rows
    current_sort = _cur_sort()
    if current_sort is not None:
        ordered = sort_rows(rows, current_sort[0], current_sort[1])
    expanded = _cur_expanded()
    flat = flatten_rows(ordered, expanded)
    render_limit = (
        (_limit if _limit is not None else batch_size)
        if batch_size is not None
        else None
    )
    shown_flat, remaining = paginate_rows(flat, render_limit)

    # ---- 表头 ----
    header_cells: list[ft.Control] = []
    if selectable:
        all_keys = collect_keys(rows)
        selected = _cur_selected()
        all_checked = bool(all_keys) and all_keys <= selected
        some_checked = bool(selected) and not all_checked
        header_cells.append(
            ft.Container(
                content=ft.Checkbox(
                    value=True if all_checked else (None if some_checked else False),
                    tristate=True,
                    on_change=on_header_check,
                ),
                width=_SELECT_COL_WIDTH,
                padding=ft.Padding(left=_ROW_PADDING, right=_ROW_PADDING),
            )
        )
    for col, w in zip(columns, widths, strict=True):
        if col.sortable:
            current = _cur_sort()
            icon = None
            if current is not None and current[0] == col.prop:
                icon = ft.Icon(
                    ft.Icons.ARROW_UPWARD
                    if current[1] == "asc"
                    else ft.Icons.ARROW_DOWNWARD,
                    size=13,
                    color=ft.Colors.BLUE,
                )
            header = ft.Row(
                [
                    ft.Text(col.title, size=13, weight=ft.FontWeight.BOLD),
                    icon
                    or ft.Icon(ft.Icons.UNFOLD_MORE, size=13, color=ft.Colors.GREY_400),
                ],
                spacing=4,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
            header_ctl = ft.Container(
                content=header,
                ink=True,
                border_radius=4,
                padding=4,
                on_click=lambda e, p=col.prop: on_sort_click(p),
            )
        else:
            header_ctl = ft.Text(col.title, size=13, weight=ft.FontWeight.BOLD)
        header_cells.append(
            ft.Container(
                content=header_ctl,
                width=w,
                padding=ft.Padding(left=_ROW_PADDING, right=_ROW_PADDING),
                alignment=_ALIGN.get(col.align),
            )
        )
    header = ft.Container(
        content=ft.Row(header_cells, spacing=0, tight=True),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.GREY),
        height=row_height + 6,
    )

    # ---- 表体 ----
    selected = _cur_selected()
    body_rows: list[ft.Control] = []
    for i, fr in enumerate(shown_flat):
        cells = _row_cells(fr, columns, widths, on_toggle)
        if selectable:
            key = fr.row.key
            cells.insert(
                0,
                ft.Container(
                    content=ft.Checkbox(
                        value=key in selected,
                        disabled=not fr.row.selectable,
                        on_change=lambda e, k=key: on_check(k, bool(e.control.value)),
                    ),
                    width=_SELECT_COL_WIDTH,
                    padding=ft.Padding(left=_ROW_PADDING, right=_ROW_PADDING),
                ),
            )

        def make_click(flat_row: FlatRow):
            def on_click(e):
                if flat_row.is_group:
                    on_toggle(flat_row.row.key)  # 分组行点击 = 手风琴展开/收起
                elif on_row_click is not None:
                    on_row_click(flat_row.row)

            return on_click

        body_rows.append(
            ft.Container(
                content=ft.Row(cells, spacing=0, tight=True),
                height=row_height,
                ink=bool(on_row_click) or fr.is_group,
                on_click=make_click(fr),
                bgcolor=(
                    ft.Colors.with_opacity(0.03, ft.Colors.GREY)
                    if stripe and i % 2 == 1
                    else None
                ),
            )
        )

    if not body_rows:
        body_rows.append(
            ft.Container(
                content=ft.Text(empty_text, size=13, color=ft.Colors.GREY),
                alignment=ft.Alignment.CENTER,
                height=row_height,
            )
        )
    if remaining > 0 and batch_size is not None:
        def on_load_more(_=None) -> None:
            current = _limit if _limit is not None else batch_size
            _set_limit(current + batch_size)

        body_rows.append(
            ft.Container(
                content=ft.Row(
                    [
                        ft.Text(
                            f"已显示 {len(shown_flat)} / {len(flat)} 条，点击加载更多",
                            size=12,
                            color=ft.Colors.BLUE,
                        )
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                height=row_height,
                width=table_width,
                ink=True,
                on_click=on_load_more,
                bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.GREY),
            )
        )

    body = _body_control(body_rows, height, row_height)

    # 汇总行
    footer_row = None
    if footer:
        footer_cells: list[ft.Control] = []
        if selectable:
            footer_cells.append(ft.Container(width=_SELECT_COL_WIDTH))
        for item, col, w in zip(footer, columns, widths, strict=False):
            content = (
                item if not isinstance(item, str) else _plain_text(item, col, bold=True)
            )
            footer_cells.append(
                ft.Container(
                    content=content,
                    width=w,
                    padding=ft.Padding(left=_ROW_PADDING, right=_ROW_PADDING),
                    alignment=_ALIGN.get(col.align),
                )
            )
        footer_row = ft.Container(
            content=ft.Row(footer_cells, spacing=0, tight=True),
            height=row_height,
            bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.GREY),
        )

    # ---- 外框 + 尺寸测量（自适应列宽） + 加载态 ----
    def on_size(e: ft.LayoutSizeChangeEvent) -> None:
        w = float(e.width)
        _set_avail(lambda prev: w if prev != w else prev)

    table = ft.Column(
        [x for x in (header, body, footer_row) if x is not None],
        spacing=0,
        width=table_width,
    )
    content = ft.Row([table], spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
    if loading:
        content = ft.Stack(
            [
                content,
                ft.Container(
                    content=ft.ProgressRing(width=36, height=36),
                    alignment=ft.Alignment.CENTER,
                    expand=True,
                    bgcolor=ft.Colors.with_opacity(0.35, ft.Colors.WHITE),
                ),
            ],
            expand=True,
        )

    return ft.Container(
        content=content,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=8,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        height=height,
        expand=expand,
        on_size_change=on_size,
    )
