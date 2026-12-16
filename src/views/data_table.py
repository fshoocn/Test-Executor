"""通用表格组件：基于 ``flet_shadcn_ui.Table`` 扩展的数据表格。

直接复用 Shadcn ``Table`` 的列宽自适应（``fill``）、固定表头（``pinned_row_count``）、
纵向/横向滚动、行点击与汇总行能力；在本项目中补充：

- **树形分组**：任意行通过 ``children`` 挂子行即成分组行，支持任意层级嵌套；
  点击分组行（或行首箭头）展开/收起；``accordion=True`` 时同级只展开一个
- **分批渲染**：未指定固定高度的大表可传 ``render_batch_size``，只先构建前 N 行，
  底部提供“点击加载更多”逐批追加，避免一次性创建大量行控件
- **排序**：点击列头在 升序 → 降序 → 取消 之间循环（树形数据按层内排序）
- **多选**：``selectable=True`` 显示复选框列 + 表头全选（支持半选态）；
  支持受控（``selected_keys`` + ``on_select_change``）与非受控两种模式
- **空数据文案** ``empty_text``、**加载中** ``loading``、**汇总行** ``footer``、
  **行点击** ``on_row_click``、**自定义单元格** ``formatter``、
  **溢出省略 + 悬停提示** ``tooltip``

未支持（暂未需要）：多级表头、拖拽调列宽、固定左右列、列筛选器。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

import flet as ft
import flet_shadcn_ui as shad
from flet_shadcn_ui import Table as ShadTable
from flet_shadcn_ui import TableCell as ShadTableCell
from flet_shadcn_ui import TableColumn as ShadTableColumn
from flet_shadcn_ui import TableRow as ShadTableRow

from views.ui_kit import Button, Checkbox, font_text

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


def _tri_state_checkbox(checked: bool, indeterminate: bool, on_click) -> ft.Control:
    """Shadcn 风格三态复选框：用于表头全选（支持半选态）。"""
    active = checked or indeterminate
    icon = (
        shad.LucideIcons.MINUS
        if indeterminate
        else shad.LucideIcons.CHECK
        if checked
        else None
    )
    box = ft.Container(
        width=16,
        height=16,
        border_radius=4,
        border=None if active else ft.Border.all(1, ft.Colors.OUTLINE),
        bgcolor=ft.Colors.ON_SURFACE if active else None,
        alignment=ft.Alignment.CENTER,
        content=(
            ft.Icon(icon, size=12, color=ft.Colors.SURFACE)
            if icon is not None
            else None
        ),
    )
    return ft.Container(
        content=box,
        width=28,
        height=28,
        alignment=ft.Alignment.CENTER,
        border_radius=6,
        ink=True,
        tooltip="全选 / 取消全选",
        on_click=on_click,
    )


def _sort_header(
    col: TableColumn,
    current_sort: tuple[str, str] | None,
    on_sort_click: Callable[[str], None],
) -> ft.Control:
    if current_sort is not None and current_sort[0] == col.prop:
        icon = ft.Icon(
            shad.LucideIcons.ARROW_UP
            if current_sort[1] == "asc"
            else shad.LucideIcons.ARROW_DOWN,
            size=14,
            color=ft.Colors.BLUE,
        )
    else:
        icon = ft.Icon(
            shad.LucideIcons.CHEVRONS_UP_DOWN,
            size=14,
            color=ft.Colors.GREY_400,
        )
    return Button(
        content=font_text(
            col.title,
            size=13,
            weight=ft.FontWeight.BOLD,
            no_wrap=True,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
        variant=shad.ButtonVariant.GHOST,
        size=shad.ButtonSize.SM,
        trailing=icon,
        on_click=lambda e, p=col.prop: on_sort_click(p),
    )


def _shad_columns(
    columns: list[TableColumn],
    *,
    selectable: bool,
    all_checked: bool,
    some_checked: bool,
    current_sort: tuple[str, str] | None,
    on_sort_click: Callable[[str], None],
    on_header_check,
) -> list[ShadTableColumn]:
    result: list[ShadTableColumn] = []
    if selectable:
        result.append(
            ShadTableColumn(
                header=_tri_state_checkbox(
                    all_checked,
                    some_checked,
                    on_header_check,
                ),
                width=_SELECT_COL_WIDTH,
                alignment=ft.Alignment.CENTER,
            )
        )
    for col in columns:
        header = (
            _sort_header(col, current_sort, on_sort_click)
            if col.sortable
            else font_text(
                col.title,
                size=13,
                weight=ft.FontWeight.BOLD,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        result.append(
            ShadTableColumn(
                header=header,
                width=col.width,
                fill=col.fill,
                alignment=_ALIGN.get(col.align),
            )
        )
    return result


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
            shad.LucideIcons.CHEVRON_DOWN
            if fr.is_open
            else shad.LucideIcons.CHEVRON_RIGHT
        )
        parts.append(
            shad.IconButton(
                icon=icon,
                variant=shad.ButtonVariant.GHOST,
                icon_size=16,
                width=24,
                height=24,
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


def _shad_rows(
    shown_flat: list[FlatRow],
    columns: list[TableColumn],
    *,
    selectable: bool,
    selected: set[str],
    on_toggle,
    on_check,
) -> list[ShadTableRow]:
    result: list[ShadTableRow] = []
    for fr in shown_flat:
        cells: list[ShadTableCell] = []
        if selectable:
            key = fr.row.key
            cells.append(
                ShadTableCell(
                    content=Checkbox(
                        value=key in selected,
                        disabled=not fr.row.selectable,
                        data=key,
                        on_change=lambda e, k=key: on_check(
                            k, bool(e.control.value)
                        ),
                    ),
                    alignment=ft.Alignment.CENTER,
                )
            )
        for col in columns:
            cells.append(
                ShadTableCell(
                    content=_cell(col, fr, on_toggle),
                    alignment=_ALIGN.get(col.align),
                )
            )
        result.append(ShadTableRow(cells=cells))
    return result


def _footer_cells(
    footer: list[str | ft.Control],
    columns: list[TableColumn],
    *,
    selectable: bool,
) -> list[ShadTableCell]:
    if not footer:
        return []
    cells: list[ShadTableCell] = []
    if selectable:
        cells.append(ShadTableCell(content="", alignment=ft.Alignment.CENTER))
    for i, col in enumerate(columns):
        item = footer[i] if i < len(footer) else ""
        content = (
            item if not isinstance(item, str) else _plain_text(item, col, bold=True)
        )
        cells.append(
            ShadTableCell(content=content, alignment=_ALIGN.get(col.align))
        )
    return cells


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
    stripe: bool = True,  # 兼容旧参数：Shadcn Table 不绘制斑马纹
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

    # ---- 选中态（表头全选/半选） ----
    selected = _cur_selected()
    if selectable:
        all_keys = collect_keys(rows)
        all_checked = bool(all_keys) and all_keys <= selected
        some_checked = bool(selected) and not all_checked
    else:
        all_checked = False
        some_checked = False

    # ---- Shadcn Table 列/行/汇总行 ----
    shad_columns = _shad_columns(
        columns,
        selectable=selectable,
        all_checked=all_checked,
        some_checked=some_checked,
        current_sort=current_sort,
        on_sort_click=on_sort_click,
        on_header_check=on_header_check,
    )
    shad_rows = _shad_rows(
        shown_flat,
        columns,
        selectable=selectable,
        selected=selected,
        on_toggle=on_toggle,
        on_check=on_check,
    )
    footer_cells = _footer_cells(footer or [], columns, selectable=selectable)

    def on_table_row_click(e) -> None:
        try:
            index = int(e.data)
        except (TypeError, ValueError):
            return
        if index < 0 or index >= len(shown_flat):
            return
        fr = shown_flat[index]
        if fr.is_group:
            on_toggle(fr.row.key)  # 分组行点击 = 手风琴展开/收起
        elif on_row_click is not None:
            on_row_click(fr.row)

    table_height = height if shad_rows else None
    needs_row_click = on_row_click is not None or any(fr.is_group for fr in shown_flat)
    table = ShadTable(
        columns=shad_columns,
        rows=shad_rows,
        footer=footer_cells,
        row_height=row_height,
        pinned_row_count=1 if table_height else 0,
        height=table_height,
        on_row_click=on_table_row_click if needs_row_click else None,
    )

    body: list[ft.Control] = [table]
    if not shad_rows:
        body.append(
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

        body.append(
            ft.Container(
                content=Button(
                    f"已显示 {len(shown_flat)} / {len(flat)} 条，点击加载更多",
                    variant=shad.ButtonVariant.LINK,
                    size=shad.ButtonSize.SM,
                    on_click=on_load_more,
                ),
                alignment=ft.Alignment.CENTER,
                padding=ft.Padding.only(top=6),
            )
        )

    content: ft.Control = (
        body[0] if len(body) == 1 else ft.Column(body, spacing=0, tight=True)
    )
    if loading:
        content = ft.Stack(
            controls=[
                content,
                ft.Container(
                    content=shad.Progress(value=None, width=180),
                    alignment=ft.Alignment.CENTER,
                    expand=True,
                    bgcolor=ft.Colors.with_opacity(0.35, ft.Colors.WHITE),
                ),
            ],
            height=height,
            expand=expand,
        )
    return ft.Container(content=content, height=height, expand=expand)
