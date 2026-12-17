"""任务页面：任务的新增、删除、修改、查询；新增/编辑时可关联一个脚本、
批量筛选用例，并配置执行参数的默认值（环境变量，或 pytest 选项/开关）。
pytest 选项可从脚本目录的 ``pytest --help`` 自动发现。"""

import asyncio
from dataclasses import replace
from pathlib import Path

import flet as ft
import flet_shadcn_ui as shad

from models import CaseMode, ParamKind, ParamSource, Task, TaskParam
from models.case import count_cases
from services import app_log, pytest_options, script_store, task_store
from services.case_filter import (
    CaseItem,
    filter_cases,
    is_canoe_script,
    iter_cases,
)
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
    PARAM_KIND_OPTIONS,
    SOURCE_OPTIONS,
    Checkbox,
    Input,
    Select,
    btn,
    confirm_dialog,
    empty_hint,
    page_title,
    required_error,
    section_title,
    show_message,
)

logger = app_log.get_logger(__name__)

_SOURCE_LABELS = {ParamSource.ENV: "环境变量", ParamSource.OPTION: "pytest 选项"}


def _normalized(p: TaskParam) -> TaskParam:
    """按来源/形式规整默认值：开关只保留 true/false，键值不保留开关值。"""
    is_flag = p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG
    if is_flag:
        return replace(p, value="true" if p.value.strip().lower() == "true" else "false")
    if p.value.strip().lower() in ("true", "false"):
        return replace(p, value="")
    return p


def _param_summary(p: TaskParam) -> str:
    if p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG:
        return f"{p.name}[{_SOURCE_LABELS[p.source]}·开关]"
    return f"{p.name}[{_SOURCE_LABELS[p.source]}]"

# 用例表格列宽（逻辑像素）：为各列最小宽；文本列 fill 自适应拉宽、无上限
_CASE_COL_NAME_WIDTH = 220
_CASE_COL_TAG_WIDTH = 180

# 任务列表列宽（逻辑像素）：同上，窄窗口下表格自动横向滚动
_COL_NAME_WIDTH = 150
_COL_SCRIPT_WIDTH = 160
_COL_COUNT_WIDTH = 90
_COL_PARAM_WIDTH = 180
_COL_ACTION_WIDTH = 150


def _find_script_index(scripts, task: Task) -> int | None:
    for i, s in enumerate(scripts):
        if s.id == task.script_id:
            return i
    return None


def _param_row(i, p: TaskParam, cb):
    """单个执行参数（默认值）的编辑行。"""
    is_option = p.source == ParamSource.OPTION
    is_flag = is_option and p.kind == ParamKind.FLAG
    controls: list[ft.Control] = [
        Select(
            label="来源",
            value=p.source.value,
            options=SOURCE_OPTIONS,
            width=140,
            on_change=lambda e, i=i: cb["param_source"](i, e),
        ),
        Input(
            label="名称",
            value=p.name,
            expand=True,
            placeholder="--option-name" if is_option else "ENV_NAME",
            on_change=lambda e, i=i: cb["param_change"](i, "name", e),
        ),
    ]
    if is_option:
        controls.append(
            Select(
                label="形式",
                value=p.kind.value,
                options=PARAM_KIND_OPTIONS,
                width=110,
                on_change=lambda e, i=i: cb["param_kind"](i, e),
            )
        )
    if is_flag:
        controls.append(
            Checkbox(
                label="默认勾选",
                value=p.value.strip().lower() == "true",
                on_change=lambda e, i=i: cb["param_flag"](i, e),
            )
        )
    elif p.choices:
        controls.append(
            Select(
                label="默认值",
                value=p.value if p.value in p.choices else None,
                options=[shad.SelectOption(value=c, text=c) for c in p.choices],
                expand=True,
                on_change=lambda e, i=i: cb["param_change_dropdown"](i, e),
            )
        )
    else:
        controls.append(
            Input(
                label="默认值",
                value=p.value,
                expand=True,
                placeholder="计划中可覆盖；支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S",
                on_change=lambda e, i=i: cb["param_change"](i, "value", e),
            )
        )
    controls.append(
        shad.IconButton(
            icon=shad.LucideIcons.TRASH_2,
            variant=shad.ButtonVariant.GHOST,
            color=ft.Colors.RED,
            tooltip="删除参数",
            on_click=lambda e, i=i: cb["param_remove"](i),
        )
    )
    return ft.Row(
        controls,
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )



def _option_add_row(draft, discovered, discovering, cb, error=""):
    """脚本自定义选项与 pytest 内置选项分开提供：选择后加入任务参数。

    ``error`` 为脚本自定义选项解析失败原因：展示提示并禁用该栏（不静默
    显示为空选项），pytest 内置选项不受影响。
    """
    added = {p.name for p in draft.params if p.source == ParamSource.OPTION}
    custom, builtin = pytest_options.grouped_options(discovered)

    def _items(options):
        return [
            shad.SelectOption(
                value=o.name,
                text=f"{o.name}  {o.help}".strip()[:80],
            )
            for o in options
            if o.name not in added
        ]

    if discovering:
        custom_hint = "正在解析脚本自定义选项…"
    elif error:
        custom_hint = "自定义选项解析失败（原因见下方提示）"
    elif not custom:
        custom_hint = "脚本无自定义选项（conftest 未声明 pytest_addoption）"
    else:
        custom_hint = "来自脚本 conftest 的 pytest_addoption 声明"
    row = ft.Row(
        [
            Select(
                label="脚本自定义选项",
                options=_items(custom),
                placeholder=custom_hint,
                disabled=discovering or bool(error) or not custom,
                expand=True,
                on_change=cb["option_add"],
            ),
            Select(
                label="pytest 内置选项",
                options=_items(builtin),
                placeholder="pytest 原生/常用内置选项",
                expand=True,
                on_change=cb["option_add"],
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    if not error:
        return row
    return ft.Column(
        [
            row,
            shad.Alert(
                variant=shad.AlertVariant.DESTRUCTIVE,
                title="脚本自定义选项解析失败",
                description=error,
                icon=shad.LucideIcons.CIRCLE_ALERT,
            ),
        ],
        spacing=4,
    )


def _task_form(
    title, draft, scripts, all_case_keys, visible_items, filters, all_tags, all_sets,
    discovered, discovering, discover_error, timeout_text, show_errors, cb,
    *, all_case_count: int | None = None,
):
    """新增/编辑任务的表单。"""
    script_index = _find_script_index(scripts, draft)
    if all_case_count is None:
        all_case_count = (
            count_cases(scripts[script_index].cases)
            if script_index is not None
            else 0
        )
    param_rows = [_param_row(i, p, cb) for i, p in enumerate(draft.params)]
    is_all_mode = draft.case_mode == CaseMode.ALL

    case_controls: list[ft.Control] = [
        section_title("用例范围"),
        ft.Row(
            [
                Checkbox(
                    label="执行全部用例（动态跟随脚本，新增用例自动包含）",
                    value=is_all_mode,
                    on_change=cb["case_mode"],
                )
            ],
            tight=True,
        ),
    ]

    if is_all_mode:
        case_controls.append(
            shad.Card(
                content=ft.Column(
                    [
                        ft.Text(
                            f"将执行脚本当前全部用例（共 {all_case_count} 条）",
                            size=14,
                            weight=ft.FontWeight.W_500,
                        ),
                        ft.Text(
                            "新增用例会自动包含；不逐条勾选用例，也不占用任务用例列表。",
                            size=12,
                            color=ft.Colors.GREY,
                        ),
                    ],
                    spacing=4,
                ),
                height=110,
                padding=12,
            )
        )
    else:
        # 用例选择/展示：DataTable（复选框多选、文本列自适应、溢出横向滚动）
        if visible_items:
            case_box = DataTable(
                columns=[
                    TableColumn("用例名", "key", width=_CASE_COL_NAME_WIDTH, fill=True),
                    TableColumn("标签", "tags", width=_CASE_COL_TAG_WIDTH),
                    TableColumn("描述", "desc", width=200, fill=True),
                ],
                rows=[
                    TableRow(
                        key=it.key,
                        values={
                            "key": it.key,
                            "tags": ", ".join(it.tags),
                            "desc": it.description,
                        },
                    )
                    for it in visible_items
                ],
                selectable=True,
                selected_keys=draft.case_keys,
                on_select_change=cb["case_select"],
                height=320,
                render_batch_size=200,
            )
        else:
            case_box = shad.Card(
                content=ft.Column(
                    [
                        ft.Text(
                            "请选择脚本后筛选用例" if not all_case_keys else "没有匹配的用例",
                            color=ft.Colors.GREY,
                        )
                    ],
                    spacing=4,
                ),
                expand=True,
                height=320,
                padding=10,
            )
        case_controls.extend(
            [
                ft.Row(
                    [
                        Input(
                            label="用例筛选（name:/set:/desc:/tag: 前缀、* ? 通配符、空格组合）",
                            value=filters["case"],
                            expand=True,
                            on_change=cb["case_search"],
                        ),
                        Select(
                            label="标签",
                            value=filters["tag"] or "__all__",
                            options=[
                                shad.SelectOption(value="__all__", text="全部标签"),
                                *[shad.SelectOption(value=t, text=t) for t in all_tags],
                            ],
                            width=160,
                            on_change=cb["tag_filter"],
                        ),
                        btn("全选筛选结果", lambda e: cb["batch"](True)),
                        btn("清除筛选结果", lambda e: cb["batch"](False)),
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                ft.Row(
                    [
                        Select(
                            label="测试集合",
                            value=filters["set"] or "__all__",
                            options=[
                                shad.SelectOption(value="__all__", text="全部集合"),
                                *[shad.SelectOption(value=s, text=s) for s in all_sets],
                            ],
                            expand=True,
                            on_change=cb["set_filter"],
                        ),
                        Input(
                            label="测试描述筛选（* ? 通配符）",
                            value=filters["desc"],
                            expand=True,
                            on_change=cb["desc_search"],
                        ),
                    ],
                    spacing=10,
                ),
                ft.Row(
                    [
                        shad.Badge(
                            f"已选 {len(draft.case_keys)} / {len(all_case_keys)} 条用例",
                            variant=shad.BadgeVariant.SECONDARY,
                        )
                    ],
                    tight=True,
                ),
            ]
        )
        if not draft.case_keys:
            case_controls.append(
                ft.Text(
                    "未选择任何用例：任务可以保存，但不会出现在测试计划的可选任务中。",
                    size=12,
                    color=ft.Colors.RED,
                )
            )
        case_controls.append(case_box)

    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    Input(
                        label="任务名（必填）",
                        value=draft.name,
                        expand=True,
                        error_text=required_error(draft.name, show_errors),
                        on_change=lambda e: cb["field"]("name", e),
                    ),
                    Input(
                        label="描述",
                        value=draft.description,
                        expand=True,
                        on_change=lambda e: cb["field"]("description", e),
                    ),
                    Input(
                        label="执行超时（秒）",
                        value=timeout_text,
                        width=180,
                        placeholder="留空=不限制，可填秒数限时",
                        on_change=lambda e: cb["timeout_change"](e),
                    ),
                ],
                spacing=12,
            ),
            Select(
                label="脚本（必填，选择 1 个已有脚本）",
                value=str(script_index) if script_index is not None else None,
                options=[
                    shad.SelectOption(value=str(i), text=f"{s.name}（{s.path}）")
                    for i, s in enumerate(scripts)
                ],
                placeholder="暂无脚本，请先在脚本页导入",
                error_text="请选择脚本" if show_errors and script_index is None else None,
                expand=True,
                on_change=cb["script"],
            ),
            *case_controls,
            section_title("执行参数（默认值；测试计划中可覆盖）"),
            *([] if is_canoe_script(draft.script_path) else [_option_add_row(draft, discovered, discovering, cb, discover_error)]),
            *param_rows,
            btn("添加环境变量", cb["param_add"]),
            ft.Row(
                [
                    btn("保存", cb["save"], primary=True),
                    btn("取消", cb["cancel"]),
                ],
                spacing=10,
            ),
        ],
        spacing=12,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
    )


@ft.component
def TaskView():
    tasks, set_tasks = ft.use_state(task_store.get_tasks())
    query, set_query = ft.use_state("")
    case_query, set_case_query = ft.use_state("")
    set_filter, set_set_filter = ft.use_state("")
    desc_query, set_desc_query = ft.use_state("")
    tag_filter, set_tag_filter = ft.use_state("")
    draft, set_draft = ft.use_state(None)
    draft_index, set_draft_index = ft.use_state(None)
    show_errors, set_show_errors = ft.use_state(False)
    timeout_text, set_timeout_text = ft.use_state("")  # 执行超时输入（空=不限制）
    discovered, set_discovered = ft.use_state([])  # 旧存档脚本自动补解析出的 pytest 选项
    discovering, set_discovering = ft.use_state(False)  # 自动补解析进行中
    discover_error, set_discover_error = ft.use_state("")  # 选项解析失败原因（展示给用户）

    scripts = script_store.get_scripts()

    case_items: list[CaseItem] = []
    script_options: list = []  # 当前脚本的 pytest 选项（导入时已解析，直接可用）
    all_case_count = 0
    selected_mode = draft is not None and draft.case_mode == CaseMode.SELECTED
    if draft is not None:
        idx = _find_script_index(scripts, draft)
        if idx is not None:
            all_case_count = count_cases(scripts[idx].cases)
            stored = scripts[idx].options
            script_options = list(stored) if stored is not None else list(discovered)
            if draft.case_mode == CaseMode.SELECTED:
                case_items = iter_cases(scripts[idx].cases)
    all_case_keys = [it.key for it in case_items]
    if selected_mode:
        visible_items, all_tags, all_sets = filter_cases(
            case_items,
            {"case": case_query, "set": set_filter, "desc": desc_query, "tag": tag_filter},
        )
    else:
        visible_items, all_tags, all_sets = [], [], []
    visible_case_keys = [it.key for it in visible_items]

    def on_search(e):
        set_query(e.control.value or "")

    async def _auto_discover(index):
        """脚本未解析出选项（未解析或上次解析为空）：自动补解析并存回脚本。

        解析失败（如 conftest 加载失败、依赖缺失）时把原因展示到界面上，
        不再静默显示为空选项。
        """
        s = scripts[index]
        folder = str(s.path) if s.path is not None else ""
        if s.options or not folder or not Path(folder).is_dir():
            return
        if is_canoe_script(folder):
            return
        set_discovering(True)
        set_discover_error("")
        try:
            found = await asyncio.to_thread(pytest_options.discover, folder)
        except Exception as ex:
            logger.exception("自动解析 pytest 选项失败：%s", folder)
            set_discover_error(str(ex))
            return
        finally:
            set_discovering(False)
        script_store.update_script(index, replace(s, options=list(found)))
        set_discovered(list(found))

    def start_create(e):
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_draft_index(None)
        set_show_errors(False)
        set_timeout_text("")
        set_discovered([])
        set_discover_error("")
        set_draft(Task(case_mode=CaseMode.SELECTED))

    async def start_edit(index):
        task = tasks[index]
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_draft_index(index)
        set_show_errors(False)
        set_timeout_text("" if task.timeout_s is None else str(task.timeout_s))
        set_discovered([])
        set_discover_error("")
        set_draft(
            replace(
                task,
                case_keys=list(task.case_keys),
                params=[replace(p, choices=list(p.choices)) for p in task.params],
            )
        )
        await _auto_discover(index)

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_save(e):
        # 必填校验：任务名与脚本
        if not draft.name.strip() or not draft.script_id:
            set_show_errors(True)  # 必填项未填写：显示错误提示
            return
        # 执行超时：留空=不限制，填秒数则限时，必须为非负整数
        raw_timeout = (timeout_text or "").strip()
        if raw_timeout == "":
            timeout_s = None
        else:
            try:
                timeout_s = int(raw_timeout)
            except ValueError:
                show_message(f"执行超时必须为整数（秒）：{raw_timeout}", title="保存失败")
                return
            if timeout_s < 0:
                show_message("执行超时不能为负数（秒）", title="保存失败")
                return
        task = replace(draft, name=draft.name.strip(), timeout_s=timeout_s)
        try:
            if draft_index is None:
                task_store.add_task(task)
            else:
                task_store.update_task(draft_index, task)
        except ValueError as ex:  # 任务名查重失败
            show_message(str(ex), title="保存失败")
            return
        set_tasks(task_store.get_tasks())
        set_draft(None)
        set_draft_index(None)
        set_show_errors(False)

    def on_delete_request(index):
        refs = task_store.find_task_references(index)

        def confirm():
            affected = task_store.delete_task_with_refs(index)
            set_tasks(task_store.get_tasks())
            if affected:
                show_message(
                    "已删除任务，并从以下计划中移除该任务（计划保留）：\n" + "、".join(affected),
                    title="删除完成",
                )

        warn = ""
        if refs:
            warn = (
                f"\n该任务被 {len(refs)} 个计划引用：{'、'.join(refs)}。"
                "删除后将从这些计划中移除该任务（计划保留）。"
            )
        confirm_dialog(
            f"确定删除任务“{tasks[index].name}”吗？此操作不可恢复。{warn}",
            confirm,
            title="删除任务",
        )

    # ---- 表单编辑回调 ----

    def on_field(field, e):
        set_draft(replace(draft, **{field: e.control.value or ""}))

    def on_timeout_change(e):
        set_timeout_text(e.control.value or "")

    async def on_script_select(e):
        key = e.control.value
        if key is None:
            return
        s = scripts[int(key)]
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_discovered([])
        set_discover_error("")
        set_draft(
            replace(
                draft,
                script_id=s.id,
                script_name=s.name,
                script_path=str(s.path) if s.path is not None else "",
                case_keys=[],
            )
        )
        await _auto_discover(int(key))

    def on_case_select(keys):
        # DataTable 多选回调：整组替换已选用例（保持排序稳定）
        set_draft(replace(draft, case_keys=sorted(set(keys))))

    def on_case_mode(e):
        mode = CaseMode.ALL if e.control.value else CaseMode.SELECTED
        set_draft(replace(draft, case_mode=mode, case_keys=[]))

    def on_batch(checked):
        keys = set(draft.case_keys)
        if checked:
            keys |= set(visible_case_keys)
        else:
            keys -= set(visible_case_keys)
        set_draft(replace(draft, case_keys=sorted(keys)))

    def on_case_search(e):
        set_case_query(e.control.value or "")

    def on_set_filter(e):
        v = e.control.value
        set_set_filter("" if v == "__all__" else (v or ""))

    def on_desc_search(e):
        set_desc_query(e.control.value or "")

    def on_tag_filter(e):
        v = e.control.value
        set_tag_filter("" if v == "__all__" else (v or ""))

    def on_param_change(index, field, e):
        params = list(draft.params)
        params[index] = replace(params[index], **{field: e.control.value or ""})
        set_draft(replace(draft, params=params))

    def on_param_change_dropdown(index, e):
        params = list(draft.params)
        params[index] = replace(params[index], value=e.control.value or "")
        set_draft(replace(draft, params=params))

    def on_param_flag(index, e):
        params = list(draft.params)
        params[index] = replace(params[index], value="true" if e.control.value else "false")
        set_draft(replace(draft, params=params))

    def on_param_source(index, e):
        params = list(draft.params)
        source = ParamSource(e.control.value)
        kind = params[index].kind if source == ParamSource.OPTION else ParamKind.VALUE
        params[index] = _normalized(replace(params[index], source=source, kind=kind))
        set_draft(replace(draft, params=params))

    def on_param_kind(index, e):
        params = list(draft.params)
        params[index] = _normalized(replace(params[index], kind=ParamKind(e.control.value)))
        set_draft(replace(draft, params=params))

    def on_param_add(e):
        set_draft(replace(draft, params=[*draft.params, TaskParam()]))

    def on_param_remove(index):
        set_draft(replace(draft, params=draft.params[:index] + draft.params[index + 1:]))

    def on_option_add(e):
        available = pytest_options.available_options(script_options)
        option = next((o for o in available if o.name == e.control.value), None)
        if option is None:
            return
        is_flag = option.kind == ParamKind.FLAG
        new_param = TaskParam(
            name=option.name,
            source=ParamSource.OPTION,
            kind=option.kind,
            value=(
                "false"
                if is_flag
                else r"Reports\{key}_{datetime}.html"
                if option.name == "--html"
                else ""
            ),
            choices=list(option.choices),
        )
        set_draft(replace(draft, params=[*draft.params, new_param]))

    cb = {
        "field": on_field,
        "timeout_change": on_timeout_change,
        "script": on_script_select,
        "case_mode": on_case_mode,
        "case_select": on_case_select,
        "batch": on_batch,
        "case_search": on_case_search,
        "set_filter": on_set_filter,
        "desc_search": on_desc_search,
        "tag_filter": on_tag_filter,
        "param_change": on_param_change,
        "param_change_dropdown": on_param_change_dropdown,
        "param_flag": on_param_flag,
        "param_source": on_param_source,
        "param_kind": on_param_kind,
        "param_add": on_param_add,
        "param_remove": on_param_remove,
        "option_add": on_option_add,
        "save": on_save,
        "cancel": on_cancel,
    }

    # ---- 页面渲染 ----

    q = (query or "").strip()
    visible_tasks = [
        (i, t)
        for i, t in enumerate(tasks)
        if not q or q in t.name or q in t.description or q in t.script_name
    ]
    scripts_by_id = {script.id: script for script in scripts}

    def _task_case_count_text(task: Task) -> str:
        if task.case_mode == CaseMode.ALL:
            script = scripts_by_id.get(task.script_id)
            return (
                f"全部（{count_cases(script.cases)}）"
                if script is not None
                else "全部"
            )
        return str(len(task.case_keys))

    content: list[ft.Control] = [
        ft.Row(
            [
                page_title("任务", expand=True),
                btn("新增任务", start_create, primary=True),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    ]

    if draft is not None:
        content.append(
            _task_form(
                "新增任务" if draft_index is None else "编辑任务",
                draft,
                scripts,
                all_case_keys,
                visible_items,
                {
                    "case": case_query,
                    "set": set_filter,
                    "desc": desc_query,
                    "tag": tag_filter,
                },
                all_tags,
                all_sets,
                script_options,
                discovering,
                discover_error,
                timeout_text,
                show_errors,
                cb,
                all_case_count=all_case_count,
            )
        )
    elif not tasks:
        content.append(empty_hint("暂无任务，点击右上角“新增任务”。"))
    elif not visible_tasks:
        content.append(empty_hint("没有匹配的任务。"))
    else:
        content.append(
            DataTable(
                columns=[
                    # 文本列 fill 自适应拉宽（width 为最小宽、无上限）；
                    # 窗口窄于各列最小宽之和时表格自动横向滚动
                    TableColumn("任务名", "name", width=_COL_NAME_WIDTH, fill=True, sortable=True),
                    TableColumn("描述", "desc", width=150, fill=True),
                    TableColumn("脚本", "script", width=_COL_SCRIPT_WIDTH, fill=True),
                    TableColumn("用例数", "count", width=_COL_COUNT_WIDTH, align="center"),
                    TableColumn("参数", "params", width=_COL_PARAM_WIDTH, fill=True),
                    TableColumn(
                        "操作", "actions", width=_COL_ACTION_WIDTH,
                        formatter=lambda r: ft.Row(
                            [
                                btn("编辑", lambda e, i=r.data: asyncio.ensure_future(start_edit(i))),
                                btn(
                                    "删除",
                                    lambda e, i=r.data: on_delete_request(i),
                                    color=ft.Colors.RED,
                                ),
                            ],
                            spacing=8,
                        ),
                    ),
                ],
                rows=[
                    TableRow(
                        key=f"task-{i}",
                        values={
                            "name": t.name,
                            "desc": t.description,
                            "script": t.script_name or "-",
                            "count": _task_case_count_text(t),
                            "params": ", ".join(_param_summary(p) for p in t.params),
                        },
                        data=i,
                    )
                    for i, t in visible_tasks
                ],
            )
        )

    if draft is None:
        content.insert(
            1,
            Input(
                label="搜索任务（名称/描述/脚本）",
                value=query,
                expand=True,
                on_change=on_search,
            ),
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
