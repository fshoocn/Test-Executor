"""测试计划页面：新建/编辑/删除测试计划。一个计划包含多个测试任务；
计划汇总所有任务的执行参数（环境变量与 pytest 选项），同名只填一次，
计划中填写的值覆盖任务中的默认值。"""

from dataclasses import replace

import flet as ft

from models import (
    FailureAction,
    NotificationMode,
    ParamKind,
    ParamSource,
    TaskParam,
    TestPlan,
)
from services import (
    notify_service,
    notify_store,
    plan_runner,
    plan_service,
    plan_store,
    python_runtime,
    run_store,
    task_store,
)
from services.template_engine import TemplateError
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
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

NOTIFY_MODE_OPTIONS = [
    ft.dropdown.Option(
        key=NotificationMode.PLAN_START.value,
        text="测试开始前发送通知",
    ),
    ft.dropdown.Option(
        key=NotificationMode.TASK_END.value,
        text="每个测试任务结束后发送通知",
    ),
    ft.dropdown.Option(
        key=NotificationMode.PLAN_END.value,
        text="测试计划结束后发送一次汇总通知",
    ),
]

NOTIFY_TEMPLATE_HELP = """\
通知模板语法：
{{ 变量名 }}：插入变量值
{{ 变量名 | default('默认值') }}：变量为空时使用默认值
{{ 变量名 | lower }}：转小写
{{ 变量名 | upper }}：转大写
{{ 列表变量 | length }}：取列表或集合长度
{% if 条件 %}...{% else %}...{% endif %}：条件判断
{% if 条件 %}...{% elif 条件 %}...{% else %}...{% endif %}：多分支判断
{% for t in tasks %}...{% endfor %}：循环任务
{% for t in tasks %}...{% empty %}没有任务{% endfor %}：空列表分支
{% for i in [1, 2, 3, 4, 5] %}...{% endfor %}：固定次数循环
循环变量：{{ loop.index }}（从1）、{{ loop.index0 }}（从0）、{{ loop.first }}、{{ loop.last }}

表达式语法：
比较：== != > >= < <=
逻辑：and / or / not
成员：in / not in
算术：+ - * / // %（加、减、乘、除、整除、取余）
括号：{{ (passed + failed) * 2 }}
三元表达式：{{ '通过' if failed == 0 else '失败' }}
下标与属性：{{ tasks[0].name }}、{{ task['name'] }}
字面量：字符串、数字、true、false、none、[列表]、(元组)、{'键': '值'}

不支持：
不支持 range(...)、函数调用、自定义方法调用、赋值语句、while 循环
不支持以下划线开头的私有或魔术属性
不支持函数调用表达式；过滤器是唯一可用管道语法

汇总模板（计划结束）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳，可用作通知去重或区分批次
notify_type = summary
status / status_text：计划状态（passed / failed / stopped / skipped / 中文）
plan_name：计划名称
started_at：计划开始时间
finished_at：计划结束时间
duration：计划总耗时（秒）
total / passed / failed / skipped：用例总数、通过数、失败数、跳过数
executed_total：实际执行用例数（通过 + 失败）
模板计算成功率：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
模板计算总用例通过率：{{ ((passed * 100) // total) if total > 0 else 0 }}%
passed_tasks / failed_tasks：通过任务数、失败任务数
stopped_tasks / skipped_tasks：停止任务数、跳过任务数
task_count / total_tasks：任务总数
completed_tasks / remaining_tasks：已完成任务数、剩余任务数
progress / progress_text：执行进度（如 "4/5"）
progress_percent / progress_percent_text：执行进度百分比
failed_case_count：失败用例总数
failed_case_names：失败用例名列表
top_failed_case_names：前10条失败用例名（用于汇总模板）
top_failed_case_details：前10条失败明细（含 task_name/name/display_name）
failed_case_details：全部失败明细（含 task_name/name/display_name）
log_file：运行日志文件路径
html_report_paths / test_report_paths：用户测试报告路径列表
tasks：任务列表，循环变量 t 可用
  t.name / t.status / t.status_text
  t.total / t.passed / t.failed
  t.executed_total / t.skipped
  t.duration / t.message
  t.report_path / t.log_dir
  t.failed_case_names / t.first_failed_case_names
  下标写法：tasks[i].name / tasks[i].report_path / tasks[i].log_dir

测试开始模板（测试开始前）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳
notify_type = start
status / status_text：开始状态（running / 开始执行）
plan_name：计划名称
started_at：测试开始时间
finished_at：开始通知时为空
duration：开始阶段为 0
task_count：待执行任务数量
total_tasks / completed_tasks / remaining_tasks
progress / progress_text / progress_percent / progress_percent_text
task_names：任务名称列表
total / passed / failed：开始阶段均为 0
tasks：待执行任务列表，循环变量 t 可用
  t.name / t.status / t.status_text
  t.total / t.passed / t.failed / t.duration / t.message

逐任务模板（任务结束）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳，可用作通知去重或区分批次
notify_type = task
task_name / name：当前任务名
status / status_text：任务状态
plan_name：所属计划名称
started_at：计划开始时间
finished_at：任务通知时间
duration：当前任务耗时（秒）
total / passed / failed / skipped：当前任务用例统计（跳过不计实际执行通过率分母）
executed_total：实际执行用例数（通过 + 失败）
模板计算成功率：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
模板计算总用例通过率：{{ ((passed * 100) // total) if total > 0 else 0 }}%
task_count / total_tasks：计划任务总数
completed_tasks / remaining_tasks：已完成任务数、剩余任务数
progress / progress_text：执行进度（如 "3/5"）
progress_percent / progress_percent_text：执行进度百分比
task_number：当前任务序号（从1开始）
message：任务执行说明
report_path / log_dir：任务报告和任务产物目录
html_report_path / test_report_path：用户 HTML 测试报告路径
run_log_file：计划运行日志文件
failed_case_names：本任务全部失败用例名
first_failed_case_names：本任务前5条失败用例名
failed_case_count：本任务失败用例数量
task：当前任务对象（含 name/status/status_text/total/passed/failed/duration/message/report_path/log_dir）
tasks：仅包含当前任务的任务列表

示例：
汇总：{{ plan_name }} [{{ run_id }}]：{{ status_text }}，通过 {{ passed }} 条
汇总失败名：{% for case in top_failed_case_details %}{{ case.task_name }}/{{ case.name }}{% endfor %}
逐任务：任务 {{ task_name }} [{{ run_id }}]：{{ status_text }}，失败 {{ failed }} 条
逐任务前5失败：{% for name in first_failed_case_names %}{{ loop.index }}. {{ name }}{% endfor %}
固定循环：{% for i in [1, 2, 3] %}第 {{ i }} 项{% endfor %}
失败任务：{% for t in tasks %}{% if t.failed > 0 %}{{ t.name }}失败{{ t.failed }}条{% endif %}{% endfor %}"""

_SOURCE_LABELS = {ParamSource.ENV: "环境变量", ParamSource.OPTION: "pytest 选项"}

# 计划列表列宽（逻辑像素）：为各列最小宽；文本列 fill 自适应拉宽、无上限，
# 窗口窄于最小宽之和时表格自动横向滚动
_COL_NAME_WIDTH = 150
_COL_TASK_WIDTH = 200
_COL_NOTIFY_WIDTH = 150
_COL_PARAM_WIDTH = 160
_COL_ACTION_WIDTH = 230


def _plan_param_row(i, p: TaskParam, default: TaskParam | None, cb):
    """计划内单个执行参数的填值行：名称与形式只读，值覆盖任务默认值。"""
    summary = ft.Text(
        f"{p.name}（{_SOURCE_LABELS[p.source]}）",
        width=260,
        overflow=ft.TextOverflow.ELLIPSIS,
        tooltip=p.name,
    )
    default_text = default.value if default is not None else ""
    if p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG:
        value_control = ft.Checkbox(
            label="勾选时传递该选项",
            value=p.value.strip().lower() == "true",
            on_change=lambda e, i=i: cb["param_flag"](i, e),
        )
    elif p.choices:
        value_control = ft.Dropdown(
            label="值",
            value=p.value if p.value in p.choices else None,
            options=[ft.dropdown.Option(key=c, text=c) for c in p.choices],
            hint_text=f"任务默认值：{default_text or '-'}",
            expand=True,
            on_select=lambda e, i=i: cb["param_change_dropdown"](i, e),
        )
    else:
        value_control = ft.TextField(
            label="值",
            value=p.value,
            expand=True,
            hint_text=(
                f"任务默认值：{default_text or '-'}（留空则使用默认值；"
                "支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S）"
            ),
            on_change=lambda e, i=i: cb["param_change"](i, "value", e),
        )
    return ft.Row(
        [summary, value_control],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _override_row(task_name: str, p: TaskParam, inherited: str, current: str, cb):
    """单任务覆盖的一行：留空/选择“沿用”则使用批量值（或任务默认值）。"""
    pid = plan_service.param_id(p)
    label = ft.Text(
        f"{p.name}（{_SOURCE_LABELS[p.source]}）",
        width=260,
        overflow=ft.TextOverflow.ELLIPSIS,
        tooltip=p.name,
    )

    def on_change(e, t=task_name, pid=pid):
        cb["override"](t, pid, e.control.value or "")

    if p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG:
        inherited_text = "勾选" if inherited.strip().lower() == "true" else "不勾选"
        control = ft.Dropdown(
            label="单任务覆盖",
            value=current,
            options=[
                ft.dropdown.Option(key="", text=f"沿用批量值（{inherited_text}）"),
                ft.dropdown.Option(key="true", text="勾选"),
                ft.dropdown.Option(key="false", text="不勾选"),
            ],
            expand=True,
            on_select=on_change,
        )
    elif p.choices:
        control = ft.Dropdown(
            label="单任务覆盖",
            value=current if current in p.choices else "",
            options=[
                ft.dropdown.Option(key="", text=f"沿用批量值（{inherited or '-'}）"),
                *[ft.dropdown.Option(key=c, text=c) for c in p.choices],
            ],
            expand=True,
            on_select=on_change,
        )
    else:
        control = ft.TextField(
            label="单任务覆盖",
            value=current,
            expand=True,
            hint_text=(
                f"留空沿用批量值：{inherited or '-'}；"
                "支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S"
            ),
            on_change=on_change,
        )
    return ft.Row(
        [label, control],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _override_sections(draft, tasks, cb):
    """按任务分组的单任务参数覆盖区域（仅列出计划内有参数的任务）。"""
    batch = {p.key: p.value for p in draft.params if p.name}
    sections = []
    for task in plan_service.plan_tasks(draft, tasks):
        params = list(plan_service.task_defaults([task]).values())
        if not params:
            continue
        current = draft.overrides.get(task.name, {})
        overridden = sum(1 for p in params if current.get(plan_service.param_id(p), ""))
        rows = [
            _override_row(
                task.name,
                p,
                batch.get(p.key, p.value),
                current.get(plan_service.param_id(p), ""),
                cb,
            )
            for p in params
        ]
        sections.append(
            ft.ExpansionTile(
                title=ft.Text(f"{task.name}（已覆盖 {overridden} / {len(params)} 项）"),
                controls=[ft.Column(rows, spacing=8)],
            )
        )
    if not sections:
        return [ft.Text("所选任务没有可单独覆盖的参数", color=ft.Colors.GREY)]
    return sections


def _task_selection_ui(draft, tasks, cb):
    """测试任务选择：可选任务卡片 + 有序执行卡片（拖拽/上下箭头）。"""
    task_by_name = {task.name: task for task in tasks}

    available_cards: list[ft.Control] = []
    for task in tasks:
        selected = task.name in draft.task_names
        available_cards.append(
            ft.Container(
                content=ft.Row(
                    [
                        ft.Checkbox(
                            value=selected,
                            data=task.name,
                            on_change=cb["task_toggle"],
                        ),
                        ft.Column(
                            [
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
                            ],
                            spacing=2,
                            expand=True,
                            tight=True,
                        ),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                bgcolor=(
                    ft.Colors.with_opacity(0.07, ft.Colors.BLUE)
                    if selected
                    else None
                ),
                border=ft.Border.all(
                    1,
                    ft.Colors.BLUE if selected else ft.Colors.GREY_300,
                ),
                border_radius=10,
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
    total = len(draft.task_names)
    for position, name in enumerate(draft.task_names):
        task = task_by_name.get(name)
        missing = task is None
        description = (
            "任务已不存在或已被重命名"
            if missing
            else (task.description or "暂无描述")
        )
        script_name = "" if missing else (task.script_name or "未关联脚本")

        move_controls: list[ft.Control] = []
        can_move_up = position > 0
        move_controls.append(
            ft.Container(
                content=ft.Icon(
                    ft.Icons.ARROW_UPWARD,
                    size=18,
                    color=ft.Colors.BLUE if can_move_up else ft.Colors.GREY_400,
                ),
                width=32,
                height=32,
                border=ft.Border.all(
                    1,
                    ft.Colors.BLUE if can_move_up else ft.Colors.GREY_300,
                ),
                border_radius=7,
                alignment=ft.Alignment.CENTER,
                ink=can_move_up,
                on_click=(
                    (lambda e, n=name: cb["task_move"](n, -1))
                    if can_move_up
                    else None
                ),
            )
        )
        can_move_down = position < total - 1
        move_controls.append(
            ft.Container(
                content=ft.Icon(
                    ft.Icons.ARROW_DOWNWARD,
                    size=18,
                    color=ft.Colors.BLUE if can_move_down else ft.Colors.GREY_400,
                ),
                width=32,
                height=32,
                border=ft.Border.all(
                    1,
                    ft.Colors.BLUE if can_move_down else ft.Colors.GREY_300,
                ),
                border_radius=7,
                alignment=ft.Alignment.CENTER,
                ink=can_move_down,
                on_click=(
                    (lambda e, n=name: cb["task_move"](n, 1))
                    if can_move_down
                    else None
                ),
            )
        )

        card_controls: list[ft.Control] = [
            ft.Container(
                content=ft.Text(
                    str(position + 1),
                    size=13,
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.WHITE,
                ),
                width=34,
                height=34,
                border_radius=17,
                alignment=ft.Alignment.CENTER,
                bgcolor=ft.Colors.RED if missing else ft.Colors.BLUE,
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
                ],
                spacing=2,
                expand=True,
                tight=True,
            ),
            ft.Row(move_controls, spacing=6, tight=True),
        ]
        if draft.needs_failure_action(name):
            card_controls.append(
                ft.Dropdown(
                    label="失败处理",
                    value=draft.failure_action(name).value,
                    options=FAILURE_OPTIONS,
                    width=150,
                    data=name,
                    on_select=cb["task_failure"],
                )
            )

        card = ft.Container(
            content=ft.Row(
                card_controls,
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            border=ft.Border.all(
                1,
                ft.Colors.RED if missing else ft.Colors.GREY_300,
            ),
            border_radius=10,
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
                    on_accept=lambda e, target=name: cb["task_drop"](
                        str(getattr(e.src, "data", "") or ""),
                        target,
                    ),
                ),
                group="plan-task-order",
                data=name,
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
                            "从左侧选择任务后，拖入此处的执行顺序",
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

    available_panel = ft.Container(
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
                    scroll=ft.ScrollMode.AUTO,
                    height=244,
                ),
            ],
            spacing=8,
        ),
        height=300,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=10,
        padding=10,
        bgcolor=ft.Colors.with_opacity(0.015, ft.Colors.GREY),
        expand=True,
    )

    selected_panel = ft.Container(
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
                    scroll=ft.ScrollMode.AUTO,
                    height=244,
                ),
            ],
            spacing=8,
        ),
        height=300,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=10,
        padding=10,
        bgcolor=ft.Colors.with_opacity(0.015, ft.Colors.GREY),
        expand=True,
    )

    return ft.Row(
        [available_panel, selected_panel],
        spacing=12,
        vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        height=300,
        expand=True,
    )


def notification_templates_visible(draft, channels) -> bool:
    """计划已勾选至少一个可用通知渠道时显示模板配置。"""
    if not channels or not draft.notify_channels:
        return False
    selected = set(draft.notify_channels)
    return any(channel.name in selected for channel in channels)


def _plan_form(title, draft, tasks, defaults, channels, show_errors, cb):
    """新建/编辑测试计划的表单。"""
    param_rows = [
        _plan_param_row(i, p, defaults.get(p.key), cb) for i, p in enumerate(draft.params)
    ]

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
        notification_controls = [
            ft.Row(
                [
                    ft.PopupMenuButton(
                        content=ft.Container(
                            content=ft.Row(
                                [
                                    ft.Icon(ft.Icons.NOTIFICATIONS_NONE, size=18),
                                    ft.Column(
                                        [
                                            ft.Text(
                                                "通知模式",
                                                size=12,
                                                color=ft.Colors.GREY,
                                            ),
                                            ft.Text(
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
                            border=ft.Border.all(1, ft.Colors.GREY_400),
                            border_radius=8,
                            padding=10,
                            width=360,
                        ),
                        menu_position=ft.PopupMenuPosition.UNDER,
                        items=[
                            ft.PopupMenuItem(
                                content=option.text,
                                checked=NotificationMode(option.key) in draft.notify_modes,
                                data=option.key,
                                on_click=cb["notify_mode_toggle"],
                                label_text_style=ft.TextStyle(
                                    size=13,
                                    weight=ft.FontWeight.W_400,
                                ),
                            )
                            for option in NOTIFY_MODE_OPTIONS
                        ],
                    ),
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
            section_title(
                f"测试任务（可多选，已选择 {len(draft.task_names)} 项）"
            ),
            _task_selection_ui(draft, tasks, cb),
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
            *(
                [
                    ft.Row(
                        [
                            section_title("通知模式与模板"),
                            ft.IconButton(
                                icon=ft.Icons.HELP_OUTLINE,
                                icon_size=18,
                                tooltip="查看模板变量与用法",
                                on_click=cb["notify_template_help"],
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
            section_title("执行参数（同名合并，计划内所有任务共享；此处填写的值覆盖任务默认值）"),
            *param_rows,
            section_title("单任务参数覆盖（只在需要不同值时填写，留空则沿用批量值）"),
            *_override_sections(draft, tasks, cb),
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

    defaults: dict = {}
    if draft is not None:
        defaults = plan_service.task_defaults(plan_service.plan_tasks(draft, tasks))

    def start_create(e):
        set_draft_index(None)
        set_show_errors(False)
        set_draft(TestPlan())

    def start_edit(index):
        plan = plans[index]
        set_draft_index(index)
        set_show_errors(False)
        plan = replace(
            plan,
            task_failure=plan.normalized_task_failure(),
        )
        merged = plan_service.plan_params(plan, plan_service.plan_tasks(plan, tasks))
        set_draft(
            replace(
                plan,
                task_names=list(plan.task_names),
                notify_channels=list(plan.notify_channels),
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
        plan = replace(
            draft,
            name=draft.name.strip(),
            overrides={
                t: {k: v for k, v in vals.items() if v != ""}
                for t, vals in draft.overrides.items()
                if t in draft.task_names
            },
        )
        plan.task_names = list(dict.fromkeys(plan.task_names))
        plan.task_failure = plan.normalized_task_failure()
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
            plan_runner.start_plan_run(plan, tasks)
        except RuntimeError as ex:  # 服务层互斥兜底（界面已先检查）
            show_message(str(ex))
            return
        ft.context.page.navigate("/")  # 跳到测试页查看执行情况

    def start_run(index):
        if run_store.is_running():
            show_message("已有计划正在执行，请等待完成后再发起。")
            return
        plan = plans[index]
        if not plan.task_names:
            show_message("该计划未选择测试任务。")
            return
        missing = [n for n in plan.task_names if n not in {t.name for t in tasks}]
        if missing:
            # 缺失任务不再静默跳过：执行时标记为失败，这里先让用户知情
            confirm_dialog(
                "计划引用的任务已不存在（可能已被删除或重命名）：\n"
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

    def apply_task_names(names, policies=None):
        names = list(dict.fromkeys(names))
        policies = dict(draft.task_failure if policies is None else policies)
        new_draft = replace(draft, task_names=names, task_failure=policies)
        new_draft.task_failure = new_draft.normalized_task_failure()
        selected = set(names)
        new_draft = replace(
            new_draft,
            params=plan_service.plan_params(
                new_draft,
                plan_service.plan_tasks(new_draft, tasks),
            ),
            overrides={
                name: values
                for name, values in new_draft.overrides.items()
                if name in selected
            },
        )
        set_draft(new_draft)

    def on_task_toggle(e):
        names = list(draft.task_names)
        policies = dict(draft.task_failure)
        if e.control.value:
            if e.control.data not in names:
                names.append(e.control.data)
        else:
            if e.control.data in names:
                names.remove(e.control.data)
            policies.pop(e.control.data, None)  # 取消勾选时清掉其失败处理设置
        apply_task_names(names, policies)

    def on_task_move(name, offset):
        names = plan_service.move_task_by_offset(
            draft.task_names,
            name,
            offset,
        )
        apply_task_names(names)

    def on_task_drop(source, target):
        names = plan_service.move_task_to_target(
            draft.task_names,
            source,
            target,
        )
        apply_task_names(names)

    def on_override(task_name, pid, value):
        overrides = {t: dict(v) for t, v in draft.overrides.items()}
        current = overrides.setdefault(task_name, {})
        if value == "":
            current.pop(pid, None)  # 留空即沿用批量值
        else:
            current[pid] = value
        set_draft(replace(draft, overrides=overrides))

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

    def on_task_failure(e):
        policies = dict(draft.task_failure)
        policies[e.control.data] = FailureAction(e.control.value)
        new_draft = replace(draft, task_failure=policies)
        new_draft.task_failure = new_draft.normalized_task_failure()
        set_draft(new_draft)

    def on_notify_toggle(e):
        names = set(draft.notify_channels)
        if e.control.value:
            names.add(e.control.data)
        else:
            names.discard(e.control.data)
        set_draft(replace(draft, notify_channels=sorted(names)))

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
                ft.Checkbox(
                    label="测试开始前发送通知",
                    value=NotificationMode.PLAN_START in dialog_modes,
                    data=NotificationMode.PLAN_START.value,
                    on_change=on_dialog_mode_toggle,
                ),
                ft.Checkbox(
                    label="每个测试任务结束后发送通知",
                    value=NotificationMode.TASK_END in dialog_modes,
                    data=NotificationMode.TASK_END.value,
                    on_change=on_dialog_mode_toggle,
                ),
                ft.Checkbox(
                    label="测试计划结束后发送汇总通知",
                    value=NotificationMode.PLAN_END in dialog_modes,
                    data=NotificationMode.PLAN_END.value,
                    on_change=on_dialog_mode_toggle,
                ),
            ]

            if NotificationMode.PLAN_START in dialog_modes:
                controls.append(
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("测试开始通知模板", size=14, weight=ft.FontWeight.BOLD),
                                ft.TextField(
                                    value=dialog_start_template,
                                    multiline=True,
                                    min_lines=7,
                                    max_lines=12,
                                    on_change=lambda event: set_dialog_start_template(
                                        event.control.value or ""
                                    ),
                                    expand=True,
                                ),
                            ],
                            spacing=6,
                        ),
                        expand=True,
                    )
                )
            if NotificationMode.TASK_END in dialog_modes:
                controls.append(
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("逐任务通知模板", size=14, weight=ft.FontWeight.BOLD),
                                ft.TextField(
                                    value=dialog_task_template,
                                    multiline=True,
                                    min_lines=7,
                                    max_lines=12,
                                    on_change=lambda event: set_dialog_task_template(
                                        event.control.value or ""
                                    ),
                                    expand=True,
                                ),
                            ],
                            spacing=6,
                        ),
                        expand=True,
                    )
                )
            if NotificationMode.PLAN_END in dialog_modes:
                controls.append(
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("计划汇总通知模板", size=14, weight=ft.FontWeight.BOLD),
                                ft.TextField(
                                    value=dialog_plan_template,
                                    multiline=True,
                                    min_lines=7,
                                    max_lines=12,
                                    on_change=lambda event: set_dialog_plan_template(
                                        event.control.value or ""
                                    ),
                                    expand=True,
                                ),
                            ],
                            spacing=6,
                        ),
                        expand=True,
                    )
                )

            ft.context.page.show_dialog(
                ft.AlertDialog(
                    modal=True,
                    title=ft.Row(
                        [
                            ft.Text("通知模板配置", size=18, weight=ft.FontWeight.BOLD),
                            ft.IconButton(
                                icon=ft.Icons.HELP_OUTLINE,
                                icon_size=18,
                                tooltip="查看模板变量与用法",
                                on_click=lambda event: show_template_help(),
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
                ft.AlertDialog(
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
            ft.AlertDialog(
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
        path_field = ft.TextField(
            label="Python 解释器路径（python.exe，需已安装 pytest）",
            value=python_runtime.get_configured(),
            hint_text="留空则自动使用当前解释器或 PATH 中的 python",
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
            ft.AlertDialog(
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
        "task_toggle": on_task_toggle,
        "task_move": on_task_move,
        "task_drop": on_task_drop,
        "notify_toggle": on_notify_toggle,
        "notify_mode_toggle": on_notify_mode_toggle,
        "open_notification_templates": open_notification_templates,
        "notify_template_help": on_notify_template_help,
        "param_change": on_param_change,
        "param_change_dropdown": on_param_change_dropdown,
        "param_flag": on_param_flag,
        "override": on_override,
        "task_failure": on_task_failure,
        "save": on_save,
        "cancel": on_cancel,
    }

    content: list[ft.Control] = [
        ft.Row(
            [
                page_title("计划", expand=True),
                btn("Python 环境", open_python_settings),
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
                defaults,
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
