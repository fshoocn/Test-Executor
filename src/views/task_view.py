"""任务页面：任务的新增、删除、修改、查询；新增/编辑时可关联一个脚本、
批量筛选用例、配置环境变量参数（常量/变量）。"""

import fnmatch
from dataclasses import dataclass, replace

import flet as ft
import flet_shadcn_ui as shad

from models import CaseSet, EnvParam, ParamKind, Task
from services import script_store, task_store
from views.ui_kit import KIND_OPTIONS, btn


_KIND_LABELS = {ParamKind.CONSTANT: "常量", ParamKind.VARIABLE: "变量"}

# 用例表格列宽（逻辑像素），可按需调整
_CASE_COL_CHECK_WIDTH = 70
_CASE_COL_NAME_WIDTH = 380
_CASE_COL_TAG_WIDTH = 180

# 任务列表列宽（逻辑像素），可按需调整
_COL_NAME_WIDTH = 200
_COL_SCRIPT_WIDTH = 180
_COL_COUNT_WIDTH = 80
_COL_PARAM_WIDTH = 220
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


def _task_form(
    title, draft, scripts, all_case_keys, visible_items, filters, all_tags, all_sets, cb
):
    """新增/编辑任务的表单。"""
    script_index = _find_script_index(scripts, draft)

    param_rows = []
    for i, p in enumerate(draft.params):
        is_var = p.kind == ParamKind.VARIABLE
        param_rows.append(
            ft.Row(
                [
                    ft.TextField(
                        label="参数名",
                        value=p.name,
                        expand=True,
                        on_change=lambda e, i=i: cb["param_change"](i, "name", e),
                    ),
                    ft.Dropdown(
                        label="类型",
                        value=p.kind.value,
                        options=KIND_OPTIONS,
                        width=120,
                        on_select=lambda e, i=i: cb["param_kind"](i, e),
                    ),
                    ft.TextField(
                        label="值",
                        value="" if is_var else p.value,
                        expand=True,
                        disabled=is_var,
                        hint_text="下发测试计划时填写" if is_var else "",
                        on_change=lambda e, i=i: cb["param_change"](i, "value", e),
                    ),
                    ft.Container(
                        content=ft.Icon(
                            ft.Icons.DELETE_OUTLINE, size=18, color=ft.Colors.RED
                        ),
                        padding=6,
                        border_radius=6,
                        ink=True,
                        on_click=lambda e, i=i: cb["param_remove"](i),
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )

    # 用例选择/展示：shad 表格（自带滚动条，过窄时可拖动查看完整数据）
    if visible_items:
        case_box = shad.Table(
            columns=[
                shad.TableColumn("选择", width=_CASE_COL_CHECK_WIDTH),
                shad.TableColumn("用例名", width=_CASE_COL_NAME_WIDTH),
                shad.TableColumn("标签", width=_CASE_COL_TAG_WIDTH),
                shad.TableColumn("描述", fill=True),
            ],
            rows=[
                shad.TableRow(
                    cells=[
                        shad.TableCell(
                            ft.Checkbox(
                                value=it.key in draft.case_keys,
                                data=it.key,
                                on_change=cb["case_toggle"],
                            )
                        ),
                        shad.TableCell(it.key),
                        shad.TableCell(", ".join(it.tags)),
                        shad.TableCell(it.description),
                    ]
                )
                for it in visible_items
            ],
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
                        label="任务名",
                        value=draft.name,
                        expand=True,
                        on_change=lambda e: cb["field"]("name", e),
                    ),
                    ft.TextField(
                        label="描述",
                        value=draft.description,
                        expand=True,
                        on_change=lambda e: cb["field"]("description", e),
                    ),
                ],
                spacing=12,
            ),
            ft.Dropdown(
                label="脚本（选择 1 个已有脚本）",
                value=str(script_index) if script_index is not None else None,
                options=[
                    ft.dropdown.Option(key=str(i), text=f"{s.name}（{s.path}）")
                    for i, s in enumerate(scripts)
                ],
                hint_text="暂无脚本，请先在脚本页导入",
                expand=True,
                on_select=cb["script"],
            ),
            ft.Text("筛选用例", size=16, weight=ft.FontWeight.BOLD),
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
                size=12,
                color=ft.Colors.GREY,
            ),
            case_box,
            ft.Text("环境变量参数", size=16, weight=ft.FontWeight.BOLD),
            *param_rows,
            btn("添加参数", cb["param_add"]),
            ft.Row(
                [
                    btn("保存", cb["save"], primary=True, disabled=not draft.name.strip()),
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

    scripts = script_store.get_scripts()

    case_items: list[CaseItem] = []
    if draft is not None:
        idx = _find_script_index(scripts, draft)
        if idx is not None:
            case_items = _iter_cases(scripts[idx].cases)
    all_case_keys = [it.key for it in case_items]
    visible_items, all_tags, all_sets = _filter_cases(
        case_items,
        {"case": case_query, "set": set_filter, "desc": desc_query, "tag": tag_filter},
    )
    visible_case_keys = [it.key for it in visible_items]

    def on_search(e):
        set_query(e.control.value or "")

    def start_create(e):
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_draft_index(None)
        set_draft(Task())

    def start_edit(index):
        task = tasks[index]
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_draft_index(index)
        set_draft(
            replace(
                task,
                case_keys=list(task.case_keys),
                params=[replace(p) for p in task.params],
            )
        )

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_save(e):
        task = replace(draft, name=draft.name.strip())
        if draft_index is None:
            task_store.add_task(task)
        else:
            task_store.update_task(draft_index, task)
        set_tasks(task_store.get_tasks())
        set_draft(None)
        set_draft_index(None)

    def on_delete_request(index):
        def close_dialog(e):
            ft.context.page.pop_dialog()

        def confirm(e):
            ft.context.page.pop_dialog()
            task_store.delete_task(index)
            set_tasks(task_store.get_tasks())

        ft.context.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("删除任务"),
                content=ft.Text(f"确定删除任务“{tasks[index].name}”吗？此操作不可恢复。"),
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
                        on_click=confirm,
                    ),
                ],
            )
        )

    # ---- 表单编辑回调 ----

    def on_field(field, e):
        set_draft(replace(draft, **{field: e.control.value or ""}))

    def on_script_select(e):
        key = e.control.value
        if key is None:
            return
        s = scripts[int(key)]
        set_case_query("")
        set_set_filter("")
        set_desc_query("")
        set_tag_filter("")
        set_draft(
            replace(
                draft,
                script_name=s.name,
                script_path=str(s.path) if s.path is not None else "",
                case_keys=[],
            )
        )

    def on_case_toggle(e):
        keys = set(draft.case_keys)
        if e.control.value:
            keys.add(e.control.data)
        else:
            keys.discard(e.control.data)
        set_draft(replace(draft, case_keys=sorted(keys)))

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

    def on_param_kind(index, e):
        params = list(draft.params)
        params[index] = replace(params[index], kind=ParamKind(e.control.value))
        set_draft(replace(draft, params=params))

    def on_param_add(e):
        set_draft(replace(draft, params=[*draft.params, EnvParam()]))

    def on_param_remove(index):
        set_draft(replace(draft, params=draft.params[:index] + draft.params[index + 1:]))

    cb = {
        "field": on_field,
        "script": on_script_select,
        "case_toggle": on_case_toggle,
        "batch": on_batch,
        "case_search": on_case_search,
        "set_filter": on_set_filter,
        "desc_search": on_desc_search,
        "tag_filter": on_tag_filter,
        "param_change": on_param_change,
        "param_kind": on_param_kind,
        "param_add": on_param_add,
        "param_remove": on_param_remove,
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
                ft.Text("任务", size=28, weight=ft.FontWeight.BOLD, expand=True),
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
                cb,
            )
        )
    elif not tasks:
        content.append(ft.Text("暂无任务，点击右上角“新增任务”。", color=ft.Colors.GREY))
    elif not visible_tasks:
        content.append(ft.Text("没有匹配的任务。", color=ft.Colors.GREY))
    else:
        content.append(
            shad.Table(
                columns=[
                    shad.TableColumn("任务名", width=_COL_NAME_WIDTH),
                    shad.TableColumn("描述", fill=True),
                    shad.TableColumn("脚本", width=_COL_SCRIPT_WIDTH),
                    shad.TableColumn("用例数", width=_COL_COUNT_WIDTH),
                    shad.TableColumn("参数", width=_COL_PARAM_WIDTH),
                    shad.TableColumn("操作", width=_COL_ACTION_WIDTH),
                ],
                rows=[
                    shad.TableRow(
                        cells=[
                            shad.TableCell(t.name),
                            shad.TableCell(t.description),
                            shad.TableCell(t.script_name or "-"),
                            shad.TableCell(str(len(t.case_keys))),
                            shad.TableCell(
                                ", ".join(
                                    f"{p.name}[{_KIND_LABELS[p.kind]}]"
                                    for p in t.params
                                )
                            ),
                            shad.TableCell(
                                ft.Row(
                                    [
                                        btn(
                                            "编辑",
                                            lambda e, i=i: start_edit(i),
                                        ),
                                        btn(
                                            "删除",
                                            lambda e, i=i: on_delete_request(i),
                                            color=ft.Colors.RED,
                                        ),
                                    ],
                                    spacing=8,
                                )
                            ),
                        ]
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
