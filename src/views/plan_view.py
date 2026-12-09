"""测试计划页面：新建/编辑/删除测试计划。一个计划包含多个测试任务；
所需环境变量按名字合并——同名只填一次，计划内所有任务共享该值。"""

from dataclasses import replace

import flet as ft

from models import FailureAction, ParamKind, TestPlan
from services import (
    notify_store,
    plan_runner,
    plan_service,
    plan_store,
    run_store,
    task_store,
)
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
    KIND_OPTIONS,
    btn,
    confirm_dialog,
    empty_hint,
    page_title,
    required_error,
    section_title,
    show_message,
)

FAILURE_OPTIONS = [
    ft.dropdown.Option(key=FailureAction.STOP.value, text="停止后续测试"),
    ft.dropdown.Option(key=FailureAction.CONTINUE.value, text="继续后续测试"),
]

# 计划列表列宽（逻辑像素）：为各列最小宽；文本列 fill 自适应拉宽、无上限，
# 窗口窄于最小宽之和时表格自动横向滚动
_COL_NAME_WIDTH = 150
_COL_TASK_WIDTH = 200
_COL_NOTIFY_WIDTH = 150
_COL_PARAM_WIDTH = 160
_COL_ACTION_WIDTH = 230


def _plan_form(title, draft, tasks, derived_names, channels, show_errors, cb):
    """新建/编辑测试计划的表单。"""
    param_rows = []
    for i, p in enumerate(draft.params):
        derived = bool(p.name) and p.name in derived_names
        cells = [
            ft.TextField(
                label="参数名",
                value=p.name,
                expand=True,
                disabled=derived,
                on_change=lambda e, i=i: cb["param_change"](i, "name", e),
            ),
            ft.Dropdown(
                label="类型",
                value=p.kind.value,
                options=KIND_OPTIONS,
                width=120,
                disabled=derived,
                on_select=lambda e, i=i: cb["param_kind"](i, e),
            ),
            ft.TextField(
                label="值",
                value=p.value,
                expand=True,
                hint_text="填写后计划内所有任务共享",
                on_change=lambda e, i=i: cb["param_change"](i, "value", e),
            ),
        ]
        param_rows.append(
            ft.Row(
                cells,
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )

    task_rows = []
    for t in tasks:
        row_controls = [
            ft.Checkbox(
                label=f"{t.name}（{t.description}）" if t.description else t.name,
                value=t.name in draft.task_names,
                data=t.name,
                on_change=cb["task_toggle"],
            )
        ]
        if t.name in draft.task_names:
            # 选中的任务各自设置失败处理方案（同一任务在不同计划可不同）
            row_controls.append(
                ft.Dropdown(
                    label="失败处理",
                    value=draft.failure_action(t.name).value,
                    options=FAILURE_OPTIONS,
                    width=180,
                    data=t.name,
                    on_select=cb["task_failure"],
                )
            )
        task_rows.append(
            ft.Row(
                row_controls,
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )

    # 通知渠道（可多选；不勾选则执行完成后不发送通知）
    notify_rows = []
    for c in channels:
        notify_rows.append(
            ft.Checkbox(
                label=f"{c.name}（{'已启用' if c.enabled else '已停用'}）",
                value=c.name in draft.notify_channels,
                data=c.name,
                on_change=cb["notify_toggle"],
            )
        )

    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    ft.TextField(
                        label="计划名（必填）",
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
                ],
                spacing=12,
            ),
            section_title("测试任务（可多选）"),
            ft.Container(
                content=ft.Column(
                    task_rows
                    or [ft.Text("暂无任务，请先在任务页创建", color=ft.Colors.GREY)],
                    spacing=4,
                    scroll=ft.ScrollMode.AUTO,
                ),
                height=180,
                border=ft.Border.all(1, ft.Colors.GREY_300),
                border_radius=8,
                padding=10,
            ),
            section_title("通知渠道（可多选）"),
            ft.Container(
                content=ft.Column(
                    notify_rows
                    or [ft.Text("暂无通知渠道，请先在通知页创建", color=ft.Colors.GREY)],
                    spacing=4,
                    scroll=ft.ScrollMode.AUTO,
                ),
                height=120,
                border=ft.Border.all(1, ft.Colors.GREY_300),
                border_radius=8,
                padding=10,
            ),
            section_title("环境变量（同名合并，计划内所有任务共享、只填一次）"),
            *param_rows,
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
def PlanView():
    plans, set_plans = ft.use_state(plan_store.get_plans())
    draft, set_draft = ft.use_state(None)
    draft_index, set_draft_index = ft.use_state(None)
    show_errors, set_show_errors = ft.use_state(False)

    tasks = task_store.get_tasks()
    channels = notify_store.get_channels()

    derived_names: set[str] = set()
    if draft is not None:
        for t in plan_service.plan_tasks(draft, tasks):
            derived_names.update(p.name for p in t.params if p.name)

    def start_create(e):
        set_draft_index(None)
        set_show_errors(False)
        set_draft(TestPlan())

    def start_edit(index):
        plan = plans[index]
        set_draft_index(index)
        set_show_errors(False)
        merged = plan_service.plan_params(plan, plan_service.plan_tasks(plan, tasks))
        set_draft(
            replace(
                plan,
                task_names=list(plan.task_names),
                notify_channels=list(plan.notify_channels),
                params=[replace(p) for p in merged],
            )
        )

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_save(e):
        if not draft.name.strip():
            set_show_errors(True)  # 必填项未填写：显示错误提示
            return
        plan = replace(draft, name=draft.name.strip())
        if draft_index is None:
            plan_store.add_plan(plan)
        else:
            plan_store.update_plan(draft_index, plan)
        set_plans(plan_store.get_plans())
        set_draft(None)
        set_draft_index(None)
        set_show_errors(False)

    def start_run(index):
        if run_store.is_running():
            show_message("已有计划正在执行，请等待完成后再发起。")
            return
        plan = plans[index]
        if not plan.task_names:
            show_message("该计划未选择测试任务。")
            return
        plan_runner.start_plan_run(plan, tasks)
        ft.context.page.navigate("/")  # 跳到测试页查看执行情况

    def on_delete_request(index):
        def confirm():
            plan_store.delete_plan(index)
            set_plans(plan_store.get_plans())

        confirm_dialog(
            f"确定删除计划“{plans[index].name}”吗？此操作不可恢复。",
            confirm,
            title="删除测试计划",
        )

    def on_field(field, e):
        set_draft(replace(draft, **{field: e.control.value or ""}))

    def on_task_toggle(e):
        names = set(draft.task_names)
        policies = dict(draft.task_failure)
        if e.control.value:
            names.add(e.control.data)
        else:
            names.discard(e.control.data)
            policies.pop(e.control.data, None)  # 取消勾选时清掉其失败处理设置
        new_draft = replace(draft, task_names=sorted(names), task_failure=policies)
        # 任务变化后按名字合并环境变量（同名只留一份，任务默认值+已填写值）
        new_draft = replace(
            new_draft,
            params=plan_service.plan_params(
                new_draft, plan_service.plan_tasks(new_draft, tasks)
            ),
        )
        set_draft(new_draft)

    def on_param_change(index, field, e):
        params = list(draft.params)
        params[index] = replace(params[index], **{field: e.control.value or ""})
        set_draft(replace(draft, params=params))

    def on_param_kind(index, e):
        params = list(draft.params)
        params[index] = replace(params[index], kind=ParamKind(e.control.value))
        set_draft(replace(draft, params=params))

    def on_task_failure(e):
        policies = dict(draft.task_failure)
        policies[e.control.data] = FailureAction(e.control.value)
        set_draft(replace(draft, task_failure=policies))

    def on_notify_toggle(e):
        names = set(draft.notify_channels)
        if e.control.value:
            names.add(e.control.data)
        else:
            names.discard(e.control.data)
        set_draft(replace(draft, notify_channels=sorted(names)))

    cb = {
        "field": on_field,
        "task_toggle": on_task_toggle,
        "notify_toggle": on_notify_toggle,
        "param_change": on_param_change,
        "param_kind": on_param_kind,
        "task_failure": on_task_failure,
        "save": on_save,
        "cancel": on_cancel,
    }

    content: list[ft.Control] = [
        ft.Row(
            [
                page_title("计划", expand=True),
                btn("新建计划", start_create, primary=True),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    ]

    if draft is not None:
        content.append(
            _plan_form(
                "新建计划" if draft_index is None else "编辑计划",
                draft,
                tasks,
                derived_names,
                channels,
                show_errors,
                cb,
            )
        )
    elif not plans:
        content.append(empty_hint("暂无测试计划，点击右上角“新建计划”。"))
    else:
        content.append(
            DataTable(
                columns=[
                    # 文本列 fill 自适应拉宽（width 为最小宽、无上限）；
                    # 窗口窄于各列最小宽之和时表格自动横向滚动
                    TableColumn("计划名", "name", width=_COL_NAME_WIDTH, fill=True, sortable=True),
                    TableColumn("描述", "desc", width=150, fill=True),
                    TableColumn("测试任务", "tasks", width=_COL_TASK_WIDTH, fill=True),
                    TableColumn("通知渠道", "notify", width=_COL_NOTIFY_WIDTH, fill=True),
                    TableColumn("环境变量", "params", width=_COL_PARAM_WIDTH, fill=True),
                    TableColumn(
                        "操作", "actions", width=_COL_ACTION_WIDTH,
                        formatter=lambda r: ft.Row(
                            [
                                btn(
                                    "执行",
                                    lambda e, i=r.data: start_run(i),
                                    color=ft.Colors.GREEN,
                                ),
                                btn("编辑", lambda e, i=r.data: start_edit(i)),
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
                        key=f"plan-{i}",
                        values={
                            "name": plan.name,
                            "desc": plan.description,
                            "tasks": ", ".join(plan.task_names) or "-",
                            "notify": ", ".join(plan.notify_channels) or "-",
                            "params": ", ".join(p.name for p in plan.params if p.name) or "-",
                        },
                        data=i,
                    )
                    for i, plan in enumerate(plans)
                ],
            )
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
