import asyncio
from dataclasses import replace
from pathlib import Path

import flet as ft
import flet_shadcn_ui as shad

from models import Case, CaseSet, Script
from services import app_log, canoe_parser, script_importers, script_store
from services.case_tree import (
    count_cases as _count_cases,
)
from services.case_tree import (
    group_keys as _group_keys,
)
from services.case_tree import (
    shift_script_keys as _shift_script_keys,
)
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import confirm_dialog, empty_hint, page_title, show_message

logger = app_log.get_logger(__name__)

# 各导入类型的菜单图标（暂无图标时为 None，可按 kind 补充）
_MENU_ICONS: dict = {}


# 表格列宽（逻辑像素）：为各列最小宽；文本列 fill 自适应拉宽、无上限，
# 窗口窄于各列最小宽之和时表格自动横向滚动
_COL_TREE_WIDTH = 320
_COL_TAG_WIDTH = 180
_CASE_RENDER_BATCH_SIZE = 200  # 用例表分批渲染第一批行数（点击加载更多继续追加）


def _case_rows(cases: list[Case], prefix: str = "") -> list[TableRow]:
    """把用例树转成 DataTable 行树：CaseSet 为分组行（children 嵌套、可任意层级），
    SingleCase 为叶子行。行键沿用 ``prefix}i`` / ``{key}.`` 方案，与
    :func:`_group_keys` / :func:`_shift_script_keys` 的键格式保持一致。"""
    rows: list[TableRow] = []
    for i, case in enumerate(cases):
        key = f"{prefix}{i}"
        if isinstance(case, CaseSet):
            rows.append(
                TableRow(
                    key=key,
                    values={
                        "name": case.title or case.name,
                        "tags": "",
                        "desc": case.description,
                    },
                    children=_case_rows(case.cases, f"{key}."),
                )
            )
        else:
            rows.append(
                TableRow(
                    key=key,
                    values={
                        "name": case.name,
                        "tags": ", ".join(case.tags),
                        "desc": case.description,
                    },
                )
            )
    return rows


def _cases_table(
    script: Script,
    open_groups: list[str],
    on_expand_change,
    group_prefix: str = "",
    *,
    render_batch_size: int | None = _CASE_RENDER_BATCH_SIZE,
) -> DataTable:
    """用例表格（手风琴树形分组，支持嵌套分组；点击分组行/箭头展开收起）。"""
    return DataTable(
        columns=[
            TableColumn("文件 / 用例名", "name", width=_COL_TREE_WIDTH, fill=True, tree=True),
            TableColumn("标签", "tags", width=_COL_TAG_WIDTH),
            TableColumn("描述", "desc", width=200, fill=True),
        ],
        rows=_case_rows(script.cases, prefix=group_prefix),
        expanded_keys=open_groups,
        on_expand_change=on_expand_change,
        render_batch_size=render_batch_size,
    )


def _script_item(
    index: int,
    script: Script,
    on_edit,
    open_groups,
    on_expand_change,
    on_delete,
    *,
    expanded: bool = True,
) -> shad.AccordionItem:
    title = f"{script.name or '未命名脚本'}（{_count_cases(script.cases)} 条用例）"
    if not expanded:
        # 折叠状态的脚本不构建内部编辑区与用例表，展开时再按需构建
        return shad.AccordionItem(
            value=f"script-{index}",
            title=title,
            content=ft.Container(),
        )

    def commit(e):
        on_edit(index, e.control.data, e.control.value or "")

    def on_delete_click(e):
        def confirm():
            on_delete(index)

        ref_tasks, ref_plans = script_store.find_references(index)
        warn = ""
        if ref_tasks or ref_plans:
            warn = (
                f"将同时删除引用它的 {len(ref_tasks)} 个任务、"
                f"{len(ref_plans)} 个计划。"
            )
        confirm_dialog(
            f"确定删除“{script.name or '未命名脚本'}”吗？{warn}此操作不可恢复。",
            confirm,
            title="删除脚本",
        )

    return shad.AccordionItem(
        value=f"script-{index}",
        title=title,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(str(script.path), size=12, color=ft.Colors.GREY, expand=True),
                        ft.Container(
                            content=ft.Row(
                                [
                                    ft.Icon(
                                        ft.Icons.DELETE_OUTLINE,
                                        size=18,
                                        color=ft.Colors.RED,
                                    ),
                                    ft.Text("删除", color=ft.Colors.RED),
                                ],
                                spacing=4,
                                tight=True,
                            ),
                            padding=8,
                            border_radius=8,
                            ink=True,
                            on_click=on_delete_click,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.TextField(
                    label="名字",
                    value=script.name,
                    data="name",
                    on_submit=commit,
                    on_blur=commit,
                ),
                ft.TextField(
                    label="描述",
                    value=script.description,
                    data="description",
                    on_submit=commit,
                    on_blur=commit,
                ),
                _cases_table(script, open_groups, on_expand_change, f"{index}/"),
            ],
            spacing=12,
        ),
    )


@ft.component
def ScriptView():
    menu_open, set_menu_open = ft.use_state(False)
    busy_msg, set_busy_msg = ft.use_state("")
    scripts, set_scripts = ft.use_state(script_store.get_scripts())
    expanded, set_expanded = ft.use_state([])
    open_groups, set_open_groups = ft.use_state([])
    picker_ref = ft.use_ref(None)

    def on_expand_change(new_keys):
        set_open_groups(sorted(new_keys))

    def on_script_expand_change(e):
        new_expanded = list(e.control.value or [])
        previously_expanded = set(expanded)
        newly_expanded = {
            value for value in new_expanded if value not in previously_expanded
        }
        if newly_expanded:
            # 首次展开脚本时再计算并展开其分组，避免页面挂载时遍历全部用例
            groups = set(open_groups)
            for i, script in enumerate(scripts):
                if f"script-{i}" in newly_expanded:
                    groups.update(_group_keys(script.cases, f"{i}/"))
            set_open_groups(sorted(groups))
        set_expanded(new_expanded)

    def edit_script(index, field, value):
        script_store.update_script(
            index, replace(script_store.get_scripts()[index], **{field: value})
        )
        set_scripts(script_store.get_scripts())

    def delete_script(index):
        task_n, plan_n = script_store.delete_script_with_refs(index)
        set_scripts(script_store.get_scripts())
        # 删除后迁移手风琴/表格分组的展开状态，避免索引错位
        set_expanded(lambda prev: _shift_script_keys(prev, index))
        set_open_groups(lambda prev: _shift_script_keys(prev, index))
        if task_n or plan_n:
            show_message(f"已一并删除引用该脚本的任务 {task_n} 个、计划 {plan_n} 个。")

    def on_fab_hover(e):
        set_menu_open(str(e.data).lower() == "true")

    def on_fab_click(e):
        set_menu_open(not menu_open)

    async def on_type_click(e):
        importer = script_importers.find(e.control.data)
        if importer is None:
            return
        set_menu_open(False)
        if picker_ref.current is None:
            picker_ref.current = ft.FilePicker()
        if importer.pick == "folder":
            picked = await picker_ref.current.get_directory_path(
                dialog_title=importer.pick_title or f"选择{importer.label}目录",
            )
            path = Path(picked) if picked else None
        else:
            files = await picker_ref.current.pick_files(
                dialog_title=importer.pick_title or f"选择{importer.label}文件",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=list(importer.extensions),
            )
            path = Path(files[0].path) if files else None
        if path is None:
            return
        set_busy_msg(importer.busy_message)
        try:
            parsed = await asyncio.to_thread(importer.import_script, path)
        except canoe_parser.NoTestDataError:
            show_message("该工程中未读取到任何数据")
            return
        except Exception as ex:
            logger.exception("脚本导入失败：%s", path)
            show_message(str(ex), title="解析失败")
            return
        finally:
            set_busy_msg("")
        script_index = script_store.save_imported_script(parsed)
        set_scripts(script_store.get_scripts())
        set_expanded(
            lambda prev: prev
            if f"script-{script_index}" in prev
            else [*prev, f"script-{script_index}"]
        )
        group_prefix = f"{script_index}/"
        set_open_groups(
            lambda prev: [
                *(key for key in prev if not key.startswith(group_prefix)),
                *_group_keys(parsed.cases, group_prefix),
            ]
        )

    def type_option(script_type, label, icon):
        controls = []
        if icon is not None:
            controls.append(ft.Icon(icon, size=18))
        controls.append(ft.Text(label))
        return ft.Container(
            content=ft.Row(
                controls,
                spacing=10,
                tight=True,
            ),
            data=script_type,
            padding=10,
            border_radius=8,
            ink=True,
            on_click=on_type_click,
        )

    content: list[ft.Control] = [
        page_title("脚本"),
    ]
    if not scripts:
        content.append(
            empty_hint("点击右下角 + 号，导入测试用例")
        )
    else:
        expanded_set = set(expanded)
        content.append(
            shad.Accordion(
                multiple=True,
                value=expanded,
                on_change=on_script_expand_change,
                items=[
                    _script_item(
                        i,
                        script,
                        edit_script,
                        open_groups,
                        on_expand_change,
                        delete_script,
                        expanded=f"script-{i}" in expanded_set,
                    )
                    for i, script in enumerate(scripts)
                ],
            )
        )

    return ft.Stack(
        controls=[
            ft.Column(
                content,
                spacing=12,
                expand=True,
                scroll=ft.ScrollMode.AUTO,
            ),
            # 右下角悬浮按钮 + hover 弹出的类型选择菜单
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Container(
                            content=ft.Column(
                                [
                                    type_option(
                                        im.kind, im.label, _MENU_ICONS.get(im.kind)
                                    )
                                    for im in script_importers.all_importers()
                                ],
                                spacing=2,
                                tight=True,
                            ),
                            visible=menu_open,
                            padding=6,
                            border_radius=12,
                            bgcolor=ft.Colors.WHITE,
                            border=ft.Border.all(1, ft.Colors.GREY_300),
                            shadow=ft.BoxShadow(
                                blur_radius=12,
                                color=ft.Colors.with_opacity(0.25, ft.Colors.BLACK),
                            ),
                        ),
                        ft.FloatingActionButton(
                            icon=ft.Icons.ADD,
                            tooltip="新建脚本",
                            on_click=on_fab_click,
                        ),
                    ],
                    spacing=12,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                    tight=True,
                ),
                right=20,
                bottom=20,
                on_hover=on_fab_hover,
            ),
            # 解析中的动画遮罩，避免用户以为卡死
            ft.Container(
                visible=bool(busy_msg),
                expand=True,
                bgcolor=ft.Colors.with_opacity(0.45, ft.Colors.BLACK),
                alignment=ft.Alignment.CENTER,
                content=ft.Column(
                    [
                        ft.ProgressRing(width=48, height=48, color=ft.Colors.WHITE),
                        ft.Text(
                            busy_msg or "处理中…",
                            color=ft.Colors.WHITE,
                            size=16,
                        ),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=16,
                    tight=True,
                ),
            ),
        ],
        expand=True,
    )
