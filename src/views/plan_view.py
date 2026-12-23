"""测试计划页面：新建/编辑/删除测试计划。一个计划包含多个测试任务。

同一任务可多次添加到执行顺序中，每次执行拥有独立的执行实例 id，可分别
设置参数值、失败处理与判定用例。
执行参数分两层：批量值参数（用户选择的共享参数，同名只填一次、计划内
共享，可增删——移出批量值则各次执行单独设置或使用默认值）与单次执行参数
（批量值参数默认沿用批量值、可单独覆盖；不在批量值中的参数视为已单独
设置，默认填入任务默认值）。默认值一致的参数默认加入批量值。
"""

from dataclasses import replace

import flet as ft
import flet_shadcn_ui as shad

from models import (
    CaseGate,
    CasePassRule,
    FailureAction,
    NotificationMode,
    ParamKind,
    ParamSource,
    TaskParam,
    TestPlan,
)
from services.common import python_runtime
from services.common.template_engine import TemplateError
from services.notify import notify_service, notify_store
from services.notify.notify_help import NOTIFY_TEMPLATE_HELP
from services.plans import plan_runner, plan_service, plan_store
from services.run import run_store
from services.scripts import script_store
from services.tasks import task_cases, task_store
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
    AccordionItem,
    AdaptiveDialog,
    Button,
    Checkbox,
    Input,
    Select,
    Textarea,
    btn,
    confirm_dialog,
    empty_hint,
    estimate_dialog_width,
    field_slot,
    fit_dialog_size,
    font_text,
    page_title,
    required_error,
    section_title,
    show_message,
)

FAILURE_OPTIONS = [
    shad.SelectOption(value=FailureAction.STOP.value, text="必须全部通过才继续"),
    shad.SelectOption(value=FailureAction.CONTINUE.value, text="失败不影响后续任务"),
    shad.SelectOption(value=FailureAction.CASES.value, text="指定用例满足条件才继续"),
]

CASE_RULE_OPTIONS = [
    shad.SelectOption(value=CasePassRule.ALL.value, text="所选用例全部通过"),
    shad.SelectOption(value=CasePassRule.ANY.value, text="所选用例任一通过"),
]

NOTIFY_MODE_OPTIONS = [
    shad.SelectOption(
        value=NotificationMode.PLAN_START.value,
        text="测试开始前发送通知",
    ),
    shad.SelectOption(
        value=NotificationMode.TASK_END.value,
        text="每个测试任务结束后发送通知",
    ),
    shad.SelectOption(
        value=NotificationMode.PLAN_END.value,
        text="测试计划结束后发送一次汇总通知",
    ),
]

_SOURCE_LABELS = {ParamSource.ENV: "环境变量", ParamSource.OPTION: "pytest 选项"}

# 计划列表列宽（逻辑像素）：为各列最小宽；文本列 fill 自适应拉宽、无上限，
# 窗口窄于最小宽之和时表格自动横向滚动
_COL_NAME_WIDTH = 150
_COL_TASK_WIDTH = 200
_COL_NOTIFY_WIDTH = 150
_COL_PARAM_WIDTH = 160
_COL_ACTION_WIDTH = 230

# 计划编辑页任务选择区（左右两个列表）的高度范围与默认值
_TASK_PANEL_HEIGHT = 300
_MIN_TASK_PANEL_HEIGHT = 180
_MAX_TASK_PANEL_HEIGHT = 800


def _plan_param_row(i, p: TaskParam, summary: str, cb):
    """批量值参数的填值行：名称与形式只读，值计划内共享。

    开关为两态（勾选=传递、不勾选=不传递）：移出批量值即可回到各任务
    默认值，无需"留空"态。删除按钮把参数移出批量值：各任务单独设置或
    使用默认值。``summary`` 为任务默认值摘要。
    """
    label = field_slot(
        ft.Text(
            f"{p.name}（{_SOURCE_LABELS[p.source]}）",
            width=260,
            size=14,
            weight=ft.FontWeight.W_400,
            overflow=ft.TextOverflow.ELLIPSIS,
            tooltip=p.name,
        ),
        width=260,
    )
    if p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG:
        value_control = field_slot(
            Checkbox(
                # label="批量值：勾选时传递该选项",
                value=p.value.strip().lower() == "true",
                tooltip=f"{summary}（需要任务默认值时请移出批量值）",
                on_change=lambda e, i=i: cb["param_flag"](i, e),
            )
        )
    elif p.choices:
        value_control = Select(
            label="值",
            value=p.value if p.value in p.choices else None,
            options=[shad.SelectOption(value=c, text=c) for c in p.choices],
            placeholder=f"{summary}（留空沿用默认取值）",
            expand=True,
            on_change=lambda e, i=i: cb["param_change_dropdown"](i, e),
        )
    else:
        value_control = Input(
            label="值",
            value=p.value,
            expand=True,
            placeholder=(
                f"{summary}（留空沿用默认取值；"
                "支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S）"
            ),
            on_change=lambda e, i=i: cb["param_change"](i, "value", e),
        )
    return ft.Row(
        [
            label,
            value_control,
            field_slot(
                shad.IconButton(
                    icon=shad.LucideIcons.TRASH_2,
                    variant=shad.ButtonVariant.GHOST,
                    color=ft.Colors.RED,
                    tooltip="移出批量值（各任务单独设置或使用默认值）",
                    on_click=lambda e, i=i: cb["param_remove"](i),
                ),
                alignment=ft.Alignment.CENTER,
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.END,
    )


def _param_add_row(draft, plan_task_list, cb):
    """批量值参数添加行：把尚未共享的参数加入批量值（可随时移出）。"""
    in_batch = {p.key for p in draft.params if p.name}
    templates = plan_service.task_defaults(plan_task_list)
    options = [
        shad.SelectOption(
            value=plan_service.param_id(p),
            text=(
                f"{p.name}（{_SOURCE_LABELS[p.source]}）  "
                f"{plan_service.default_summary(plan_task_list, p.key)}"
            )[:80],
        )
        for key, p in templates.items()
        if key not in in_batch
    ]
    return ft.Row(
        [
            Select(
                label="添加批量值参数",
                options=options,
                placeholder=(
                    "选择参数加入批量值（同名只填一次、计划内共享）"
                    if options
                    else "所选任务的参数均已在批量值中"
                ),
                disabled=not options,
                expand=True,
                on_change=cb["param_add"],
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _override_row(
    entry_id: str, p: TaskParam, in_batch: bool, inherited: str, note: str, current: str, cb
):
    """单次执行参数的一行。

    批量值参数：留空/选择“沿用”则使用批量值（``note`` 标注实际来源）；
    不在批量值中的参数视为已单独设置：直接填入本次执行的值，默认填入任务
    默认值（留空亦使用任务默认值）。
    """
    pid = plan_service.param_id(p)
    label = field_slot(
        ft.Text(
            f"{p.name}（{_SOURCE_LABELS[p.source]}）",
            width=260,
            size=14,
            weight=ft.FontWeight.W_400,
            overflow=ft.TextOverflow.ELLIPSIS,
            tooltip=p.name,
        ),
        width=260,
    )

    def on_change(e, t=entry_id, pid=pid):
        cb["override"](t, pid, e.control.value or "")

    flag_default = p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG
    if not in_batch:
        if flag_default:
            default_text = "勾选" if p.value.strip().lower() == "true" else "不勾选"
            control = Select(
                label="单任务值",
                value=current,
                options=[
                    shad.SelectOption(value="", text=f"任务默认值（{default_text}）"),
                    shad.SelectOption(value="true", text="勾选"),
                    shad.SelectOption(value="false", text="不勾选"),
                ],
                expand=True,
                on_change=on_change,
            )
        elif p.choices:
            control = Select(
                label="单任务值",
                value=current if current else (p.value if p.value in p.choices else ""),
                options=[
                    shad.SelectOption(value="", text=f"任务默认值（{p.value or '-'}）"),
                    *[shad.SelectOption(value=c, text=c) for c in p.choices],
                ],
                expand=True,
                on_change=on_change,
            )
        else:
            control = Input(
                label="单任务值",
                value=current or p.value,
                expand=True,
                placeholder=(
                    f"不在批量值中，直接设置该任务的参数值；留空使用任务默认值：{p.value or '-'}；"
                    "支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S"
                ),
                on_change=on_change,
            )
    elif flag_default:
        inherited_text = "勾选" if inherited.strip().lower() == "true" else "不勾选"
        control = Select(
            label="单任务覆盖",
            value=current,
            options=[
                shad.SelectOption(value="", text=f"沿用{note}（{inherited_text}）"),
                shad.SelectOption(value="true", text="勾选"),
                shad.SelectOption(value="false", text="不勾选"),
            ],
            expand=True,
            on_change=on_change,
        )
    elif p.choices:
        control = Select(
            label="单任务覆盖",
            value=current if current in p.choices else "",
            options=[
                shad.SelectOption(value="", text=f"沿用{note}（{inherited or '-'}）"),
                *[shad.SelectOption(value=c, text=c) for c in p.choices],
            ],
            expand=True,
            on_change=on_change,
        )
    else:
        control = Input(
            label="单任务覆盖",
            value=current,
            expand=True,
            placeholder=(
                f"留空沿用{note}：{inherited or '-'}；"
                "支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S"
            ),
            on_change=on_change,
        )
    return ft.Row(
        [label, control],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.END,
    )


def _override_sections(
    draft,
    tasks,
    cb,
    *,
    open_tasks: list[str] | None = None,
    on_open_change=None,
):
    """按执行实例分组的单次执行参数区域（Shadcn Accordion）。

    同一任务多次添加时每次执行单独分组，可分别设置不同参数值。
    批量值参数默认沿用批量值（可单独覆盖）；不在批量值中的参数视为已
    单独设置，默认填入任务默认值。
    """
    task_by_id = {task.id: task for task in tasks}
    batch = {p.key: p.value for p in draft.params if p.name}
    occurrences = plan_service.task_occurrence_info(draft.task_ids)
    items: list[shad.AccordionItem] = []
    for entry_id, task_id, occurrence in zip(
        draft.task_entry_ids, draft.task_ids, occurrences, strict=True
    ):
        task = task_by_id.get(task_id)
        if task is None:
            continue
        params = list(plan_service.task_defaults([task]).values())
        if not params:
            continue
        current = draft.overrides.get(entry_id, {})
        rows = []
        covered = 0
        for p in params:
            in_batch = p.key in batch
            if in_batch:
                batch_value = batch[p.key]
                inherited, note = (batch_value, "批量值") if batch_value else (p.value, "任务默认值")
                if current.get(plan_service.param_id(p), ""):
                    covered += 1
            else:
                inherited, note = p.value, "任务默认值"
                covered += 1  # 不在批量值中：视为已覆盖（默认填入任务默认值）
            rows.append(
                _override_row(
                    entry_id,
                    p,
                    in_batch,
                    inherited,
                    note,
                    current.get(plan_service.param_id(p), ""),
                    cb,
                )
            )
        label = plan_service.entry_display_name(task.name, occurrence)
        items.append(
            AccordionItem(
                value=entry_id,
                title=f"{label}（已覆盖 {covered} / {len(params)} 项）",
                content=ft.Column(rows, spacing=8),
            )
        )
    if not items:
        return [ft.Text("所选任务没有可单独覆盖的参数", color=ft.Colors.GREY)]
    item_values = {item.value for item in items}
    value = [entry_id for entry_id in (open_tasks or []) if entry_id in item_values]
    return [
        shad.Accordion(
            multiple=True,
            value=value,
            items=items,
            on_change=(
                (lambda e: on_open_change(list(e.control.value or [])))
                if on_open_change is not None
                else None
            ),
        )
    ]


def _task_selection_ui(
    draft,
    tasks,
    cb,
    *,
    height: int = _TASK_PANEL_HEIGHT,
    scripts=None,
):
    """测试任务选择：左右可拖拽分栏的可选任务卡片与有序执行卡片。"""
    task_by_id = {task.id: task for task in tasks}
    scripts_by_id = (
        {script.id: script for script in scripts}
        if scripts is not None
        else {}
    )
    script_keys_cache: dict[str, list[str]] = {}

    def _script_and_keys(task):
        if scripts is None or not task.script_id:
            return None, None
        script = scripts_by_id.get(task.script_id)
        if script is None:
            return None, None
        if script.id not in script_keys_cache:
            script_keys_cache[script.id] = task_cases.script_case_keys(script)
        return script, script_keys_cache[script.id]

    def _invalid_reason(task):
        if scripts is not None and task.script_id and task.script_id not in scripts_by_id:
            return "关联脚本不存在"
        script, script_keys = _script_and_keys(task)
        return task_cases.task_invalid_reason(
            task, script, script_keys=script_keys
        )

    available_cards: list[ft.Control] = []
    added_counts: dict[str, int] = {}
    for task_id in draft.task_ids:
        added_counts[task_id] = added_counts.get(task_id, 0) + 1
    for task in tasks:
        added_count = added_counts.get(task.id, 0)
        invalid_reason = _invalid_reason(task)
        task_info_controls: list[ft.Control] = [
            ft.Text(
                task.name,
                size=14,
                weight=ft.FontWeight.BOLD,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            ft.Text(
                task.description or "暂无描述",
                size=12,
                color=ft.Colors.GREY,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            ft.Text(
                task.script_name or "未关联脚本",
                size=11,
                color=ft.Colors.GREY,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        if invalid_reason:
            task_info_controls.append(
                ft.Text(
                    f"无有效用例（{invalid_reason}），不能加入计划",
                    size=11,
                    color=ft.Colors.RED,
                    no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    tooltip=f"无有效用例（{invalid_reason}），不能加入计划",
                )
            )
        available_controls: list[ft.Control] = [
            ft.Column(
                task_info_controls,
                spacing=2,
                expand=True,
                tight=True,
            )
        ]
        if added_count:
            available_controls.append(
                shad.Badge(
                    f"已添加 {added_count} 次",
                    variant=shad.BadgeVariant.PRIMARY,
                )
            )
        available_controls.append(
            btn(
                "添加",
                lambda e, tid=task.id: cb["task_add"](tid),
                disabled=bool(invalid_reason),
            )
        )
        available_cards.append(
            shad.Card(
                content=ft.Row(
                    available_controls,
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                bgcolor=(
                    ft.Colors.with_opacity(0.07, ft.Colors.BLUE)
                    if added_count
                    else None
                ),
                padding=10,
            )
        )
    if not available_cards:
        available_cards.append(
            ft.Container(
                content=ft.Text("暂无任务，请先在任务页创建", color=ft.Colors.GREY),
                alignment=ft.Alignment.CENTER,
                padding=20,
            )
        )

    selected_cards: list[ft.Control] = []
    total = len(draft.task_ids)
    occurrences = plan_service.task_occurrence_info(draft.task_ids)
    for position, (task_id, entry_id, occurrence) in enumerate(
        zip(draft.task_ids, draft.task_entry_ids, occurrences, strict=True)
    ):
        task = task_by_id.get(task_id)
        missing = task is None
        base_name = f"<缺失任务 {task_id}>" if missing else task.name
        name = plan_service.entry_display_name(base_name, occurrence)
        description = (
            "任务已不存在"
            if missing
            else (task.description or "暂无描述")
        )
        script_name = "" if missing else (task.script_name or "未关联脚本")
        invalid_reason = None if missing else _invalid_reason(task)

        move_controls: list[ft.Control] = []
        can_move_up = position > 0
        move_controls.append(
            shad.IconButton(
                icon=shad.LucideIcons.ARROW_UP,
                variant=shad.ButtonVariant.OUTLINE,
                icon_size=16,
                width=32,
                height=32,
                color=ft.Colors.BLUE if can_move_up else ft.Colors.GREY_400,
                disabled=not can_move_up,
                on_click=lambda e, n=entry_id: cb["task_move"](n, -1),
            )
        )
        can_move_down = position < total - 1
        move_controls.append(
            shad.IconButton(
                icon=shad.LucideIcons.ARROW_DOWN,
                variant=shad.ButtonVariant.OUTLINE,
                icon_size=16,
                width=32,
                height=32,
                color=ft.Colors.BLUE if can_move_down else ft.Colors.GREY_400,
                disabled=not can_move_down,
                on_click=lambda e, n=entry_id: cb["task_move"](n, 1),
            )
        )
        move_controls.append(
            shad.IconButton(
                icon=shad.LucideIcons.TRASH_2,
                variant=shad.ButtonVariant.OUTLINE,
                icon_size=16,
                width=32,
                height=32,
                color=ft.Colors.RED,
                tooltip="移除本次执行",
                on_click=lambda e, n=entry_id: cb["task_remove"](n),
            )
        )

        card_controls: list[ft.Control] = [
            shad.Badge(
                str(position + 1),
                variant=(
                    shad.BadgeVariant.DESTRUCTIVE
                    if missing
                    else shad.BadgeVariant.PRIMARY
                ),
            ),
            ft.Column(
                [
                    ft.Text(
                        name,
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        description,
                        size=12,
                        color=ft.Colors.RED if missing else ft.Colors.GREY,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        script_name,
                        size=11,
                        color=ft.Colors.GREY,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    *(
                        [
                            ft.Text(
                                f"无有效用例（{invalid_reason}），无法执行",
                                size=11,
                                color=ft.Colors.RED,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                tooltip=f"无有效用例（{invalid_reason}），无法执行",
                            )
                        ]
                        if invalid_reason
                        else []
                    ),
                ],
                spacing=2,
                expand=True,
                tight=True,
            ),
            ft.Row(move_controls, spacing=6, tight=True),
        ]
        gate_summary_bar = None
        if draft.needs_failure_action(entry_id):
            action = draft.failure_action(entry_id)
            card_controls.append(
                Select(
                    label="失败处理",
                    value=action.value,
                    options=FAILURE_OPTIONS,
                    width=220,
                    data=entry_id,
                    on_change=cb["task_failure"],
                )
            )
            if action == FailureAction.CASES:
                gate = draft.task_case_gate.get(entry_id) or CaseGate()
                rule_text = (
                    "所选用例任一通过"
                    if gate.rule == CasePassRule.ANY
                    else "所选用例全部通过"
                )
                script, script_keys = (
                    _script_and_keys(task) if task is not None else (None, None)
                )
                allowed_keys = (
                    task_cases.task_effective_case_keys(
                        task, script, script_keys=script_keys
                    )
                    if task is not None
                    else []
                )
                allowed_set = set(allowed_keys)
                selected_keys = [
                    k for k in gate.case_keys if k in allowed_set
                ]
                configurable = task is not None and bool(allowed_keys)
                if task is None:
                    summary = "任务已不存在，无法配置判定用例"
                    summary_color = ft.Colors.RED
                elif not allowed_keys:
                    summary = "该任务未筛选用例或无有效用例，无法配置判定用例"
                    summary_color = ft.Colors.RED
                elif selected_keys:
                    summary = f"判定条件：{rule_text} · 已选 {len(selected_keys)} 条"
                    summary_color = ft.Colors.GREY
                else:
                    summary = f"判定条件：{rule_text} · 尚未选择判定用例"
                    summary_color = ft.Colors.RED
                gate_summary_bar = ft.Row(
                    [
                        ft.Text(
                            summary,
                            size=12,
                            color=summary_color,
                            expand=True,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            tooltip="\n".join(selected_keys) if selected_keys else None,
                        ),
                        btn(
                            "配置判定用例",
                            lambda e, eid=entry_id: cb["open_case_gate"](eid),
                            disabled=not configurable,
                        ),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                )

        card_row = ft.Row(
            card_controls,
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        card = shad.Card(
            content=(
                ft.Column([card_row, gate_summary_bar], spacing=6)
                if gate_summary_bar is not None
                else card_row
            ),
            bgcolor=(
                ft.Colors.with_opacity(0.04, ft.Colors.RED)
                if missing
                else ft.Colors.with_opacity(0.025, ft.Colors.BLUE)
            ),
            padding=10,
        )
        selected_cards.append(
            ft.Draggable(
                content=ft.DragTarget(
                    content=card,
                    group="plan-task-order",
                    on_accept=lambda e, target=entry_id: cb["task_drop"](
                        str(getattr(e.src, "data", "") or ""),
                        target,
                    ),
                ),
                group="plan-task-order",
                data=entry_id,
                content_when_dragging=ft.Container(
                    height=58,
                    border=ft.Border.all(
                        1,
                        ft.Colors.with_opacity(0.5, ft.Colors.BLUE),
                    ),
                    border_radius=10,
                    bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
                ),
            )
        )

    if not selected_cards:
        selected_cards.append(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "从左侧添加任务后，可拖拽或使用箭头调整执行顺序",
                            color=ft.Colors.GREY,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                    spacing=6,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                alignment=ft.Alignment.CENTER,
                expand=True,
                padding=20,
            )
        )

    # 内容不足一屏时不启用内层滚动，避免内层滚动区吞掉页面鼠标滚轮；
    # 只有内容确实超过面板高度时才开启内部滚动。
    available_overflow = (
        len(available_cards) * 100
        + max(0, len(available_cards) - 1) * 8
        + 50
        > height
    )
    selected_estimate = max(0, total - 1) * 8 + 50
    for entry_id in draft.task_entry_ids[: len(draft.task_ids)]:
        selected_estimate += 85
        if draft.needs_failure_action(entry_id):
            selected_estimate += 65
            if draft.failure_action(entry_id) == FailureAction.CASES:
                selected_estimate += 45
    selected_overflow = bool(total) and selected_estimate > height

    available_panel = shad.Card(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("可选任务", size=14, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            f"{len(tasks)} 项",
                            size=12,
                            color=ft.Colors.GREY,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Column(
                    available_cards,
                    spacing=8,
                    scroll=(
                        ft.ScrollMode.AUTO if available_overflow else None
                    ),
                    expand=True,
                ),
            ],
            spacing=8,
            expand=True,
        ),
        height=height,
        padding=10,
    )

    selected_panel = shad.Card(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("执行顺序", size=14, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            f"{total} 项  ·  拖拽或上下箭头",
                            size=12,
                            color=ft.Colors.GREY,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Column(
                    selected_cards,
                    spacing=8,
                    scroll=(
                        ft.ScrollMode.AUTO if selected_overflow else None
                    ),
                    expand=True,
                ),
            ],
            spacing=8,
            expand=True,
        ),
        height=height,
        padding=10,
    )

    return shad.ResizablePanelGroup(
        panels=[
            shad.ResizablePanel(
                default_size=0.5,
                min_size=0.2,
                max_size=0.8,
                content=available_panel,
            ),
            shad.ResizablePanel(
                default_size=0.5,
                min_size=0.2,
                max_size=0.8,
                content=selected_panel,
            ),
        ],
        height=height,
        divider_color=ft.Colors.GREY_300,
        expand=True,
    )


def notification_templates_visible(draft, channels) -> bool:
    """计划已勾选至少一个已启用的通知渠道时显示模板配置。"""
    if not channels or not draft.notify_channel_ids:
        return False
    selected = set(draft.notify_channel_ids)
    return any(
        channel.enabled and channel.id in selected for channel in channels
    )


def _plan_form(
    title,
    draft,
    tasks,
    channels,
    show_errors,
    cb,
    *,
    override_open: list[str] | None = None,
    on_override_open_change=None,
    mode_menu_open: bool = False,
    on_mode_menu_open_change=None,
    task_panel_height: int = _TASK_PANEL_HEIGHT,
    scripts=None,
):
    """新建/编辑测试计划的表单。"""
    plan_task_list = plan_service.plan_tasks(draft, tasks)
    param_rows = [
        _plan_param_row(
            i,
            p,
            plan_service.default_summary(plan_task_list, p.key),
            cb,
        )
        for i, p in enumerate(draft.params)
    ]

    # 通知渠道（可多选；仅已启用渠道可选，停用渠道的配置会同步移除）
    notify_rows = []
    for c in channels:
        enabled = c.enabled
        notify_rows.append(
            Checkbox(
                label=f"{c.name}（{'已启用' if enabled else '已停用，不可选'}）",
                value=enabled and c.id in draft.notify_channel_ids,
                data=c.id,
                disabled=not enabled,
                on_change=cb["notify_toggle"],
            )
        )

    notification_controls: list[ft.Control] = []
    if notification_templates_visible(draft, channels):
        mode_labels = {
            NotificationMode.PLAN_START: "测试开始前",
            NotificationMode.TASK_END: "任务结束后",
            NotificationMode.PLAN_END: "计划结束后",
        }
        selected_modes = [
            mode_labels[mode]
            for mode in (
                NotificationMode.PLAN_START,
                NotificationMode.TASK_END,
                NotificationMode.PLAN_END,
            )
            if mode in draft.notify_modes
        ]
        mode_summary = "、".join(selected_modes) if selected_modes else "未选择通知模式"

        def toggle_mode_menu(_=None):
            if on_mode_menu_open_change is not None:
                on_mode_menu_open_change(not mode_menu_open)

        def dismiss_mode_menu(_=None):
            if on_mode_menu_open_change is not None:
                on_mode_menu_open_change(False)

        mode_trigger = Button(
            content=ft.Row(
                [
                    ft.Icon(shad.LucideIcons.BELL, size=18),
                    ft.Column(
                        [
                            font_text(
                                "通知模式",
                                size=12,
                                color=ft.Colors.GREY,
                            ),
                            font_text(
                                mode_summary,
                                size=13,
                                weight=ft.FontWeight.W_400,
                            ),
                        ],
                        spacing=1,
                        tight=True,
                    ),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            variant=shad.ButtonVariant.OUTLINE,
            width=360,
            on_click=toggle_mode_menu,
        )
        mode_popover = shad.Popover(
            content=mode_trigger,
            popover=shad.Card(
                content=ft.Column(
                    [
                        Checkbox(
                            label=option.text,
                            value=NotificationMode(option.value) in draft.notify_modes,
                            data=option.value,
                            on_change=cb["notify_mode_toggle"],
                        )
                        for option in NOTIFY_MODE_OPTIONS
                    ],
                    spacing=4,
                    tight=True,
                ),
                padding=8,
            ),
            open=mode_menu_open,
            close_on_tap_outside=True,
            on_dismiss=dismiss_mode_menu,
        )

        notification_controls = [
            ft.Row(
                [
                    mode_popover,
                    btn(
                        "通知模板配置",
                        cb["open_notification_templates"],
                        primary=False,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        ]

    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    Input(
                        label="计划名（必填）",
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
                ],
                spacing=12,
            ),
            section_title(
                f"测试任务（同一任务可多次添加，共 {len(draft.task_ids)} 项执行）"
            ),
            _task_selection_ui(
                draft, tasks, cb, height=task_panel_height, scripts=scripts
            ),
            ft.Row(
                [
                    ft.GestureDetector(
                        content=ft.Container(
                            content=ft.Container(
                                width=48,
                                height=4,
                                border_radius=2,
                                bgcolor=ft.Colors.GREY_400,
                            ),
                            alignment=ft.Alignment.CENTER,
                            height=12,
                            tooltip="上下拖动调整区域高度",
                        ),
                        mouse_cursor=ft.MouseCursor.RESIZE_UP_DOWN,
                        on_vertical_drag_update=lambda e: cb["task_panel_resize"](e),
                    )
                ],
                alignment=ft.MainAxisAlignment.CENTER,
                height=12,
            ),
            section_title("通知渠道（可多选）"),
            shad.Card(
                content=ft.Column(
                    notify_rows
                    or [ft.Text("暂无通知渠道，请先在通知页创建", color=ft.Colors.GREY)],
                    spacing=4,
                    tight=True,
                ),
                padding=10,
            ),
            *(
                [
                    ft.Row(
                        [
                            section_title("通知模式与模板"),
                            shad.Tooltip(
                                message="查看模板变量与用法",
                                content=shad.IconButton(
                                    icon=shad.LucideIcons.CIRCLE_HELP,
                                    variant=shad.ButtonVariant.GHOST,
                                    icon_size=18,
                                    on_click=cb["notify_template_help"],
                                ),
                            ),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Column(
                        notification_controls,
                        spacing=10,
                    ),
                ]
                if notification_templates_visible(draft, channels)
                else []
            ),
            section_title(
                "批量值参数（同名只填一次、计划内共享）：移出批量值的参数由各任务"
                "单独设置或使用默认值；默认值一致的参数默认共享，不一致的默认单独设置"
            ),
            *param_rows,
            _param_add_row(draft, plan_task_list, cb),
            section_title(
                "单次执行参数（同一任务多次执行时每次可单独设置不同值；"
                "批量值参数留空沿用批量值；不在批量值中的参数视为已单独设置，"
                "默认填入任务默认值）"
            ),
            *_override_sections(
                draft,
                tasks,
                cb,
                open_tasks=override_open,
                on_open_change=on_override_open_change,
            ),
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


def _open_case_gate_dialog(
    page, task, task_id, gate, on_save, *, available_keys=None
):
    """打开指定用例判定配置对话框。

    对话框内容区按内容（判定用例条数与最长用例名）计算期望尺寸，
    并限制在当前窗口可用范围内；窗口缩放时实时更新尺寸。
    """
    if available_keys is None:
        available_keys = list(task.case_keys) if task is not None else []
    else:
        available_keys = list(available_keys)
    available_set = set(available_keys)
    dialog_rule = gate.rule
    dialog_keys = {k for k in gate.case_keys if k in available_set}

    header_text = (
        f"任务「{task.name if task is not None else task_id}」结束后，"
        "满足以下条件才继续执行后续任务。"
    )
    hint_text = "判定用例（仅可选该任务已勾选的用例）"
    desired_width = estimate_dialog_width(
        [hint_text, *available_keys],
        min_width=400,
        max_width=720,
    )
    case_row_height = 48
    fixed_content_height = 220 if available_keys else 180
    case_list_height = (
        case_row_height * len(available_keys) + 12 if available_keys else 0
    )
    error_active = False
    dialog: AdaptiveDialog | None = None

    error_text = ft.Text("", size=12, color=ft.Colors.RED, visible=False)
    count_text = ft.Text(
        f"已选 {len(dialog_keys)} / {len(available_keys)} 条",
        size=12,
        color=ft.Colors.GREY,
    )
    checks: list[shad.Checkbox] = []

    def on_dialog_rule_change(event):
        nonlocal dialog_rule
        dialog_rule = CasePassRule(event.control.value)

    def apply_size():
        if dialog is not None:
            dialog.refit()

    def refresh_feedback(clear_error=True):
        nonlocal error_active
        count_text.value = f"已选 {len(dialog_keys)} / {len(available_keys)} 条"
        if clear_error and error_active:
            error_active = False
            error_text.visible = False
            apply_size()

    def on_dialog_case_toggle(event):
        key = str(event.control.data)
        if event.control.value:
            dialog_keys.add(key)
        else:
            dialog_keys.discard(key)
        refresh_feedback()
        page.update()

    def select_all(_=None):
        dialog_keys.update(available_keys)
        for check in checks:
            check.value = True
        refresh_feedback()
        page.update()

    def clear_all(_=None):
        dialog_keys.clear()
        for check in checks:
            check.value = False
        refresh_feedback()
        page.update()

    controls: list[ft.Control] = [
        ft.Text(header_text, size=12, color=ft.Colors.GREY),
        Select(
            label="判定方式",
            value=dialog_rule.value,
            options=CASE_RULE_OPTIONS,
            width=320,
            on_change=on_dialog_rule_change,
        ),
        ft.Text(hint_text, size=12, color=ft.Colors.GREY),
    ]
    if available_keys:
        checks = [
            Checkbox(
                label=key,
                value=key in dialog_keys,
                data=key,
                tooltip=key,
                on_change=on_dialog_case_toggle,
            )
            for key in available_keys
        ]
        controls.append(
            ft.Row(
                [
                    btn("全选", select_all),
                    btn("清空", clear_all),
                    count_text,
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        controls.append(
            shad.Card(
                content=ft.Column(checks, spacing=0),
                padding=6,
            )
        )
    else:
        controls.append(
            ft.Text(
                "该任务未筛选用例，无法指定判定用例（请先在任务页勾选用例）",
                size=12,
                color=ft.Colors.RED,
            )
        )
    controls.append(error_text)

    body = ft.Column(
        controls,
        scroll=ft.ScrollMode.AUTO,
        spacing=10,
        tight=True,
    )

    def measure(window_width, window_height):
        desired_height = (
            fixed_content_height
            + case_list_height
            + (28 if error_active else 0)
        )
        return fit_dialog_size(
            desired_width=desired_width,
            desired_height=desired_height,
            window_width=window_width,
            window_height=window_height,
        )

    def close(_=None):
        if dialog is not None:
            dialog.release()
        page.pop_dialog()

    def dismiss(_=None):
        if dialog is not None:
            dialog.release()

    def save_dialog(_=None):
        nonlocal error_active
        if available_keys and not dialog_keys:
            error_active = True
            error_text.value = "请至少选择一条判定用例。"
            error_text.visible = True
            if dialog is not None:
                dialog.refit()
            page.update()
            return
        keys = [k for k in available_keys if k in dialog_keys]
        on_save(CaseGate(case_keys=keys, rule=dialog_rule))
        close()

    dialog = AdaptiveDialog(
        modal=True,
        title=ft.Text(
            "指定用例判定配置",
            size=18,
            weight=ft.FontWeight.BOLD,
        ),
        content=body,
        actions=[
            btn(
                "保存",
                save_dialog,
                primary=True,
                disabled=not available_keys,
            ),
            btn("取消", close),
        ],
        on_dismiss=dismiss,
    )
    dialog.fit_content(page, measure, size_key="plan.case_gate")
    page.show_dialog(dialog)


@ft.component
def PlanView():
    plans, set_plans = ft.use_state(plan_store.get_plans())
    draft, set_draft = ft.use_state(None)
    draft_index, set_draft_index = ft.use_state(None)
    show_errors, set_show_errors = ft.use_state(False)
    override_open, set_override_open = ft.use_state([])
    mode_menu_open, set_mode_menu_open = ft.use_state(False)
    task_panel_height, set_task_panel_height = ft.use_state(_TASK_PANEL_HEIGHT)

    tasks = task_store.get_tasks()
    tasks_by_id = {t.id: t for t in tasks}
    scripts = script_store.get_scripts()
    scripts_by_id = {s.id: s for s in scripts}
    script_keys_cache: dict[str, list[str]] = {}

    def _script_keys(script):
        if script is None:
            return None
        if script.id not in script_keys_cache:
            script_keys_cache[script.id] = task_cases.script_case_keys(script)
        return script_keys_cache[script.id]

    def _task_invalid_reason(task):
        if task.script_id and task.script_id not in scripts_by_id:
            return "关联脚本不存在"
        script = scripts_by_id.get(task.script_id) if task.script_id else None
        return task_cases.task_invalid_reason(
            task, script, script_keys=_script_keys(script)
        )

    channels = notify_store.get_channels()
    enabled_channel_ids = {c.id for c in channels if c.enabled}
    task_names_by_id = {t.id: t.name for t in tasks}
    channel_names_by_id = {
        c.id: c.name if c.enabled else f"{c.name}（已停用）"
        for c in channels
    }

    def start_create(e):
        set_draft_index(None)
        set_show_errors(False)
        set_override_open([])
        set_mode_menu_open(False)
        set_draft(TestPlan())

    def start_edit(index):
        plan = plans[index]
        set_draft_index(index)
        set_show_errors(False)
        set_override_open([])
        set_mode_menu_open(False)
        plan = replace(
            plan,
            task_failure=plan.normalized_task_failure(),
            task_case_gate=plan.normalized_task_case_gate(),
        )
        merged = plan_service.batch_params(plan, plan_service.plan_tasks(plan, tasks))
        set_draft(
            replace(
                plan,
                task_ids=list(plan.task_ids),
                task_entry_ids=list(plan.task_entry_ids),
                notify_channel_ids=[
                    cid
                    for cid in plan.notify_channel_ids
                    if cid in enabled_channel_ids
                ],
                params=[replace(p) for p in merged],
                overrides={t: dict(v) for t, v in plan.overrides.items()},
            )
        )

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_save(e):
        if not draft.name.strip():
            set_show_errors(True)  # 必填项未填写：显示错误提示
            return
        invalid_issues = task_cases.plan_task_invalid_issues(draft, tasks, scripts)
        if invalid_issues:
            show_message(
                "计划包含无效任务：\n" + "\n".join(invalid_issues),
                title="保存失败",
            )
            return
        if notification_templates_visible(draft, channels):
            if (
                draft.has_notify_mode(NotificationMode.PLAN_END)
                and not draft.plan_template.strip()
            ):
                show_message("汇总通知模板不能为空", title="保存失败")
                return
            if (
                draft.has_notify_mode(NotificationMode.TASK_END)
                and not draft.task_template.strip()
            ):
                show_message("逐任务通知模板不能为空", title="保存失败")
                return
            if (
                draft.has_notify_mode(NotificationMode.PLAN_START)
                and not draft.start_template.strip()
            ):
                show_message("测试开始通知模板不能为空", title="保存失败")
                return
            try:
                if draft.has_notify_mode(NotificationMode.PLAN_START):
                    notify_service.render_template(
                        draft.start_template,
                        notify_service.sample_start_context(),
                    )
                if draft.has_notify_mode(NotificationMode.PLAN_END):
                    notify_service.render_template(
                        draft.plan_template,
                        notify_service.sample_context(),
                    )
                if draft.has_notify_mode(NotificationMode.TASK_END):
                    notify_service.render_template(
                        draft.task_template,
                        notify_service.sample_task_context(),
                    )
            except TemplateError as ex:
                show_message(f"通知模板有误，请修正后再保存：\n{ex}", title="模板错误")
                return
        cleaned_gates: dict[str, CaseGate] = {}
        occurrences = plan_service.task_occurrence_info(draft.task_ids)
        for entry_id, task_id, occurrence in zip(
            draft.task_entry_ids[:-1],
            draft.task_ids[:-1],
            occurrences[:-1],
            strict=True,
        ):
            if draft.task_failure.get(entry_id) != FailureAction.CASES:
                continue
            gate = draft.task_case_gate.get(entry_id) or CaseGate()
            task = tasks_by_id.get(task_id)
            if task is not None:
                script = scripts_by_id.get(task.script_id) if task.script_id else None
                allowed = set(
                    task_cases.task_effective_case_keys(
                        task, script, script_keys=_script_keys(script)
                    )
                )
                gate = replace(
                    gate,
                    case_keys=[k for k in gate.case_keys if k in allowed],
                )
                if not gate.case_keys:
                    label = plan_service.entry_display_name(task.name, occurrence)
                    show_message(
                        f"任务「{label}」的失败处理为“按指定用例判定”，"
                        "请至少选择一条判定用例。",
                        title="保存失败",
                    )
                    return
            cleaned_gates[entry_id] = gate
        selected_entries = set(draft.task_entry_ids)
        plan = replace(
            draft,
            name=draft.name.strip(),
            notify_channel_ids=[
                cid for cid in draft.notify_channel_ids if cid in enabled_channel_ids
            ],
            task_case_gate=cleaned_gates,
            overrides={
                entry_id: {k: v for k, v in vals.items() if v != ""}
                for entry_id, vals in draft.overrides.items()
                if entry_id in selected_entries
            },
        )
        plan.task_failure = plan.normalized_task_failure()
        plan.task_case_gate = plan.normalized_task_case_gate()
        if draft_index is None:
            plan_store.add_plan(plan)
        else:
            plan_store.update_plan(draft_index, plan)
        set_plans(plan_store.get_plans())
        set_draft(None)
        set_draft_index(None)
        set_show_errors(False)

    def launch_run(plan):
        try:
            plan_runner.start_plan_run(plan, tasks, scripts)
        except RuntimeError as ex:  # 服务层互斥兜底（界面已先检查）
            show_message(str(ex))
            return
        ft.context.page.navigate("/")  # 跳到测试页查看执行情况

    def start_run(index):
        if run_store.is_running():
            show_message("已有计划正在执行，请等待完成后再发起。")
            return
        plan = plans[index]
        if not plan.task_ids:
            show_message("该计划未选择测试任务。")
            return
        invalid_issues = task_cases.plan_run_invalid_issues(plan, tasks, scripts)
        if invalid_issues:
            show_message(
                "计划包含无效任务，无法执行：\n" + "\n".join(invalid_issues),
                title="无法执行",
            )
            return
        known_ids = {t.id for t in tasks}
        missing = list(
            dict.fromkeys(tid for tid in plan.task_ids if tid not in known_ids)
        )
        if missing:
            # 缺失任务不再静默跳过：执行时标记为失败，这里先让用户知情
            confirm_dialog(
                "计划引用的任务已不存在（可能已被删除）：\n"
                + "、".join(missing)
                + "\n执行时它们将标记为失败。仍要执行吗？",
                lambda: launch_run(plan),
                title="存在缺失任务",
                confirm_label="仍然执行",
            )
            return
        launch_run(plan)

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

    def on_task_panel_resize(e):
        delta = getattr(getattr(e, "local_delta", None), "y", 0) or 0
        if not delta:
            return
        set_task_panel_height(
            lambda current: max(
                _MIN_TASK_PANEL_HEIGHT,
                min(_MAX_TASK_PANEL_HEIGHT, current + delta),
            )
        )

    def apply_plan_tasks(plan, previous_tasks=None):
        """规范失败处理/判定用例/单次执行覆盖，并随任务集合刷新批量值参数。"""
        selected_entries = set(plan.task_entry_ids)
        plan = replace(
            plan,
            task_failure=plan.normalized_task_failure(),
            task_case_gate=plan.normalized_task_case_gate(),
            overrides={
                entry_id: values
                for entry_id, values in plan.overrides.items()
                if entry_id in selected_entries
            },
        )
        plan = replace(
            plan,
            params=plan_service.batch_params(
                plan,
                plan_service.plan_tasks(plan, tasks),
                previous_tasks,
            ),
        )
        set_draft(plan)

    def on_task_add(task_id):
        task = tasks_by_id.get(task_id)
        if task is None:
            return
        reason = _task_invalid_reason(task)
        if reason:
            show_message(
                f"任务「{task.name}」无有效用例，不能加入测试计划：{reason}",
                title="无法添加",
            )
            return
        previous_tasks = plan_service.plan_tasks(draft, tasks)
        new_plan, _ = plan_service.add_task_entry(draft, task_id)
        apply_plan_tasks(new_plan, previous_tasks)

    def on_task_remove(entry_id):
        previous_tasks = plan_service.plan_tasks(draft, tasks)
        new_plan = plan_service.remove_task_entry(draft, entry_id)
        apply_plan_tasks(new_plan, previous_tasks)

    def on_task_move(entry_id, offset):
        entry_ids = plan_service.move_task_by_offset(
            draft.task_entry_ids,
            entry_id,
            offset,
        )
        apply_plan_tasks(plan_service.reorder_task_entries(draft, entry_ids))

    def on_task_drop(source, target):
        entry_ids = plan_service.move_task_to_target(
            draft.task_entry_ids,
            source,
            target,
        )
        apply_plan_tasks(plan_service.reorder_task_entries(draft, entry_ids))

    def on_override(entry_id, pid, value):
        overrides = {t: dict(v) for t, v in draft.overrides.items()}
        current = overrides.setdefault(entry_id, {})
        if value == "":
            current.pop(pid, None)  # 留空即沿用批量值
        else:
            current[pid] = value
        set_draft(replace(draft, overrides=overrides))

    def on_param_add(e):
        pid = e.control.value
        if not pid:
            return
        plan_task_list = plan_service.plan_tasks(draft, tasks)
        templates = {
            plan_service.param_id(p): p
            for p in plan_service.task_defaults(plan_task_list).values()
        }
        template = templates.get(pid)
        if template is None:
            return
        set_draft(plan_service.add_batch_param(draft, template.key, plan_task_list))

    def on_param_remove(index):
        key = draft.params[index].key
        set_draft(plan_service.remove_batch_param(draft, key))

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
        # 两态：勾选 = 传递该选项，不勾选 = 不传递（需要默认值时移出批量值）
        params[index] = replace(
            params[index], value="true" if e.control.value else "false"
        )
        set_draft(replace(draft, params=params))

    def on_task_failure(e):
        entry_id = e.control.data
        action = FailureAction(e.control.value)
        policies = dict(draft.task_failure)
        policies[entry_id] = action
        gates = dict(draft.task_case_gate)
        if action == FailureAction.CASES:
            gates.setdefault(entry_id, CaseGate())
        new_draft = replace(draft, task_failure=policies, task_case_gate=gates)
        new_draft.task_failure = new_draft.normalized_task_failure()
        new_draft.task_case_gate = new_draft.normalized_task_case_gate()
        set_draft(new_draft)

    def open_case_gate(entry_id):
        task_id = draft.task_id_for_entry(entry_id)
        if task_id is None:
            return

        def on_save(gate: CaseGate):
            gates = dict(draft.task_case_gate)
            gates[entry_id] = gate
            new_draft = replace(draft, task_case_gate=gates)
            new_draft.task_case_gate = new_draft.normalized_task_case_gate()
            set_draft(new_draft)

        task = tasks_by_id.get(task_id)
        script = (
            scripts_by_id.get(task.script_id)
            if task is not None and task.script_id
            else None
        )
        available_keys = (
            task_cases.task_effective_case_keys(
                task, script, script_keys=_script_keys(script)
            )
            if task is not None
            else []
        )
        _open_case_gate_dialog(
            ft.context.page,
            task,
            entry_id,
            draft.task_case_gate.get(entry_id) or CaseGate(),
            on_save,
            available_keys=available_keys,
        )

    def on_notify_toggle(e):
        ids = set(draft.notify_channel_ids)
        if e.control.value:
            if e.control.data not in enabled_channel_ids:
                return
            ids.add(e.control.data)
        else:
            ids.discard(e.control.data)
        set_draft(replace(draft, notify_channel_ids=sorted(ids)))

    def on_notify_mode_toggle(e):
        mode = NotificationMode(e.control.data)
        modes = list(draft.notify_modes)
        if mode in modes:
            modes.remove(mode)
        else:
            modes.append(mode)
        order = (
            NotificationMode.PLAN_START,
            NotificationMode.TASK_END,
            NotificationMode.PLAN_END,
        )
        set_draft(
            replace(
                draft,
                notify_modes=[item for item in order if item in modes],
            )
        )
        set_mode_menu_open(False)

    def open_notification_templates(e):
        dialog_modes = set(draft.notify_modes)
        dialog_start_template = draft.start_template
        dialog_task_template = draft.task_template
        dialog_plan_template = draft.plan_template

        def close(_=None):
            ft.context.page.pop_dialog()

        def show_dialog():
            controls: list[ft.Control] = [
                ft.Text(
                    "勾选需要的通知时机；未勾选的模板不会发送。",
                    size=12,
                    color=ft.Colors.GREY,
                ),
                Checkbox(
                    label="测试开始前发送通知",
                    value=NotificationMode.PLAN_START in dialog_modes,
                    data=NotificationMode.PLAN_START.value,
                    on_change=on_dialog_mode_toggle,
                ),
                Checkbox(
                    label="每个测试任务结束后发送通知",
                    value=NotificationMode.TASK_END in dialog_modes,
                    data=NotificationMode.TASK_END.value,
                    on_change=on_dialog_mode_toggle,
                ),
                Checkbox(
                    label="测试计划结束后发送汇总通知",
                    value=NotificationMode.PLAN_END in dialog_modes,
                    data=NotificationMode.PLAN_END.value,
                    on_change=on_dialog_mode_toggle,
                ),
            ]

            if NotificationMode.PLAN_START in dialog_modes:
                controls.append(
                    shad.Card(
                        title="测试开始通知模板",
                        content=Textarea(
                            value=dialog_start_template,
                            min_height=160,
                            max_height=260,
                            resizable=False,
                            on_change=lambda event: set_dialog_start_template(
                                event.control.value or ""
                            ),
                        ),
                        padding=12,
                    )
                )
            if NotificationMode.TASK_END in dialog_modes:
                controls.append(
                    shad.Card(
                        title="逐任务通知模板",
                        content=Textarea(
                            value=dialog_task_template,
                            min_height=160,
                            max_height=260,
                            resizable=False,
                            on_change=lambda event: set_dialog_task_template(
                                event.control.value or ""
                            ),
                        ),
                        padding=12,
                    )
                )
            if NotificationMode.PLAN_END in dialog_modes:
                controls.append(
                    shad.Card(
                        title="计划汇总通知模板",
                        content=Textarea(
                            value=dialog_plan_template,
                            min_height=160,
                            max_height=260,
                            resizable=False,
                            on_change=lambda event: set_dialog_plan_template(
                                event.control.value or ""
                            ),
                        ),
                        padding=12,
                    )
                )

            ft.context.page.show_dialog(
                shad.Dialog(
                    modal=True,
                    title=ft.Row(
                        [
                            ft.Text("通知模板配置", size=18, weight=ft.FontWeight.BOLD),
                            shad.Tooltip(
                                message="查看模板变量与用法",
                                content=shad.IconButton(
                                    icon=shad.LucideIcons.CIRCLE_HELP,
                                    variant=shad.ButtonVariant.GHOST,
                                    icon_size=18,
                                    on_click=lambda event: show_template_help(),
                                ),
                            ),
                        ],
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    content=ft.Column(
                        controls,
                        width=760,
                        scroll=ft.ScrollMode.AUTO,
                        spacing=10,
                        tight=True,
                    ),
                    actions=[
                        btn("保存", save_dialog, primary=True),
                        btn("取消", close),
                    ],
                )
            )

        def set_dialog_start_template(value):
            nonlocal dialog_start_template
            dialog_start_template = value

        def set_dialog_task_template(value):
            nonlocal dialog_task_template
            dialog_task_template = value

        def set_dialog_plan_template(value):
            nonlocal dialog_plan_template
            dialog_plan_template = value

        def on_dialog_mode_toggle(event):
            mode = NotificationMode(event.control.data)
            if event.control.value:
                dialog_modes.add(mode)
            else:
                dialog_modes.discard(mode)
            ft.context.page.pop_dialog()
            show_dialog()

        def show_template_help(_=None):
            ft.context.page.show_dialog(
                shad.Dialog(
                    modal=True,
                    title=ft.Text("通知模板变量与用法"),
                    content=ft.Column(
                        [
                            ft.Text(
                                NOTIFY_TEMPLATE_HELP,
                                selectable=True,
                                size=12,
                            )
                        ],
                        width=620,
                        scroll=ft.ScrollMode.AUTO,
                        tight=True,
                    ),
                    actions=[btn("关闭", close, primary=True)],
                )
            )

        def save_dialog(_=None):
            order = (
                NotificationMode.PLAN_START,
                NotificationMode.TASK_END,
                NotificationMode.PLAN_END,
            )
            modes = [mode for mode in order if mode in dialog_modes]
            set_draft(
                replace(
                    draft,
                    notify_modes=modes,
                    start_template=dialog_start_template,
                    task_template=dialog_task_template,
                    plan_template=dialog_plan_template,
                )
            )
            close()

        show_dialog()

    def on_notify_template_help(e):
        def close(_=None):
            ft.context.page.pop_dialog()

        ft.context.page.show_dialog(
            shad.Dialog(
                modal=True,
                title=ft.Text("通知模板变量与用法"),
                content=ft.Column(
                    [
                        ft.Text(
                            NOTIFY_TEMPLATE_HELP,
                            selectable=True,
                            size=12,
                        )
                    ],
                    width=620,
                    scroll=ft.ScrollMode.AUTO,
                    tight=True,
                ),
                actions=[btn("关闭", close, primary=True)],
            )
        )

    def open_python_settings(e):
        try:
            effective = python_runtime.pytest_python()
        except RuntimeError as ex:
            effective = f"未解析（{ex}）"
        path_field = Input(
            label="Python 解释器路径（python.exe，需已安装 pytest）",
            value=python_runtime.get_configured(),
            placeholder="留空则自动使用当前解释器或 PATH 中的 python",
            width=520,
        )

        def close(_=None):
            ft.context.page.pop_dialog()

        def save(_):
            try:
                python_runtime.set_configured(path_field.value or "")
            except ValueError as ex:
                show_message(str(ex), title="保存失败")
                return
            close()

        ft.context.page.show_dialog(
            shad.Dialog(
                modal=True,
                title=ft.Text("Python 环境"),
                content=ft.Column(
                    [path_field, ft.Text(f"当前生效：{effective}", size=12, color=ft.Colors.GREY)],
                    tight=True,
                    width=520,
                ),
                actions=[btn("保存", save, primary=True), btn("取消", close)],
            )
        )

    cb = {
        "field": on_field,
        "task_add": on_task_add,
        "task_remove": on_task_remove,
        "task_move": on_task_move,
        "task_drop": on_task_drop,
        "notify_toggle": on_notify_toggle,
        "notify_mode_toggle": on_notify_mode_toggle,
        "open_notification_templates": open_notification_templates,
        "notify_template_help": on_notify_template_help,
        "param_change": on_param_change,
        "param_change_dropdown": on_param_change_dropdown,
        "param_flag": on_param_flag,
        "param_add": on_param_add,
        "param_remove": on_param_remove,
        "override": on_override,
        "task_failure": on_task_failure,
        "open_case_gate": open_case_gate,
        "task_panel_resize": on_task_panel_resize,
        "save": on_save,
        "cancel": on_cancel,
    }

    content: list[ft.Control] = [
        ft.Row(
            [
                page_title("计划", expand=True),
                btn("Python 环境", open_python_settings),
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
                channels,
                show_errors,
                cb,
                override_open=override_open,
                on_override_open_change=set_override_open,
                mode_menu_open=mode_menu_open,
                on_mode_menu_open_change=set_mode_menu_open,
                task_panel_height=task_panel_height,
                scripts=scripts,
            )
        )
    elif not plans:
        content.append(empty_hint("暂无测试计划，点击右下角“新建计划”。"))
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
                            "tasks": ", ".join(
                                task_names_by_id.get(tid, f"<缺失任务 {tid}>")
                                for tid in plan.task_ids
                            ) or "-",
                            "notify": ", ".join(
                                channel_names_by_id.get(cid, f"<缺失渠道 {cid}>")
                                for cid in plan.notify_channel_ids
                            ) or "-",
                            "params": ", ".join(p.name for p in plan.params if p.name) or "-",
                        },
                        data=i,
                    )
                    for i, plan in enumerate(plans)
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
            # 右下角悬浮按钮：新建计划
            ft.Container(
                content=Button(
                    "新建计划",
                    leading=shad.LucideIcons.PLUS,
                    on_click=start_create,
                ),
                right=20,
                bottom=20,
            ),
        ],
    )
