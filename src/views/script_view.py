import asyncio
from dataclasses import replace
from pathlib import Path

import flet as ft
import flet_shadcn_ui as shad

from models import Case, CaseSet, Script
from services import canoe_parser, script_importers, script_store
from views.ui_kit import show_message

# 各导入类型的菜单图标（暂无图标时为 None，可按 kind 补充）
_MENU_ICONS: dict = {}


# 表格列宽（逻辑像素），可按需调整
_COL_FILE_WIDTH = 280
_COL_NAME_WIDTH = 340
_COL_TAG_WIDTH = 220


def _count_cases(cases: list[Case]) -> int:
    total = 0
    for case in cases:
        if isinstance(case, CaseSet):
            total += _count_cases(case.cases)
        else:
            total += 1
    return total


def _group_keys(cases: list[Case], prefix: str = "") -> list[str]:
    """返回树中所有 CaseSet 的行键，用于默认展开完整层级。"""
    keys: list[str] = []
    for i, case in enumerate(cases):
        if isinstance(case, CaseSet):
            key = f"{prefix}{i}"
            keys.append(key)
            keys.extend(_group_keys(case.cases, f"{key}."))
    return keys


def _shift_script_keys(keys: list[str], deleted: int) -> list[str]:
    """删除脚本后迁移以脚本索引开头的状态键：去掉已删脚本的键，
    索引大于 ``deleted`` 的整体左移一位。支持 ``script-N``（手风琴展开）
    和 ``N/sub``（用例表格分组展开）两种键格式。"""
    result: list[str] = []
    for key in keys:
        if key.startswith("script-"):
            index, rest = int(key[len("script-"):]), None
        else:
            head, _, rest = key.partition("/")
            index = int(head)
        if index == deleted:
            continue
        if index > deleted:
            index -= 1
        result.append(f"script-{index}" if rest is None else f"{index}/{rest}")
    return result


def _table_rows(
    cases: list[Case], open_groups: list[str], depth: int = 0, prefix: str = ""
) -> list[shad.TableRow]:
    """递归生成树形表格行：CaseSet 为可收起的分组行（加粗 + 展开箭头），
    SingleCase 为缩进的用例行。默认全部收起，只有 ``open_groups`` 中的
    分组键会展开显示子行。"""
    rows: list[shad.TableRow] = []
    for i, case in enumerate(cases):
        key = f"{prefix}{i}"
        if isinstance(case, CaseSet):
            is_open = key in open_groups
            arrow = ft.Icon(
                ft.Icons.KEYBOARD_ARROW_DOWN if is_open else ft.Icons.KEYBOARD_ARROW_RIGHT,
                size=20,
            )
            title = ft.Text(case.title or case.name, weight=ft.FontWeight.BOLD)
            if depth == 0:
                # 文件行：标题放在“文件”列
                cells = [
                    shad.TableCell(ft.Row([arrow, title], spacing=4, tight=True)),
                    shad.TableCell(""),
                    shad.TableCell(""),
                    shad.TableCell(case.description),
                ]
            else:
                # 类/子分组行：标题缩进放在“用例名”列
                cells = [
                    shad.TableCell(""),
                    shad.TableCell(
                        ft.Row(
                            [ft.Container(width=depth * 24), arrow, title],
                            spacing=4,
                            tight=True,
                        )
                    ),
                    shad.TableCell(""),
                    shad.TableCell(case.description),
                ]
            rows.append(shad.TableRow(cells=cells, data=key))
            if is_open:
                rows.extend(_table_rows(case.cases, open_groups, depth + 1, f"{key}."))
        else:
            rows.append(
                shad.TableRow(
                    cells=[
                        shad.TableCell(""),
                        shad.TableCell(
                            ft.Row(
                                [
                                    ft.Container(width=depth * 24),
                                    ft.Text(case.name),
                                ],
                                tight=True,
                            )
                        ),
                        shad.TableCell(", ".join(case.tags)),
                        shad.TableCell(case.description),
                    ]
                )
            )
    return rows


def _cases_table(
    script: Script, open_groups: list[str], toggle_group, group_prefix: str = ""
) -> shad.Table:
    """用例表格（树形层级展示，分组行默认收起、点击可展开）。脚本只做解析，不展示测试结果。"""
    def on_row_click(e):
        key = e.control.rows[int(e.data)].data
        if key is not None:
            toggle_group(key)

    return shad.Table(
        columns=[
            shad.TableColumn("文件", width=_COL_FILE_WIDTH),
            shad.TableColumn("用例名", width=_COL_NAME_WIDTH),
            shad.TableColumn("标签", width=_COL_TAG_WIDTH),
            shad.TableColumn("描述", fill=True),
        ],
        rows=_table_rows(script.cases, open_groups, prefix=group_prefix),
        on_row_click=on_row_click,
    )


def _script_item(
    index: int, script: Script, on_edit, open_groups, toggle_group, on_delete
) -> shad.AccordionItem:
    def commit(e):
        on_edit(index, e.control.data, e.control.value or "")

    def on_delete_click(e):
        def close_dialog(e):
            ft.context.page.pop_dialog()

        def confirm_delete(e):
            ft.context.page.pop_dialog()
            on_delete(index)

        ref_tasks, ref_plans = script_store.find_references(index)
        warn = ""
        if ref_tasks or ref_plans:
            warn = (
                f"将同时删除引用它的 {len(ref_tasks)} 个任务、"
                f"{len(ref_plans)} 个计划。"
            )
        ft.context.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("删除脚本"),
                content=ft.Text(
                    f"确定删除“{script.name or '未命名脚本'}”吗？{warn}此操作不可恢复。"
                ),
                actions=[
                    ft.Container(
                        content=ft.Text("取消"),
                        padding=10,
                        border_radius=8,
                        ink=True,
                        on_click=close_dialog,
                    ),
                    ft.Container(
                        content=ft.Text("删除", color=ft.Colors.RED),
                        padding=10,
                        border_radius=8,
                        ink=True,
                        on_click=confirm_delete,
                    ),
                ],
            )
        )

    return shad.AccordionItem(
        value=f"script-{index}",
        title=f"{script.name or '未命名脚本'}（{_count_cases(script.cases)} 条用例）",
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
                _cases_table(script, open_groups, toggle_group, f"{index}/"),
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
    open_groups, set_open_groups = ft.use_state(
        [
            key
            for i, script in enumerate(scripts)
            for key in _group_keys(script.cases, f"{i}/")
        ]
    )
    picker_ref = ft.use_ref(None)

    def toggle_group(key):
        if key in open_groups:
            set_open_groups(lambda prev: [k for k in prev if k != key])
        else:
            set_open_groups(lambda prev: [*prev, key])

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
        ft.Text("脚本", size=28, weight=ft.FontWeight.BOLD),
    ]
    if not scripts:
        content.append(
            ft.Text("点击右下角 + 号，导入测试用例", color=ft.Colors.GREY)
        )
    else:
        content.append(
            shad.Accordion(
                multiple=True,
                value=expanded,
                on_change=lambda e: set_expanded(list(e.control.value or [])),
                items=[
                    _script_item(
                        i, script, edit_script, open_groups, toggle_group, delete_script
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
