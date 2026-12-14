"""任务页面：任务的新增、删除、修改、查询；新增/编辑时可关联一个脚本、
批量筛选用例，并配置执行参数的默认值（环境变量，或 pytest 选项/开关）。
pytest 选项可从脚本目录的 ``pytest --help`` 自动发现。"""

import asyncio
import fnmatch
from dataclasses import dataclass, replace
from pathlib import Path

import flet as ft

from models import CaseSet, ParamKind, ParamSource, Task, TaskParam
from services import app_log, pytest_options, script_importers, script_store, task_store
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
    PARAM_KIND_OPTIONS,
    SOURCE_OPTIONS,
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


@dataclass
class CaseItem:
    """一条用例在筛选视图中的数据。"""

    key: str  # "文件/类/用例名"
    name: str  # 用例名
    sets: str  # 所属测试集合路径，如 "test_login.py/TestLogout"
    description: str  # 测试描述
    tags: list[str]  # 标签
    set_paths: tuple[str, ...] = ()  # 所属各级测试集合路径（含祖先，自根至叶）


def _iter_cases(
    cases, prefix: str = "", set_path: str = "", set_chain: tuple[str, ...] = ()
) -> list[CaseItem]:
    """把脚本的用例树摊平为筛选视图数据列表。"""
    items: list[CaseItem] = []
    for case in cases:
        if isinstance(case, CaseSet):
            title = case.title or case.name
            path = f"{set_path}/{title}" if set_path else title
            items.extend(
                _iter_cases(
                    case.cases,
                    prefix=f"{prefix}{title}/",
                    set_path=path,
                    set_chain=(*set_chain, path),
                )
            )
        else:
            items.append(
                CaseItem(
                    key=f"{prefix}{case.name}",
                    name=case.name,
                    sets=set_path,
                    description=case.description,
                    tags=list(case.tags),
                    set_paths=tuple(set_chain),
                )
            )
    return items


def _term_match(pattern: str, text: str) -> bool:
    """通用匹配：含 ``*``/``?`` 时按通配符（自动包裹 ``*``），否则不区分大小写子串匹配。"""
    pattern = (pattern or "").lower()
    if not pattern:
        return True
    text = (text or "").lower()
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatchcase(text, f"*{pattern}*")
    return pattern in text


def _match_tags(pattern: str, tags: list[str]) -> bool:
    """标签匹配：含 ``*``/``?`` 时按通配符，否则子串匹配。"""
    pattern = (pattern or "").lower()
    if not pattern:
        return True
    if "*" in pattern or "?" in pattern:
        return any(fnmatch.fnmatchcase(t.lower(), pattern) for t in tags)
    return any(pattern in t.lower() for t in tags)


def _match_set(set_filter: str, item_sets: str) -> bool:
    """测试集合下拉筛选：精确命中所选集合，且自动包含其子集合（层级包含）。

    含 ``*``/``?`` 时退化为通配符匹配。
    """
    pattern = (set_filter or "").lower()
    if not pattern:
        return True
    text = (item_sets or "").lower()
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatchcase(text, f"*{pattern}*")
    return text == pattern or text.startswith(pattern + "/")


def _match_filter(query: str, item: CaseItem) -> bool:
    """用例筛选：空格分隔多个条件，条件之间是“与”关系，可自由组合。

    - ``name:xxx``：按用例名过滤；
    - ``set:xxx``：按测试集合（文件/类）过滤；
    - ``desc:xxx``：按测试描述过滤；
    - ``tag:xxx`` / ``@xxx``：按标签过滤；
    - 不带前缀的条件：对 "文件/类/用例名" 全路径过滤。

    所有条件都支持 ``*``/``?`` 通配符（如 ``set:test_*.py``、``desc:*登录*``），
    不含通配符时不区分大小写子串匹配。
    """
    terms = (query or "").split()
    if not terms:
        return True
    for term in terms:
        lower = term.lower()
        if lower.startswith("tag:"):
            ok = _match_tags(lower[4:], item.tags)
        elif lower.startswith("@") and len(lower) > 1:
            ok = _match_tags(lower[1:], item.tags)
        elif lower.startswith("name:"):
            ok = _term_match(lower[5:], item.name)
        elif lower.startswith("set:"):
            ok = _term_match(lower[4:], item.sets)
        elif lower.startswith("desc:"):
            ok = _term_match(lower[5:], item.description)
        else:
            ok = _term_match(lower, item.key)
        if not ok:
            return False
    return True


def _filter_cases(
    case_items: list[CaseItem], filters: dict
) -> tuple[list[CaseItem], list[str], list[str]]:
    """应用筛选条件，返回（可见用例, 标签选项, 集合选项）。

    标签/集合选项按分面搜索语义：分别基于除自身外其他条件（用例名/集合/
    描述/标签）的命中结果实时更新，并保留当前已选中的值以免下拉框丢失选择。
    集合选项包含命中用例所属的各级祖先集合。
    """
    case_q = filters.get("case", "")
    set_f = filters.get("set", "")
    desc_q = filters.get("desc", "")
    tag = filters.get("tag", "")

    def base_for(exclude: str) -> list[CaseItem]:
        return [
            it
            for it in case_items
            if (exclude == "case" or _match_filter(case_q, it))
            and (exclude == "set" or _match_set(set_f, it.sets))
            and (exclude == "desc" or _term_match(desc_q, it.description))
            and (exclude == "tag" or not tag or tag in it.tags)
        ]

    visible = base_for("")

    tags = sorted({t for it in base_for("tag") for t in it.tags})
    if tag and tag not in tags:
        tags.append(tag)
        tags.sort()

    set_options: set[str] = set()
    for it in base_for("set"):
        set_options.update(it.set_paths or ((it.sets,) if it.sets else ()))
    if set_f:
        set_options.add(set_f)

    return visible, tags, sorted(set_options)


def _find_script_index(scripts, task: Task) -> int | None:
    for i, s in enumerate(scripts):
        path = str(s.path) if s.path is not None else ""
        if path == task.script_path and s.name == task.script_name:
            return i
    return None


def _param_row(i, p: TaskParam, cb):
    """单个执行参数（默认值）的编辑行。"""
    is_option = p.source == ParamSource.OPTION
    is_flag = is_option and p.kind == ParamKind.FLAG
    controls: list[ft.Control] = [
        ft.Dropdown(
            label="来源",
            value=p.source.value,
            options=SOURCE_OPTIONS,
            width=140,
            on_select=lambda e, i=i: cb["param_source"](i, e),
        ),
        ft.TextField(
            label="名称",
            value=p.name,
            expand=True,
            hint_text="--option-name" if is_option else "ENV_NAME",
            on_change=lambda e, i=i: cb["param_change"](i, "name", e),
        ),
    ]
    if is_option:
        controls.append(
            ft.Dropdown(
                label="形式",
                value=p.kind.value,
                options=PARAM_KIND_OPTIONS,
                width=110,
                on_select=lambda e, i=i: cb["param_kind"](i, e),
            )
        )
    if is_flag:
        controls.append(
            ft.Checkbox(
                label="默认勾选",
                value=p.value.strip().lower() == "true",
                on_change=lambda e, i=i: cb["param_flag"](i, e),
            )
        )
    elif p.choices:
        controls.append(
            ft.Dropdown(
                label="默认值",
                value=p.value if p.value in p.choices else None,
                options=[ft.dropdown.Option(key=c, text=c) for c in p.choices],
                expand=True,
                on_select=lambda e, i=i: cb["param_change_dropdown"](i, e),
            )
        )
    else:
        controls.append(
            ft.TextField(
                label="默认值",
                value=p.value,
                expand=True,
                hint_text="计划中可覆盖；支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S",
                on_change=lambda e, i=i: cb["param_change"](i, "value", e),
            )
        )
    controls.append(
        ft.Container(
            content=ft.Icon(ft.Icons.DELETE_OUTLINE, size=18, color=ft.Colors.RED),
            padding=6,
            border_radius=6,
            ink=True,
            on_click=lambda e, i=i: cb["param_remove"](i),
        )
    )
    return ft.Row(
        controls,
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _is_canoe_script(script_path: str) -> bool:
    """脚本路径是否为 CANoe 工程（由 CANoe 导入器的扩展名判定）。"""
    canoe = script_importers.find("canoe")
    return canoe is not None and Path(script_path).suffix.lower().removeprefix(".") in canoe.extensions


def _option_add_row(draft, discovered, discovering, cb):
    """常用 pytest 内置选项与脚本自定义选项：选择后加入任务参数。"""
    added = {p.name for p in draft.params if p.source == ParamSource.OPTION}
    available = pytest_options.available_options(discovered)
    options = [
        ft.dropdown.Option(
            key=o.name,
            text=f"{o.name}  {o.help}".strip()[:80],
        )
        for o in available
        if o.name not in added
    ]
    if discovering:
        hint = "正在解析 pytest 自定义选项…"
    elif not discovered:
        hint = "可添加常用 pytest 选项；脚本暂无自定义选项"
    else:
        hint = "可添加常用 pytest 选项或脚本自定义选项"
    return ft.Row(
        [
            ft.Dropdown(
                label="从 pytest 常用/自定义选项添加",
                options=options,
                hint_text=hint,
                expand=True,
                on_select=cb["option_add"],
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _task_form(
    title, draft, scripts, all_case_keys, visible_items, filters, all_tags, all_sets,
    discovered, discovering, timeout_text, show_errors, cb,
):
    """新增/编辑任务的表单。"""
    script_index = _find_script_index(scripts, draft)

    param_rows = [_param_row(i, p, cb) for i, p in enumerate(draft.params)]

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
        )
    else:
        case_box = ft.Container(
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
            border=ft.Border.all(1, ft.Colors.GREY_300),
            border_radius=8,
            padding=10,
        )

    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    ft.TextField(
                        label="任务名（必填）",
                        value=draft.name,
                        expand=True,
                        error=required_error(draft.name, show_errors),
                        on_change=lambda e: cb["field"]("name", e),
                    ),
                    ft.TextField(
                        label="描述",
                        value=draft.description,
                        expand=True,
                        on_change=lambda e: cb["field"]("description", e),
                    ),
                    ft.TextField(
                        label="执行超时（秒）",
                        value=timeout_text,
                        width=180,
                        hint_text="留空=不限制，可填秒数限时",
                        on_change=lambda e: cb["timeout_change"](e),
                    ),
                ],
                spacing=12,
            ),
            ft.Dropdown(
                label="脚本（必填，选择 1 个已有脚本）",
                value=str(script_index) if script_index is not None else None,
                options=[
                    ft.dropdown.Option(key=str(i), text=f"{s.name}（{s.path}）")
                    for i, s in enumerate(scripts)
                ],
                hint_text="暂无脚本，请先在脚本页导入",
                error_text="请选择脚本" if show_errors and script_index is None else None,
                expand=True,
                on_select=cb["script"],
            ),
            section_title("筛选用例"),
            ft.Row(
                [
                    ft.TextField(
                        label="用例筛选（name:/set:/desc:/tag: 前缀、* ? 通配符、空格组合）",
                        value=filters["case"],
                        expand=True,
                        on_change=cb["case_search"],
                    ),
                    ft.Dropdown(
                        label="标签",
                        value=filters["tag"] or "__all__",
                        options=[
                            ft.dropdown.Option(key="__all__", text="全部标签"),
                            *[ft.dropdown.Option(key=t, text=t) for t in all_tags],
                        ],
                        width=160,
                        on_select=cb["tag_filter"],
                    ),
                    btn("全选筛选结果", lambda e: cb["batch"](True)),
                    btn("清除筛选结果", lambda e: cb["batch"](False)),
                ],
                spacing=10,
            ),
            ft.Row(
                [
                    ft.Dropdown(
                        label="测试集合",
                        value=filters["set"] or "__all__",
                        options=[
                            ft.dropdown.Option(key="__all__", text="全部集合"),
                            *[ft.dropdown.Option(key=s, text=s) for s in all_sets],
                        ],
                        expand=True,
                        on_select=cb["set_filter"],
                    ),
                    ft.TextField(
                        label="测试描述筛选（* ? 通配符）",
                        value=filters["desc"],
                        expand=True,
                        on_change=cb["desc_search"],
                    ),
                ],
                spacing=10,
            ),
            ft.Text(
                f"已选 {len(draft.case_keys)} / {len(all_case_keys)} 条用例",
                size=13,
                weight=ft.FontWeight.W_500,
                color=ft.Colors.GREY,
            ),
            case_box,
            section_title("执行参数（默认值；测试计划中可覆盖）"),
            *([] if _is_canoe_script(draft.script_path) else [_option_add_row(draft, discovered, discovering, cb)]),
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

    scripts = script_store.get_scripts()

    case_items: list[CaseItem] = []
    script_options: list = []  # 当前脚本的 pytest 选项（导入时已解析，直接可用）
    if draft is not None:
        idx = _find_script_index(scripts, draft)
        if idx is not None:
            case_items = _iter_cases(scripts[idx].cases)
            stored = scripts[idx].options
            script_options = list(stored) if stored is not None else list(discovered)
    all_case_keys = [it.key for it in case_items]
    visible_items, all_tags, all_sets = _filter_cases(
        case_items,
        {"case": case_query, "set": set_filter, "desc": desc_query, "tag": tag_filter},
    )
    visible_case_keys = [it.key for it in visible_items]

    def on_search(e):
        set_query(e.control.value or "")

    async def _auto_discover(index):
        """旧存档脚本未解析过选项：自动补解析一次并存回脚本，无需手动发现。"""
        s = scripts[index]
        folder = str(s.path) if s.path is not None else ""
        if s.options is not None or not folder or not Path(folder).is_dir():
            return
        if _is_canoe_script(folder):
            return
        set_discovering(True)
        try:
            found = await asyncio.to_thread(pytest_options.discover, folder)
        except Exception:
            logger.exception("自动解析 pytest 选项失败：%s", folder)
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
        set_draft(Task())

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
        if not draft.name.strip() or not draft.script_path.strip():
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
        set_draft(
            replace(
                draft,
                script_name=s.name,
                script_path=str(s.path) if s.path is not None else "",
                case_keys=[],
            )
        )
        await _auto_discover(int(key))

    def on_case_select(keys):
        # DataTable 多选回调：整组替换已选用例（保持排序稳定）
        set_draft(replace(draft, case_keys=sorted(set(keys))))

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
                timeout_text,
                show_errors,
                cb,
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
                            "count": str(len(t.case_keys)),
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
            ft.TextField(
                label="搜索任务（名称/描述/脚本）",
                value=query,
                expand=True,
                on_change=on_search,
            ),
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
