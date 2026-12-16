"""测试页面：展示测试计划的执行情况——每个任务的执行状态、总体执行
情况和执行过程日志（实时刷新）。"""

import flet as ft
import flet_shadcn_ui as shad

from models import RunStatus
from services import run_control, run_store
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import btn, empty_hint, page_title

_STATUS_LABELS = {
    RunStatus.PENDING: "待执行",
    RunStatus.RUNNING: "执行中",
    RunStatus.PASSED: "通过",
    RunStatus.FAILED: "失败",
    RunStatus.STOPPED: "已停止",
    RunStatus.SKIPPED: "跳过",
}


def _status_text(status: RunStatus) -> ft.Control:
    """任务状态徽标：使用 Shadcn Badge 的语义变体/配色。"""
    label = _STATUS_LABELS.get(status, status.value)
    if status == RunStatus.FAILED:
        return shad.Badge(label, variant=shad.BadgeVariant.DESTRUCTIVE)
    if status == RunStatus.PASSED:
        return shad.Badge(
            label,
            bgcolor=ft.Colors.with_opacity(0.12, ft.Colors.GREEN),
            color=ft.Colors.GREEN,
        )
    if status == RunStatus.RUNNING:
        return shad.Badge(
            label,
            bgcolor=ft.Colors.with_opacity(0.12, ft.Colors.BLUE),
            color=ft.Colors.BLUE,
        )
    if status == RunStatus.STOPPED:
        return shad.Badge(
            label,
            variant=shad.BadgeVariant.OUTLINE,
            color=ft.Colors.ORANGE,
        )
    return shad.Badge(label, variant=shad.BadgeVariant.SECONDARY)


def _paths_cell(row) -> ft.Control:
    """报告/日志单元格：两行小字路径，超宽可横向滚动查看。"""
    t = row.data
    return ft.Column(
        [
            ft.Row(
                [ft.Text(t.report_path or "—", size=11, no_wrap=True, selectable=True)],
                scroll=ft.ScrollMode.AUTO,
            ),
            ft.Row(
                [ft.Text(t.log_dir or "—", size=11, no_wrap=True, selectable=True)],
                scroll=ft.ScrollMode.AUTO,
            ),
        ],
        spacing=0,
    )


@ft.component
def TestView():
    tick, set_tick = ft.use_state(0)
    sub_ref = ft.use_ref(None)
    if sub_ref.current is None:
        sub_ref.current = lambda: set_tick(lambda prev: prev + 1)
        run_store.subscribe(sub_ref.current)

    def _cleanup():
        if sub_ref.current is not None:
            run_store.unsubscribe(sub_ref.current)
            sub_ref.current = None

    ft.use_effect(_cleanup, [])

    run = run_store.get_current()

    def on_stop(e):
        run_control.request_cancel()
        set_tick(lambda prev: prev + 1)  # 立即刷新为“正在停止…”

    content: list[ft.Control] = [
        page_title("测试"),
    ]

    if run is None:
        content.append(
            empty_hint("暂无执行记录，可在“计划”页点击“执行”发起测试。")
        )
    else:
        done, total = run.progress
        header_controls: list[ft.Control] = [
            ft.Text(
                f"计划：{run.plan_name}",
                size=18,
                weight=ft.FontWeight.BOLD,
                expand=True,
            ),
            _status_text(run.status),
        ]
        if run.status in (RunStatus.PENDING, RunStatus.RUNNING):
            cancelling = run_control.is_cancelled()
            header_controls.append(
                btn(
                    "正在停止…" if cancelling else "停止执行",
                    on_stop,
                    color=ft.Colors.RED,
                    disabled=cancelling,
                )
            )
        content.append(
            ft.Row(
                header_controls,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        content.append(
            ft.Text(
                f"总体进度：{done}/{total} 个任务"
                f"　开始：{run.started_at}"
                f"{'　结束：' + run.finished_at if run.finished_at else ''}",
                size=13,
                color=ft.Colors.GREY,
            )
        )
        if run.log_file:
            content.append(
                ft.Text(
                    f"日志文件：{run.log_file}",
                    size=12,
                    color=ft.Colors.GREY,
                    selectable=True,
                )
            )
        content.append(
            DataTable(
                columns=[
                    TableColumn("任务", "name", width=160, fill=True),
                    TableColumn("状态", "status", width=90, formatter=lambda r: _status_text(r.data.status)),
                    TableColumn("用例（通过/失败/总）", "cases", width=160, align="center"),
                    TableColumn("耗时(秒)", "duration", width=90, align="end"),
                    TableColumn("报告/日志", "paths", width=220, formatter=_paths_cell),
                    TableColumn("说明", "message", width=200, fill=True),
                ],
                rows=[
                    TableRow(
                        key=f"task-{i}",
                        values={
                            "name": t.name,
                            "cases": f"{t.passed} / {t.failed} / {t.total}",
                            "duration": f"{t.duration:g}",
                            "message": t.message,
                        },
                        data=t,
                    )
                    for i, t in enumerate(run.tasks)
                ],
                height=280,
            )
        )
        content.append(ft.Text("执行日志", size=16, weight=ft.FontWeight.BOLD))
        log_lines = run.logs or ["（暂无日志）"]
        max_lines = 500  # 只渲染最近 500 行，避免长日志拖慢界面
        if len(log_lines) > max_lines:
            log_lines = [
                f"…（仅显示最近 {max_lines} 行，共 {len(log_lines)} 行）…",
                *log_lines[-max_lines:],
            ]
        content.append(
            shad.Card(
                content=ft.Column(
                    [
                        ft.Text(
                            "\n".join(log_lines),
                            size=12,
                            font_family="Consolas",
                            selectable=True,
                        )
                    ],
                    scroll=ft.ScrollMode.AUTO,
                    auto_scroll=True,
                ),
                height=320,
                padding=10,
            )
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
