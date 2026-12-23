"""测试页面：展示测试计划的执行情况——每个任务的执行状态、总体执行
情况和执行过程日志（实时刷新）。"""

import flet as ft
import flet_shadcn_ui as shad

from models import RunStatus
from services.run import run_control, run_store
from views.data_table import DataTable, TableColumn, TableRow
from views.ui_kit import (
    AdaptiveDialog,
    btn,
    empty_hint,
    fit_dialog_size,
    page_title,
)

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


def _format_duration(seconds: float) -> str:
    """任务耗时格式化为 ``天:时:分:秒``，如 0:0:0:23、0:1:23:59、23:23:23:23。"""
    total = max(0, int(seconds or 0))
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{days}:{hours}:{minutes}:{secs}"


def _paths_cell(row) -> ft.Control:
    """报告/日志单元格：两行小字路径，超宽省略并通过悬停提示查看完整路径。"""
    t = row.data

    def path_text(path: str | None) -> ft.Text:
        value = path or "—"
        return ft.Text(
            value,
            size=11,
            no_wrap=True,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
            tooltip=path or None,
            text_align=ft.TextAlign.CENTER,
        )

    return ft.Column(
        [path_text(t.report_path), path_text(t.log_dir)],
        spacing=0,
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
    )


def _open_logs_dialog(page, lines: list[str]) -> None:
    """在模态窗口查看完整执行日志（日志体在模态内滚动，不与页面滚动嵌套）。"""
    shown = lines[-2000:]
    prefix = (
        [f"…（仅显示最近 2000 行，共 {len(lines)} 行；完整日志见日志文件）…"]
        if len(lines) > 2000
        else []
    )
    text = "\n".join([*prefix, *shown]) or "（暂无日志）"
    body = ft.Container(
        content=ft.Column(
            [ft.Text(text, size=12, font_family="Consolas", selectable=True)],
            scroll=ft.ScrollMode.AUTO,
            tight=True,
        )
    )
    dialog: AdaptiveDialog | None = None

    def close(e=None):
        if dialog is not None:
            dialog.release()
        page.pop_dialog()

    def dismiss(_=None):
        if dialog is not None:
            dialog.release()

    dialog = AdaptiveDialog(
        modal=True,
        title=ft.Text(
            f"执行日志（{len(lines)} 行）",
            size=18,
            weight=ft.FontWeight.BOLD,
        ),
        content=body,
        actions=[btn("关闭", close)],
        on_dismiss=dismiss,
    )
    dialog.fit_content(
        page,
        lambda width, height: fit_dialog_size(
            desired_width=960,
            desired_height=560,
            window_width=width,
            window_height=height,
            min_width=420,
            min_height=260,
        ),
        size_key="test.run_log",
    )
    page.show_dialog(dialog)


@ft.component
def TestView():
    _tick, set_tick = ft.use_state(0)

    def subscribe_run_updates():
        def on_run_change():
            set_tick(lambda prev: prev + 1)

        run_store.subscribe(on_run_change)
        return lambda: run_store.unsubscribe(on_run_change)

    ft.use_effect(subscribe_run_updates, [])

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
                    TableColumn("任务", "name", width=160, fill=True, align="center"),
                    TableColumn(
                        "状态",
                        "status",
                        width=90,
                        align="center",
                        formatter=lambda r: _status_text(r.data.status),
                    ),
                    TableColumn("用例（通过/失败/总）", "cases", width=200, align="center"),
                    TableColumn("耗时（天:时:分:秒）", "duration", width=170, align="center"),
                    TableColumn(
                        "报告/日志",
                        "paths",
                        width=220,
                        align="center",
                        formatter=_paths_cell,
                    ),
                    TableColumn("说明", "message", width=200, fill=True, align="center"),
                ],
                rows=[
                    TableRow(
                        key=f"task-{i}",
                        values={
                            "name": t.name,
                            "cases": f"{t.passed} / {t.failed} / {t.total}",
                            "duration": _format_duration(t.duration),
                            "message": t.message,
                        },
                        data=t,
                    )
                    for i, t in enumerate(run.tasks)
                ],
            )
        )
        log_lines = run.logs or []
        preview_limit = 20
        if len(log_lines) > preview_limit:
            preview_lines = [
                f"…（仅显示最近 {preview_limit} 行，共 {len(log_lines)} 行）…",
                *log_lines[-preview_limit:],
            ]
        else:
            preview_lines = log_lines or ["（暂无日志）"]
        content.append(
            ft.Row(
                [
                    ft.Text(
                        "执行日志",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        expand=True,
                    ),
                    btn(
                        "查看完整日志",
                        lambda e, lines=list(log_lines): _open_logs_dialog(
                            ft.context.page, lines
                        ),
                        disabled=not log_lines,
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        content.append(
            shad.Card(
                content=ft.Column(
                    [
                        ft.Text(
                            "\n".join(preview_lines),
                            size=12,
                            font_family="Consolas",
                            selectable=True,
                        )
                    ],
                    spacing=0,
                    tight=True,
                ),
                padding=10,
            )
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
