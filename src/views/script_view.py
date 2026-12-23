import asyncio
from dataclasses import replace
from pathlib import Path

import flet as ft
import flet_shadcn_ui as shad

from models import Case, CaseSet, ParamKind, ParamSource, Script, TaskParam
from services.canoe import canoe_parser
from services.common import app_log
from services.run import run_store
from services.scripts import script_importers, script_store
from services.scripts.case_tree import (
    count_cases as _count_cases,
)
from services.scripts.case_tree import (
    group_keys as _group_keys,
)
from services.scripts.case_tree import (
    shift_script_keys as _shift_script_keys,
)
from views.data_table import DataTable, TableColumn, TableRow
from views.param_editor import normalized_param, params_editor
from views.ui_kit import (
    AccordionItem,
    AdaptiveDialog,
    Button,
    Input,
    Select,
    btn,
    confirm_dialog,
    empty_hint,
    fit_dialog_size,
    page_title,
    show_message,
)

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
    on_reparse=None,
    on_update_path=None,
    on_edit_template=None,
) -> shad.AccordionItem:
    title = f"{script.name or '未命名脚本'}（{_count_cases(script.cases)} 条用例）"
    if not expanded:
        # 折叠状态的脚本不构建内部编辑区与用例表，展开时再按需构建
        return AccordionItem(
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

    return AccordionItem(
        value=f"script-{index}",
        title=title,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(str(script.path), size=12, color=ft.Colors.GREY, expand=True),
                        btn(
                            "更新路径",
                            lambda e, i=index: on_update_path(i),
                            disabled=on_update_path is None,
                        ),
                        btn(
                            "重新解析",
                            lambda e, i=index: on_reparse(i),
                            disabled=on_reparse is None,
                        ),
                        btn(
                            "预设参数",
                            lambda e, i=index: on_edit_template(i),
                            disabled=on_edit_template is None,
                        ),
                        btn("删除", on_delete_click, color=ft.Colors.RED),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Text(_template_summary(script), size=12, color=ft.Colors.GREY),
                Input(
                    label="名字",
                    value=script.name,
                    data="name",
                    on_submit=commit,
                    on_blur=commit,
                ),
                Input(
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


def _template_summary(script: Script) -> str:
    """脚本卡片上的预设参数摘要。"""
    tpl = script.param_template
    if not tpl:
        return "预设参数：无（创建任务时手工添加）"
    parts = [f"{p.name}={p.value}" if p.value else p.name for p in tpl[:5]]
    if len(tpl) > 5:
        parts.append("…")
    return f"预设参数（{len(tpl)} 项，创建任务时自动带出）：" + "、".join(parts)


def _preset_template_dialog(*, title, intro, initial, on_save, script_options=None, script_path=None):
    """预设参数模板编辑弹窗：与任务编辑一致的参数入口（脚本自定义选项、
    pytest 内置选项、环境变量），任务创建时自动带出这些参数。"""
    page = ft.context.page
    params: list[TaskParam] = [replace(p, choices=list(p.choices)) for p in initial]
    editor_box = ft.Column(spacing=10, tight=True)

    def rebuild():
        editor_box.controls = params_editor(
            params,
            cb,
            script_path=script_path,
            script_options=script_options,
        )

    def on_change(i, field, e):
        params[i] = replace(params[i], **{field: e.control.value or ""})

    def on_source(i, e):
        source = ParamSource(e.control.value)
        kind = params[i].kind if source == ParamSource.OPTION else ParamKind.VALUE
        params[i] = normalized_param(replace(params[i], source=source, kind=kind))
        rebuild()
        page.update()

    def on_kind(i, e):
        params[i] = normalized_param(replace(params[i], kind=ParamKind(e.control.value)))
        rebuild()
        page.update()

    def on_flag(i, e):
        params[i] = replace(params[i], value="true" if e.control.value else "false")

    def on_dropdown(i, e):
        params[i] = replace(params[i], value=e.control.value or "")

    def on_remove(i):
        del params[i]
        rebuild()
        page.update()

    def on_param_add(e):
        params.append(TaskParam(source=ParamSource.ENV, kind=ParamKind.VALUE))
        rebuild()
        page.update()

    def on_option_add(param):
        params.append(param)
        rebuild()
        page.update()

    cb = {
        "param_change": on_change,
        "param_source": on_source,
        "param_kind": on_kind,
        "param_flag": on_flag,
        "param_change_dropdown": on_dropdown,
        "param_remove": on_remove,
        "param_add": on_param_add,
        "option_add": on_option_add,
    }

    rebuild()

    body = ft.Column(
        [
            ft.Text(intro, size=12, color=ft.Colors.GREY, selectable=True),
            editor_box,
        ],
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        tight=True,
    )
    dialog: AdaptiveDialog | None = None

    def close(e=None):
        if dialog is not None:
            dialog.release()
        page.pop_dialog()

    def dismiss(_=None):
        if dialog is not None:
            dialog.release()

    def save(e):
        close(e)
        on_save([normalized_param(p) for p in params])

    dialog = AdaptiveDialog(
        modal=True,
        title=ft.Text(title, size=18, weight=ft.FontWeight.BOLD),
        content=body,
        actions=[
            btn("保存", save, primary=True),
            btn("取消", close),
        ],
        on_dismiss=dismiss,
    )
    dialog.fit_content(
        page,
        lambda w, h: fit_dialog_size(
            desired_width=860,
            desired_height=240 + min(max(len(params), 1), 6) * 76,
            window_width=w,
            window_height=h,
            min_width=560,
            min_height=220,
        ),
        size_key="script.preset_template",
    )
    page.show_dialog(dialog)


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

    def edit_template(index):
        script = script_store.get_scripts()[index]

        def save(params):
            edit_script(index, "param_template", params)

        _preset_template_dialog(
            title="预设参数",
            intro=(
                "创建测试任务时自动带出这些参数，可在任务中微调；"
                "此处修改只影响之后创建的任务。"
            ),
            initial=script.param_template,
            on_save=save,
            script_options=script.options,
            script_path=str(script.path) if script.path is not None else None,
        )

    def _refresh_open_groups(index, cases):
        prefix = f"{index}/"
        groups = _group_keys(cases, prefix)
        set_open_groups(
            lambda prev: [
                *(key for key in prev if not key.startswith(prefix)),
                *groups,
            ]
        )

    async def pick_script_path(importer):
        if picker_ref.current is None:
            picker_ref.current = ft.FilePicker()
        if importer.pick == "folder":
            picked = await picker_ref.current.get_directory_path(
                dialog_title=importer.pick_title or f"选择{importer.label}目录",
            )
            return Path(picked) if picked else None
        files = await picker_ref.current.pick_files(
            dialog_title=importer.pick_title or f"选择{importer.label}文件",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=list(importer.extensions),
        )
        return Path(files[0].path) if files else None

    def _commit_parse_result(index, candidate, decisions, diff):
        try:
            script_store.apply_script_update(index, candidate, decisions)
        except Exception as ex:
            logger.exception("应用脚本解析结果失败")
            show_message(f"应用脚本变更失败：{ex}", title="更新失败")
            return
        latest = script_store.get_scripts()
        set_scripts(latest)
        if index < len(latest):
            _refresh_open_groups(index, latest[index].cases)
        message = (
            f"脚本「{candidate.name or '未命名脚本'}」解析完成："
            f"用例 {diff.old_count} → {diff.new_count} 条"
            f"（新增 {len(diff.added_keys)}，减少 {len(diff.removed_keys)}）。"
        )
        if diff.new_count == 0:
            message += "\n当前脚本没有用例，相关任务将无法加入或执行测试计划。"
        if decisions:
            removed = sum(1 for action in decisions.values() if action == "remove")
            deleted = sum(1 for action in decisions.values() if action == "delete")
            parts = []
            if removed:
                parts.append(f"移除缺少用例的任务 {removed} 个")
            if deleted:
                parts.append(f"删除任务 {deleted} 个")
            if parts:
                message += "\n" + "，".join(parts) + "。"
        show_message(message, title="解析完成")

    def show_missing_cases_dialog(index, script, candidate, diff, missing_tasks):
        page = ft.context.page
        decisions = {item.task.id: "remove" for item in missing_tasks}
        rows: list[ft.Control] = []
        for item in missing_tasks:
            task = item.task
            shown = item.missing_keys[:5]
            preview = "、".join(shown)
            if len(item.missing_keys) > len(shown):
                preview += f" … 共 {len(item.missing_keys)} 条"
            plan_text = (
                f"涉及计划：{'、'.join(item.plan_names)}"
                if item.plan_names
                else "未被任何测试计划引用"
            )
            rows.append(
                shad.Card(
                    content=ft.Column(
                        [
                            ft.Text(
                                f"{task.name}（缺少 {len(item.missing_keys)} 条用例）",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ft.Text(
                                f"缺少用例：{preview}",
                                size=12,
                                color=ft.Colors.GREY,
                            ),
                            ft.Text(
                                plan_text,
                                size=12,
                                color=(
                                    ft.Colors.RED
                                    if item.plan_names
                                    else ft.Colors.GREY
                                ),
                            ),
                            Select(
                                label="处理方式",
                                value="remove",
                                width=360,
                                data=task.id,
                                options=[
                                    shad.SelectOption(
                                        value="remove",
                                        text="保留任务，移除缺少的用例",
                                    ),
                                    shad.SelectOption(
                                        value="delete",
                                        text="删除该测试任务（并从计划中移除）",
                                    ),
                                ],
                                on_change=lambda e: decisions.__setitem__(
                                    str(e.control.data),
                                    e.control.value or "remove",
                                ),
                            ),
                        ],
                        spacing=6,
                    ),
                    padding=10,
                )
            )
        summary = (
            f"脚本「{script.name or '未命名脚本'}」解析结果：用例 "
            f"{diff.old_count} → {diff.new_count} 条"
            f"（新增 {len(diff.added_keys)}，减少 {len(diff.removed_keys)}）。"
        )
        if script.path != candidate.path:
            summary += f"\n新路径：{candidate.path}"
        body = ft.Column(
            [
                ft.Text(summary, selectable=True),
                ft.Text(
                    "以下测试任务勾选了已不存在的用例，请选择每个任务的处理方式：",
                    size=12,
                    color=ft.Colors.GREY,
                ),
                *rows,
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            tight=True,
        )
        dialog: AdaptiveDialog | None = None

        def close(e=None):
            if dialog is not None:
                dialog.release()
            page.pop_dialog()

        def dismiss(_=None):
            if dialog is not None:
                dialog.release()

        def confirm(e):
            close(e)
            _commit_parse_result(index, candidate, dict(decisions), diff)

        dialog = AdaptiveDialog(
            modal=True,
            title=ft.Text(
                "用例减少，需确认任务处理",
                size=18,
                weight=ft.FontWeight.BOLD,
            ),
            content=body,
            actions=[
                btn("确认应用", confirm, primary=True),
                btn("取消更新", close),
            ],
            on_dismiss=dismiss,
        )
        desired_height = min(620, 220 + min(len(rows), 6) * 130)
        dialog.fit_content(
            page,
            lambda w, h: fit_dialog_size(
                desired_width=760,
                desired_height=desired_height,
                window_width=w,
                window_height=h,
                min_width=400,
                min_height=220,
            ),
            size_key="script.missing_cases",
        )
        page.show_dialog(dialog)

    def apply_parse_result(index, parsed, new_path):
        scripts_now = script_store.get_scripts()
        if index >= len(scripts_now):
            return
        script = scripts_now[index]
        candidate = script_store.make_updated_script(script, parsed, new_path)
        new_keys = script_store.script_case_keys(candidate)
        diff = script_store.diff_script_cases(script, candidate)
        missing_tasks = script_store.find_missing_task_cases(script, new_keys)
        if not missing_tasks:
            _commit_parse_result(index, candidate, {}, diff)
            return
        show_missing_cases_dialog(index, script, candidate, diff, missing_tasks)

    async def reparse_script(index):
        if busy_msg:
            return
        if run_store.is_running():
            show_message("测试计划正在执行中，请等待完成后再重新解析脚本。")
            return
        scripts_now = script_store.get_scripts()
        if index >= len(scripts_now):
            return
        script = scripts_now[index]
        if script.path is None:
            show_message("该脚本未设置路径，请先更新脚本路径。", title="无法重新解析")
            return
        path = Path(script.path)
        if not path.exists():
            show_message(f"脚本路径不存在：{path}", title="解析失败")
            return
        importer = script_importers.importer_for_path(path)
        if importer.pick == "folder" and not path.is_dir():
            show_message(f"脚本路径不是文件夹：{path}", title="解析失败")
            return
        if importer.pick == "files" and not path.is_file():
            show_message(f"脚本路径不是文件：{path}", title="解析失败")
            return
        set_busy_msg(importer.busy_message)
        try:
            parsed = await asyncio.to_thread(importer.import_script, path)
        except canoe_parser.NoTestDataError:
            show_message("该工程中未读取到任何数据", title="解析失败")
            return
        except Exception as ex:
            logger.exception("重新解析脚本失败：%s", path)
            show_message(str(ex), title="解析失败")
            return
        finally:
            set_busy_msg("")
        apply_parse_result(index, parsed, None)

    async def update_script_path(index):
        if busy_msg:
            return
        if run_store.is_running():
            show_message("测试计划正在执行中，请等待完成后再更新脚本路径。")
            return
        scripts_now = script_store.get_scripts()
        if index >= len(scripts_now):
            return
        script = scripts_now[index]
        importer = script_importers.importer_for_path(script.path)
        picked = await pick_script_path(importer)
        if picked is None:
            return
        try:
            new_path = script_store.validate_update_path(script.id, picked)
        except ValueError as ex:
            show_message(str(ex), title="路径无效")
            return
        set_busy_msg(importer.busy_message)
        try:
            parsed = await asyncio.to_thread(importer.import_script, new_path)
        except canoe_parser.NoTestDataError:
            show_message("该工程中未读取到任何数据", title="解析失败")
            return
        except Exception as ex:
            logger.exception("解析新脚本路径失败：%s", new_path)
            show_message(str(ex), title="解析失败")
            return
        finally:
            set_busy_msg("")
        apply_parse_result(index, parsed, new_path)

    def on_fab_hover(e):
        set_menu_open(str(e.data).lower() == "true")

    def on_fab_click(e):
        set_menu_open(not menu_open)

    async def on_type_click(e):
        importer = script_importers.find(e.control.data)
        if importer is None:
            return
        set_menu_open(False)
        path = await pick_script_path(importer)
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

        def do_import(params):
            parsed.param_template = params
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

        existing = script_store.find_script_by_path(parsed.path)
        _preset_template_dialog(
            title="导入脚本：配置预设参数",
            intro=(
                "为该脚本配置预设参数（脚本自定义选项、pytest 内置选项、环境变量）："
                "创建测试任务时自动带出，可在任务中微调；取消则不导入该脚本。"
            ),
            initial=existing.param_template if existing is not None else [],
            on_save=do_import,
            script_options=parsed.options,
            script_path=str(parsed.path) if parsed.path is not None else None,
        )

    def type_option(script_type, label, icon):
        return Button(
            label,
            leading=icon,
            variant=shad.ButtonVariant.GHOST,
            data=script_type,
            on_click=on_type_click,
        )

    content: list[ft.Control] = [
        page_title("脚本"),
    ]
    if not scripts:
        content.append(
            empty_hint("点击右下角“导入脚本”，导入测试用例")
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
                        on_reparse=lambda index: asyncio.ensure_future(
                            reparse_script(index)
                        ),
                        on_update_path=lambda index: asyncio.ensure_future(
                            update_script_path(index)
                        ),
                        on_edit_template=edit_template,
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
                        shad.Card(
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
                        ),
                        Button(
                            "导入脚本",
                            leading=shad.LucideIcons.PLUS,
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
                        shad.Progress(value=None, width=220, color=ft.Colors.WHITE),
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
