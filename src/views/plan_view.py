"""测试计划页面：新建/编辑/删除测试计划。一个计划包含多个测试任务；
所需环境变量按名字合并——同名只填一次，计划内所有任务共享该值。"""

from dataclasses import replace

import flet as ft
import flet_shadcn_ui as shad

from models import FailureAction, ParamKind, TestPlan
from services import plan_runner, plan_service, plan_store, run_store, task_store
from views.ui_kit import KIND_OPTIONS, btn, show_message

FAILURE_OPTIONS = [
    ft.dropdown.Option(key=FailureAction.STOP.value, text="停止后续测试"),
    ft.dropdown.Option(key=FailureAction.CONTINUE.value, text="继续后续测试"),
]

# 计划列表列宽（逻辑像素），可按需调整
_COL_NAME_WIDTH = 200
_COL_TASK_WIDTH = 280
_COL_PARAM_WIDTH = 240
_COL_ACTION_WIDTH = 220


def _plan_form(title, draft, tasks, derived_names, cb):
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

    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    ft.TextField(
                        label="计划名",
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
            ft.Text("测试任务（可多选）", size=16, weight=ft.FontWeight.BOLD),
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
            ft.Text(
                "环境变量（同名合并，计划内所有任务共享、只填一次）",
                size=16,
                weight=ft.FontWeight.BOLD,
            ),
            *param_rows,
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
def PlanView():
    plans, set_plans = ft.use_state(plan_store.get_plans())
    draft, set_draft = ft.use_state(None)
    draft_index, set_draft_index = ft.use_state(None)

    tasks = task_store.get_tasks()

    derived_names: set[str] = set()
    if draft is not None:
        for t in plan_service.plan_tasks(draft, tasks):
            derived_names.update(p.name for p in t.params if p.name)

    def start_create(e):
        set_draft_index(None)
        set_draft(TestPlan())

    def start_edit(index):
        plan = plans[index]
        set_draft_index(index)
        merged = plan_service.plan_params(plan, plan_service.plan_tasks(plan, tasks))
        set_draft(
            replace(
                plan,
                task_names=list(plan.task_names),
                params=[replace(p) for p in merged],
            )
        )

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_save(e):
        plan = replace(draft, name=draft.name.strip())
        if draft_index is None:
            plan_store.add_plan(plan)
        else:
            plan_store.update_plan(draft_index, plan)
        set_plans(plan_store.get_plans())
        set_draft(None)
        set_draft_index(None)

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
        def close_dialog(e):
            ft.context.page.pop_dialog()

        def confirm(e):
            ft.context.page.pop_dialog()
            plan_store.delete_plan(index)
            set_plans(plan_store.get_plans())

        ft.context.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("删除测试计划"),
                content=ft.Text(f"确定删除计划“{plans[index].name}”吗？此操作不可恢复。"),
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

    cb = {
        "field": on_field,
        "task_toggle": on_task_toggle,
        "param_change": on_param_change,
        "param_kind": on_param_kind,
        "task_failure": on_task_failure,
        "save": on_save,
        "cancel": on_cancel,
    }

    content: list[ft.Control] = [
        ft.Row(
            [
                ft.Text("计划", size=28, weight=ft.FontWeight.BOLD, expand=True),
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
                cb,
            )
        )
    elif not plans:
        content.append(ft.Text("暂无测试计划，点击右上角“新建计划”。", color=ft.Colors.GREY))
    else:
        content.append(
            shad.Table(
                columns=[
                    shad.TableColumn("计划名", width=_COL_NAME_WIDTH),
                    shad.TableColumn("描述", fill=True),
                    shad.TableColumn("测试任务", width=_COL_TASK_WIDTH),
                    shad.TableColumn("环境变量", width=_COL_PARAM_WIDTH),
                    shad.TableColumn("操作", width=_COL_ACTION_WIDTH),
                ],
                rows=[
                    shad.TableRow(
                        cells=[
                            shad.TableCell(plan.name),
                            shad.TableCell(plan.description),
                            shad.TableCell(", ".join(plan.task_names) or "-"),
                            shad.TableCell(
                                ", ".join(p.name for p in plan.params if p.name) or "-"
                            ),
                            shad.TableCell(
                                ft.Row(
                                    [
                                        btn(
                                            "执行",
                                            lambda e, i=i: start_run(i),
                                            color=ft.Colors.GREEN,
                                        ),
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
                    for i, plan in enumerate(plans)
                ],
            )
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
